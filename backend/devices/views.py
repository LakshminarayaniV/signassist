import hashlib
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework import exceptions, permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from idempotency.models import OutboxMessage
from idempotency.services import (
    IdempotentModelViewSetMixin,
    handle_idempotent_request,
)

from .authentication import (
    ClockSkewException,
    DeviceHMACSigner,
    HasValidDeviceSignature,
    NonceReplayException,
    NonceStore,
)
from .models import Device
from .serializers import (
    DeviceConfirmRotationResponseSerializer,
    DeviceRegistrationSerializer,
    DeviceRotationResponseSerializer,
    DeviceSerializer,
    DeviceVerifyResponseSerializer,
)


class DeviceViewSet(IdempotentModelViewSetMixin, viewsets.ModelViewSet):
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        return Device.objects.filter(user=self.request.user).order_by(
            "-registered_at"
        )

    def get_serializer_class(self):
        if self.action == "create":
            return DeviceRegistrationSerializer
        return DeviceSerializer

    def get_permissions(self):
        if self.action in ["rotate_secret", "verify"]:
            return [permissions.IsAuthenticated(), HasValidDeviceSignature()]
        return [permissions.IsAuthenticated()]

    @action(detail=True, methods=["post"], url_path="revoke")
    def revoke(self, request, pk=None):
        def _execute_revoke():
            with transaction.atomic():
                try:
                    device = (
                        Device.objects.select_for_update()
                        .filter(id=pk, user=request.user)
                        .get()
                    )
                except Device.DoesNotExist:
                    return Response(
                        {"detail": "Device not found."},
                        status=status.HTTP_404_NOT_FOUND,
                    )

                device.is_active = False
                device.save(update_fields=["is_active"])

                # Emit OutboxMessage event for device revocation
                dedup_raw = f"device_revoked_{device.id}_{timezone.now().timestamp()}"
                dedup_hash = hashlib.sha256(dedup_raw.encode("utf-8")).hexdigest()
                OutboxMessage.objects.create(
                    user=request.user,
                    event_type="device.revoked",
                    dedup_key=dedup_hash,
                    payload={
                        "device_id": str(device.id),
                        "user_id": str(request.user.id),
                        "revoked_at": timezone.now().isoformat(),
                    },
                )

                serializer = DeviceSerializer(device)
                return Response(serializer.data, status=status.HTTP_200_OK)

        return handle_idempotent_request(request, _execute_revoke)

    @action(detail=True, methods=["post"], url_path="rotate-secret")
    def rotate_secret(self, request, pk=None):
        """
        Phase 1 of Two-Phase Key Rotation (F-02).
        Requires signature with current active key.
        Derives pending key and returns it. Old key remains valid during transition.
        """

        def _execute_rotation():
            with transaction.atomic():
                try:
                    device = (
                        Device.objects.select_for_update()
                        .filter(id=pk, user=request.user)
                        .get()
                    )
                except Device.DoesNotExist:
                    return Response(
                        {"detail": "Device not found."},
                        status=status.HTTP_404_NOT_FOUND,
                    )

                if not device.is_active:
                    raise exceptions.PermissionDenied(
                        "Cannot rotate secret for revoked device."
                    )

                # Generate pending key version
                next_version = device.key_version + 1
                new_raw_secret = DeviceHMACSigner.derive_device_secret(
                    device_id=device.id,
                    user_id=request.user.id,
                    key_version=next_version,
                    master_key_version=device.master_key_version,
                )
                pending_hash = hashlib.sha256(
                    new_raw_secret.encode("utf-8")
                ).hexdigest()

                device.pending_key_version = next_version
                device.pending_secret_hash = pending_hash
                device.save(
                    update_fields=[
                        "pending_key_version",
                        "pending_secret_hash",
                    ]
                )

                expires_at = timezone.now() + timedelta(minutes=15)
                data = {
                    "id": device.id,
                    "pending_key_version": next_version,
                    "new_raw_secret": new_raw_secret,
                    "expires_at": expires_at,
                }
                serializer = DeviceRotationResponseSerializer(data)
                return Response(serializer.data, status=status.HTTP_200_OK)

        return handle_idempotent_request(request, _execute_rotation)

    @action(detail=True, methods=["post"], url_path="confirm-rotation")
    def confirm_rotation(self, request, pk=None):
        """
        Phase 2 of Two-Phase Key Rotation (F-02).
        Client must sign this request using the new pending key.
        Upon verification, pending key is promoted to active and old key is invalidated.
        """

        def _execute_confirm():
            with transaction.atomic():
                try:
                    device = (
                        Device.objects.select_for_update()
                        .filter(id=pk, user=request.user)
                        .get()
                    )
                except Device.DoesNotExist:
                    return Response(
                        {"detail": "Device not found."},
                        status=status.HTTP_404_NOT_FOUND,
                    )

                if not device.is_active:
                    raise exceptions.PermissionDenied(
                        "Cannot confirm rotation for revoked device."
                    )

                if (
                    not device.pending_key_version
                    or not device.pending_secret_hash
                ):
                    return Response(
                        {"detail": "No pending key rotation found for device."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                # Validate headers
                timestamp_str = request.headers.get("X-Device-Timestamp")
                nonce = request.headers.get("X-Device-Nonce")
                signature = request.headers.get("X-Device-Signature")

                if not all([timestamp_str, nonce, signature]):
                    raise exceptions.AuthenticationFailed(
                        "Missing required cryptographic headers for confirmation."
                    )

                try:
                    client_timestamp = int(timestamp_str)
                except (ValueError, TypeError):
                    raise exceptions.ParseError(
                        "Invalid X-Device-Timestamp format."
                    )

                if abs(int(timezone.now().timestamp()) - client_timestamp) > 300:
                    raise ClockSkewException(
                        "Clock skew exceeds allowable window."
                    )

                # Verify signature using pending key
                is_valid = DeviceHMACSigner.verify_pending_signature(
                    device=device,
                    request=request,
                    client_signature=signature,
                    timestamp_str=timestamp_str,
                    nonce=nonce,
                )
                if not is_valid:
                    raise exceptions.AuthenticationFailed(
                        "Invalid pending device HMAC signature."
                    )

                # Claim nonce only after valid signature
                if not NonceStore.claim_nonce(
                    device_id=device.id, nonce=nonce, ttl_seconds=600
                ):
                    raise NonceReplayException("Nonce has already been used.")

                # Atomically promote pending key to active
                device.key_version = device.pending_key_version
                device.secret_hash = device.pending_secret_hash
                device.pending_key_version = None
                device.pending_secret_hash = ""
                device.last_seen_at = timezone.now()
                device.save(
                    update_fields=[
                        "key_version",
                        "secret_hash",
                        "pending_key_version",
                        "pending_secret_hash",
                        "last_seen_at",
                    ]
                )

                data = {
                    "id": device.id,
                    "status": "rotation_confirmed",
                    "key_version": device.key_version,
                    "confirmed_at": timezone.now(),
                }
                serializer = DeviceConfirmRotationResponseSerializer(data)
                return Response(serializer.data, status=status.HTTP_200_OK)

        return handle_idempotent_request(request, _execute_confirm)

    @action(detail=True, methods=["post"], url_path="verify")
    def verify(self, request, pk=None):
        """
        Device verification and heartbeat endpoint.
        Updates last_seen_at timestamp.
        """
        device = getattr(request, "device", None) or self.get_object()
        device.last_seen_at = timezone.now()
        device.save(update_fields=["last_seen_at"])

        data = {
            "id": device.id,
            "authenticated": True,
            "is_active": device.is_active,
            "server_time": timezone.now(),
            "key_version": device.key_version,
            "last_seen_at": device.last_seen_at,
        }
        serializer = DeviceVerifyResponseSerializer(data)
        return Response(serializer.data, status=status.HTTP_200_OK)
