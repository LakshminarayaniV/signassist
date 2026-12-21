import hashlib
import json
import uuid
from collections.abc import Mapping
from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError, transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response

from .models import IdempotencyRecord

TRANSACTION_ABORT_SQLSTATES = frozenset({"40001", "40P01"})


def extract_sqlstate(exc: BaseException):
    """
    Driver-compatible PostgreSQL SQLSTATE extraction across psycopg2,
    psycopg v3, and Django exception wrappers.
    """
    for attr in ("pgcode", "sqlstate"):
        val = getattr(exc, attr, None)
        if val:
            return str(val).upper()
    diag = getattr(exc, "diag", None)
    if diag is not None:
        val = getattr(diag, "sqlstate", None)
        if val:
            return str(val).upper()
    return None


def is_transaction_abort_error(exc: BaseException) -> bool:
    """
    Returns True when an exception (or its wrapped cause/context/args) carries
    PostgreSQL SQLSTATE 40001 (SerializationFailure) or 40P01 (DeadlockDetected).
    """
    stack = [exc]
    visited = set()
    while stack:
        current = stack.pop()
        if current is None or id(current) in visited:
            continue
        visited.add(id(current))

        if extract_sqlstate(current) in TRANSACTION_ABORT_SQLSTATES:
            return True

        cause = getattr(current, "__cause__", None)
        context = getattr(current, "__context__", None)
        if cause is not None:
            stack.append(cause)
        if context is not None:
            stack.append(context)
        for arg in getattr(current, "args", ()):
            if isinstance(arg, BaseException):
                stack.append(arg)
    return False


class MismatchedPayloadError(ValidationError):
    """Raised when an idempotency key is reused with a different request payload."""
    pass


class ConcurrentRequestError(ValidationError):
    """Raised when an idempotency key is currently locked by an active in-flight lease."""
    pass


class StaleWorkerError(ValidationError):
    """Raised when a worker attempts to commit a completed response after its lease has been reclaimed."""
    pass


class IdempotencyService:
    """
    Robust idempotency service with lease-token fencing, SHA-256 canonical payload hashing,
    and expired lease reclamation.
    """

    DEFAULT_LEASE_SECONDS = 60

    @classmethod
    def _canonicalize_value(cls, value):
        if hasattr(value, "read") and hasattr(value, "seek"):
            pos = value.tell() if hasattr(value, "tell") else 0
            sha = hashlib.sha256()
            size = 0
            value.seek(0)
            while True:
                chunk = value.read(65536)
                if not chunk:
                    break
                if isinstance(chunk, str):
                    chunk = chunk.encode("utf-8")
                sha.update(chunk)
                size += len(chunk)
            value.seek(pos)
            return {"__file_sha256__": sha.hexdigest(), "__size__": size}
        if hasattr(value, "lists"):
            return {
                str(k): [cls._canonicalize_value(item) for item in vals]
                for k, vals in value.lists()
            }
        if isinstance(value, Mapping):
            return {str(k): cls._canonicalize_value(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [cls._canonicalize_value(v) for v in value]
        return value

    @classmethod
    def compute_payload_hash(cls, payload) -> str:
        """
        Computes deterministic SHA-256 hash of the canonicalized request payload.
        Safely supports JSON objects and multipart uploads containing file streams.
        """
        if payload is None:
            payload = {}
        normalized = cls._canonicalize_value(payload)
        canonical_bytes = json.dumps(normalized, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(canonical_bytes).hexdigest()

    @classmethod
    def acquire_lease(
        cls,
        user,
        endpoint: str,
        idempotency_key: str,
        request_payload,
        lease_duration_seconds: int = DEFAULT_LEASE_SECONDS,
    ):
        """
        Attempts to acquire a processing lease for the (user, endpoint, idempotency_key) tuple.
        Retries cleanly on PostgreSQL SERIALIZABLE/deadlock aborts (40001/40P01) when not
        nested inside an outer caller transaction.
        """
        payload_hash = cls.compute_payload_hash(request_payload)
        can_retry = not transaction.get_connection().in_atomic_block
        max_attempts = 4 if can_retry else 1

        for attempt in range(max_attempts):
            try:
                return cls._acquire_lease_once(
                    user=user,
                    endpoint=endpoint,
                    idempotency_key=idempotency_key,
                    payload_hash=payload_hash,
                    lease_duration_seconds=lease_duration_seconds,
                )
            except OperationalError as exc:
                if attempt < max_attempts - 1 and can_retry and is_transaction_abort_error(exc):
                    continue
                raise

    @classmethod
    def _acquire_lease_once(
        cls,
        *,
        user,
        endpoint: str,
        idempotency_key: str,
        payload_hash: str,
        lease_duration_seconds: int,
    ):
        with transaction.atomic():
            record = (
                IdempotencyRecord.objects.select_for_update()
                .filter(user=user, endpoint=endpoint, idempotency_key=idempotency_key)
                .first()
            )

            now = timezone.now()
            new_lease_token = uuid.uuid4().hex
            new_lease_expires_at = now + timezone.timedelta(seconds=lease_duration_seconds)

            # Case 1: First request with this key
            if record is None:
                try:
                    with transaction.atomic():
                        record = IdempotencyRecord.objects.create(
                            user=user,
                            endpoint=endpoint,
                            idempotency_key=idempotency_key,
                            payload_hash=payload_hash,
                            status="PROCESSING",
                            lease_token=new_lease_token,
                            lease_expires_at=new_lease_expires_at,
                        )
                        return "ACQUIRED", record.id, new_lease_token, None, None
                except IntegrityError:
                    # Race condition: Another concurrent worker created the record simultaneously.
                    # Re-select under row lock within outer transaction.
                    record = (
                        IdempotencyRecord.objects.select_for_update()
                        .filter(user=user, endpoint=endpoint, idempotency_key=idempotency_key)
                        .first()
                    )
                    if record is None:
                        raise ConcurrentRequestError(
                            "Concurrent request collision during initial key registration."
                        )

            # Case 2: Key exists — Payload match verification
            if record.payload_hash != payload_hash:
                raise MismatchedPayloadError(
                    "Idempotency key reused with a different request payload."
                )

            # Case 3: Already COMPLETED — Return stored response
            if record.status == "COMPLETED":
                return "COMPLETED", record.id, record.lease_token, record.response_code, record.response_body

            # Case 4: Currently PROCESSING
            if record.status == "PROCESSING":
                if record.lease_expires_at > now:
                    raise ConcurrentRequestError(
                        "A request with this idempotency key is currently being processed."
                    )

                # Lease expired — reclaim it with new token
                record.lease_token = new_lease_token
                record.lease_expires_at = new_lease_expires_at
                record.save(update_fields=["lease_token", "lease_expires_at", "updated_at"])
                return "RECLAIMED", record.id, new_lease_token, None, None

            # Case 5: Previous attempt FAILED — allow retry
            if record.status == "FAILED":
                record.status = "PROCESSING"
                record.lease_token = new_lease_token
                record.lease_expires_at = new_lease_expires_at
                record.save(update_fields=["status", "lease_token", "lease_expires_at", "updated_at"])
                return "ACQUIRED", record.id, new_lease_token, None, None

    @classmethod
    def commit_response(cls, record_id: int, lease_token: str, response_code: int, response_body: dict):
        """
        Atomically marks the idempotency record as COMPLETED and stores the response payload.
        Fenced by lease_token: If rows_updated == 0, another worker reclaimed the expired lease.
        """
        rows_updated = IdempotencyRecord.objects.filter(
            id=record_id,
            lease_token=lease_token,
        ).update(
            status="COMPLETED",
            response_code=response_code,
            response_body=response_body,
        )

        if rows_updated == 0:
            raise StaleWorkerError(
                "Lease token has expired or been reclaimed by another worker. Commit aborted."
            )

    @classmethod
    def fail_lease(cls, record_id: int, lease_token: str, response_code: int = 500, response_body: dict = None):
        """
        Transitions the record to FAILED state to allow future retries.
        """
        try:
            with transaction.atomic():
                IdempotencyRecord.objects.filter(
                    id=record_id,
                    lease_token=lease_token,
                ).update(
                    status="FAILED",
                    response_code=response_code,
                    response_body=response_body or {},
                )
        except Exception:
            pass


def handle_idempotent_request(request, execute_fn, endpoint=None):
    """
    Standard DRF view helper for write endpoints.
    Enforces idempotency when X-Idempotency-Key header is supplied.
    Preserves normal REST execution if header is absent.
    """
    idempotency_key = (
        request.headers.get("X-Idempotency-Key")
        or request.META.get("HTTP_X_IDEMPOTENCY_KEY")
    )

    if not idempotency_key or not request.user or not request.user.is_authenticated:
        return execute_fn()

    endpoint = endpoint or request.path
    active_keys = getattr(request, "_active_idempotency_keys", None)
    if active_keys is None:
        active_keys = set()
        request._active_idempotency_keys = active_keys

    reentry_token = (endpoint, str(idempotency_key))
    if reentry_token in active_keys:
        # Prevent nested re-entry on the same request (e.g. DRF partial_update -> self.update)
        return execute_fn()

    payload = request.data if hasattr(request, "data") else {}

    try:
        action, rec_id, lease_token, resp_code, resp_body = IdempotencyService.acquire_lease(
            user=request.user,
            endpoint=endpoint,
            idempotency_key=str(idempotency_key),
            request_payload=payload,
        )
    except MismatchedPayloadError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_422_UNPROCESSABLE_ENTITY)
    except ConcurrentRequestError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)

    if action == "COMPLETED":
        replay_body = None if resp_code == status.HTTP_204_NO_CONTENT else resp_body
        response = Response(replay_body, status=resp_code)
        response["Idempotent-Replay"] = "true"
        return response

    active_keys.add(reentry_token)
    try:
        response = execute_fn()
        if 200 <= response.status_code < 300:
            if response.status_code == status.HTTP_204_NO_CONTENT or getattr(response, "data", None) is None:
                resp_body_to_save = None
            elif isinstance(response.data, (dict, list)):
                resp_body_to_save = response.data
            else:
                resp_body_to_save = {}
            IdempotencyService.commit_response(
                record_id=rec_id,
                lease_token=lease_token,
                response_code=response.status_code,
                response_body=resp_body_to_save,
            )
        else:
            resp_body_to_save = response.data if hasattr(response, "data") and isinstance(response.data, (dict, list)) else {}
            IdempotencyService.fail_lease(
                record_id=rec_id,
                lease_token=lease_token,
                response_code=response.status_code,
                response_body=resp_body_to_save,
            )
        return response
    except Exception as exc:
        IdempotencyService.fail_lease(
            record_id=rec_id,
            lease_token=lease_token,
            response_code=500,
            response_body={"detail": str(exc)},
        )
        raise exc
    finally:
        active_keys.discard(reentry_token)


class IdempotentModelViewSetMixin:
    """
    Mixin for DRF ViewSets providing transparent X-Idempotency-Key support
    on create, update, partial_update, and destroy operations.
    """
    def create(self, request, *args, **kwargs):
        return handle_idempotent_request(
            request, lambda: super(IdempotentModelViewSetMixin, self).create(request, *args, **kwargs)
        )

    def update(self, request, *args, **kwargs):
        return handle_idempotent_request(
            request, lambda: super(IdempotentModelViewSetMixin, self).update(request, *args, **kwargs)
        )

    def partial_update(self, request, *args, **kwargs):
        return handle_idempotent_request(
            request, lambda: super(IdempotentModelViewSetMixin, self).partial_update(request, *args, **kwargs)
        )

    def destroy(self, request, *args, **kwargs):
        return handle_idempotent_request(
            request, lambda: super(IdempotentModelViewSetMixin, self).destroy(request, *args, **kwargs)
        )

