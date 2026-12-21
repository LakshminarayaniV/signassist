from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView
from django.core.exceptions import PermissionDenied, ValidationError

from devices.authentication import HasValidDeviceSignature
from idempotency.services import (
    IdempotencyService,
    MismatchedPayloadError,
    ConcurrentRequestError,
    StaleWorkerError,
)
from .serializers import SyncPushRequestSerializer, SyncPullRequestSerializer
from .services import StaleCursorError, SyncEngineService


class SyncPushView(APIView):
    """
    Two-way synchronization push endpoint.
    Applies offline mutations atomically and idempotently.
    Fenced by lease-tokens and SHA-256 canonical payload hashing.
    Hardened with cryptographic device authentication (HMAC-SHA256).
    """
    permission_classes = [permissions.IsAuthenticated, HasValidDeviceSignature]

    def post(self, request, *args, **kwargs):
        serializer = SyncPushRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = request.user
        validated_data = serializer.validated_data
        device_id = validated_data["device_id"]
        batch_id = validated_data["batch_id"]
        mutations = validated_data["mutations"]

        if hasattr(request, "device") and str(device_id) != str(request.device.id):
            return Response(
                {"detail": "Device ID in payload does not match authenticated device signature."},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Use X-Idempotency-Key header if provided; fallback to batch_id
        idempotency_key = request.headers.get("X-Idempotency-Key") or str(batch_id)
        endpoint = request.path

        try:
            action, rec_id, lease_token, resp_code, resp_body = IdempotencyService.acquire_lease(
                user=user,
                endpoint=endpoint,
                idempotency_key=idempotency_key,
                request_payload=request.data,
            )
        except MismatchedPayloadError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_422_UNPROCESSABLE_ENTITY)
        except ConcurrentRequestError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)

        # If already COMPLETED, replay stored response
        if action == "COMPLETED":
            response = Response(resp_body, status=resp_code)
            response["Idempotent-Replay"] = "true"
            return response

        # Execute batch processing
        try:
            result_data = SyncEngineService.process_push_batch(
                user=user,
                device_id=device_id,
                batch_id=str(batch_id),
                mutations=mutations,
            )
            # Atomically commit the idempotency record with stored response
            IdempotencyService.commit_response(
                record_id=rec_id,
                lease_token=lease_token,
                response_code=status.HTTP_200_OK,
                response_body=result_data,
            )
            return Response(result_data, status=status.HTTP_200_OK)

        except (ValidationError, PermissionDenied) as exc:
            err_msg = exc.message if hasattr(exc, "message") else str(exc)
            err_code = status.HTTP_403_FORBIDDEN if isinstance(exc, PermissionDenied) else status.HTTP_400_BAD_REQUEST
            IdempotencyService.fail_lease(
                record_id=rec_id,
                lease_token=lease_token,
                response_code=err_code,
                response_body={"detail": err_msg},
            )
            return Response({"detail": err_msg}, status=err_code)

        except StaleWorkerError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)

        except Exception as exc:
            IdempotencyService.fail_lease(
                record_id=rec_id,
                lease_token=lease_token,
                response_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                response_body={"detail": "Internal synchronization error."},
            )
            raise exc


class SyncPullView(APIView):
    """
    Two-way synchronization pull endpoint.
    Retrieves incremental updates using cursor-based pagination.
    Hardened with cryptographic device authentication (HMAC-SHA256).
    """
    permission_classes = [permissions.IsAuthenticated, HasValidDeviceSignature]

    def get(self, request, *args, **kwargs):
        serializer = SyncPullRequestSerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)

        user = request.user
        device_id = serializer.validated_data["device_id"]
        cursor = serializer.validated_data.get("cursor") or serializer.validated_data.get("since")
        limit = serializer.validated_data.get("limit", 100)

        if hasattr(request, "device") and str(device_id) != str(request.device.id):
            return Response(
                {"detail": "Device ID in query does not match authenticated device signature."},
                status=status.HTTP_403_FORBIDDEN,
            )

        try:
            pull_data = SyncEngineService.get_pull_changes(
                user=user,
                device_id=device_id,
                cursor=cursor,
                limit=limit,
            )
            return Response(pull_data, status=status.HTTP_200_OK)
        except StaleCursorError as exc:
            return Response(
                {
                    "code": "CURSOR_STALE",
                    "requires_full_resync": True,
                    "detail": str(exc),
                },
                status=status.HTTP_410_GONE,
            )
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
