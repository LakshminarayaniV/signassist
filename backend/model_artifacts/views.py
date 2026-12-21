import hashlib
import os
from pathlib import Path
from django.conf import settings
from django.core.exceptions import ValidationError, PermissionDenied
from django.db import transaction
from django.http import HttpResponse
from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.response import Response
from rest_framework.views import APIView

from devices.models import Device
from idempotency.services import handle_idempotent_request
from .models import ModelArtifact
from .serializers import ModelArtifactSerializer, ModelArtifactUploadSerializer
from .services import ModelValidationService, ModelActivationService
from .snapshot_lock import BackupSnapshotInProgressError, ensure_no_backup_quiesce


class ModelArtifactViewSet(viewsets.ReadOnlyModelViewSet):
    """
    Read-only viewset for model artifacts.
    Model updates and activation are forbidden through standard endpoints.
    Provides explicit actions for retrieval of active model, validation, and activation.
    """
    serializer_class = ModelArtifactSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return (
            ModelArtifact.objects.filter(user=self.request.user)
            .defer("weights_blob")
            .order_by("-created_at")
        )

    @action(detail=False, methods=["get"], url_path="active")
    def active(self, request):
        artifact = ModelArtifact.objects.filter(user=request.user, is_active=True).first()
        if not artifact:
            return Response(
                {"detail": "No active model artifact found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        serializer = self.get_serializer(artifact)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @action(detail=True, methods=["post"], url_path="validate")
    def validate(self, request, pk=None):
        def _execute_validate():
            try:
                artifact = self.get_object()
            except Exception:
                return Response({"detail": "Model artifact not found."}, status=status.HTTP_404_NOT_FOUND)

            # Immediate return if already VALIDATED (prevents repeated validation abuse)
            if artifact.validation_status == "VALIDATED":
                serializer = self.get_serializer(artifact)
                return Response(serializer.data, status=status.HTTP_200_OK)

            try:
                ensure_no_backup_quiesce(settings.MEDIA_ROOT)
            except BackupSnapshotInProgressError as exc:
                return Response(
                    {"detail": str(exc)},
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    headers={"Retry-After": "5"},
                )

            validated_artifact = ModelValidationService.validate_artifact(artifact.id)
            serializer = self.get_serializer(validated_artifact)
            return Response(serializer.data, status=status.HTTP_200_OK)

        return handle_idempotent_request(request, _execute_validate)

    @action(detail=True, methods=["post"], url_path="activate")
    def activate(self, request, pk=None):
        def _execute_activate():
            try:
                artifact = self.get_object()
            except Exception:
                return Response({"detail": "Model artifact not found."}, status=status.HTTP_404_NOT_FOUND)

            try:
                ensure_no_backup_quiesce(settings.MEDIA_ROOT)
            except BackupSnapshotInProgressError as exc:
                return Response(
                    {"detail": str(exc)},
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    headers={"Retry-After": "5"},
                )

            try:
                activated_artifact = ModelActivationService.activate_artifact(request.user, artifact.id)
            except ValidationError as exc:
                msg = exc.message if hasattr(exc, "message") else str(exc)
                return Response({"detail": msg}, status=status.HTTP_400_BAD_REQUEST)
            except PermissionDenied as exc:
                return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)

            serializer = self.get_serializer(activated_artifact)
            return Response(serializer.data, status=status.HTTP_200_OK)

        return handle_idempotent_request(request, _execute_activate)

    @action(detail=True, methods=["get"], url_path="download")
    def download(self, request, pk=None):
        """
        Securely streams a validated, active NPZ model artifact belonging to the
        authenticated user. Rejects invalid, inactive, revoked-device, missing,
        tampered, or path-escaping artifacts without exposing filesystem paths.
        """
        try:
            artifact = self.get_object()
        except Exception:
            return Response(
                {"detail": "Model artifact not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if artifact.user_id != request.user.id:
            return Response(
                {"detail": "Model artifact not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if artifact.validation_status != "VALIDATED":
            return Response(
                {"detail": "Only validated model artifacts can be downloaded."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not artifact.is_active:
            return Response(
                {"detail": "Only the active model artifact can be downloaded."},
                status=status.HTTP_409_CONFLICT,
            )

        if not artifact.device_id:
            return Response(
                {"detail": "Artifact has no associated active device."},
                status=status.HTTP_403_FORBIDDEN,
            )

        device = Device.objects.filter(id=artifact.device_id).first()
        if not device or device.user_id != request.user.id or not device.is_active:
            return Response(
                {"detail": "Training device is inactive or unauthorized."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if artifact.weights_blob is not None:
            payload = bytes(artifact.weights_blob)
            file_size = len(payload)
            if file_size <= 0 or file_size > ModelArtifactUploadSerializer.MAX_UPLOAD_SIZE:
                return Response(
                    {"detail": "Model artifact file size is invalid."},
                    status=status.HTTP_409_CONFLICT,
                )
            if hashlib.sha256(payload).hexdigest() != artifact.weights_checksum:
                return Response(
                    {"detail": "Model artifact integrity check failed."},
                    status=status.HTTP_409_CONFLICT,
                )
            response = HttpResponse(payload, content_type="application/octet-stream")
            response["Content-Disposition"] = f'attachment; filename="{artifact.id}.npz"'
            response["Content-Length"] = str(file_size)
            response["X-Content-Type-Options"] = "nosniff"
            response["Cache-Control"] = "no-store"
            response["X-Artifact-Id"] = str(artifact.id)
            response["X-Weights-Checksum"] = artifact.weights_checksum
            response["X-Metadata-Checksum"] = artifact.metadata_checksum
            return response

        raw_weights_path = (artifact.weights_path or "").strip()
        if not raw_weights_path:
            return Response(
                {"detail": "Model artifact file not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if ".." in Path(raw_weights_path).parts or os.path.islink(raw_weights_path):
            return Response(
                {"detail": "Model artifact file access denied."},
                status=status.HTTP_403_FORBIDDEN,
            )

        expected_user_dir = (
            Path(settings.MEDIA_ROOT).resolve()
            / "artifacts"
            / f"user_{request.user.id}"
        ).resolve()
        resolved_path = Path(raw_weights_path).resolve(strict=False)

        if (
            not resolved_path.is_relative_to(expected_user_dir)
            or resolved_path.parent != expected_user_dir
            or resolved_path.name != f"{artifact.id}.npz"
            or resolved_path.is_symlink()
        ):
            return Response(
                {"detail": "Model artifact file access denied."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not resolved_path.is_file():
            return Response(
                {"detail": "Model artifact file not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        file_size = resolved_path.stat().st_size
        if file_size <= 0 or file_size > ModelArtifactUploadSerializer.MAX_UPLOAD_SIZE:
            return Response(
                {"detail": "Model artifact file size is invalid."},
                status=status.HTTP_409_CONFLICT,
            )

        # Verify file integrity before returning bytes (bounded by MAX_UPLOAD_SIZE = 15 MB)
        sha256 = hashlib.sha256()
        chunks = []
        with open(resolved_path, "rb") as fh:
            while chunk := fh.read(65536):
                sha256.update(chunk)
                chunks.append(chunk)
        if sha256.hexdigest() != artifact.weights_checksum:
            return Response(
                {"detail": "Model artifact integrity check failed."},
                status=status.HTTP_409_CONFLICT,
            )

        payload = b"".join(chunks)
        response = HttpResponse(payload, content_type="application/octet-stream")
        response["Content-Disposition"] = f'attachment; filename="{artifact.id}.npz"'
        response["Content-Length"] = str(file_size)
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "no-store"
        response["X-Artifact-Id"] = str(artifact.id)
        response["X-Weights-Checksum"] = artifact.weights_checksum
        response["X-Metadata-Checksum"] = artifact.metadata_checksum
        return response


class ModelArtifactUploadView(APIView):
    """
    Multipart upload view for model artifacts.
    Stores the raw .npz file safely and registers a PENDING artifact row.
    Never marks an artifact as VALIDATED and never activates an artifact.
    """
    parser_classes = [MultiPartParser, FormParser]
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, *args, **kwargs):
        def _execute_upload():
            try:
                ensure_no_backup_quiesce(settings.MEDIA_ROOT)
            except BackupSnapshotInProgressError as exc:
                return Response(
                    {"detail": str(exc)},
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    headers={"Retry-After": "5"},
                )

            serializer = ModelArtifactUploadSerializer(data=request.data, context={"request": request})
            serializer.is_valid(raise_exception=True)

            user = request.user
            weights_file = serializer.validated_data["weights_file"]

            file_path = None
            artifact = None

            try:
                with transaction.atomic():
                    # Step 1: Create artifact row (status=PENDING, is_active=False)
                    artifact = serializer.save()

                    storage_mode = getattr(settings, "MEDIA_STORAGE_MODE", "fs")
                    if storage_mode == "db":
                        weights_file.seek(0)
                        payload = b"".join(weights_file.chunks())
                        artifact.weights_blob = payload
                        artifact.weights_path = ""
                        artifact.save(update_fields=["weights_blob", "weights_path"])
                    else:
                        # Step 2: Establish safe physical storage directory
                        storage_dir = os.path.join(str(settings.MEDIA_ROOT), "artifacts", f"user_{user.id}")
                        os.makedirs(storage_dir, exist_ok=True)

                        # Step 3: Safe server-controlled file naming: <artifact_uuid>.npz
                        file_path = os.path.join(storage_dir, f"{artifact.id}.npz")

                        # Step 4: Stream upload to disk
                        weights_file.seek(0)
                        with open(file_path, "wb") as destination:
                            for chunk in weights_file.chunks():
                                destination.write(chunk)

                        # Step 5: Update artifact weights_path
                        artifact.weights_path = file_path
                        artifact.save(update_fields=["weights_path"])

            except Exception as exc:
                # Atomic rollback cleanup: if file was written or DB commit failed, remove disk file
                if file_path and os.path.exists(file_path):
                    try:
                        os.remove(file_path)
                    except OSError:
                        pass
                raise exc

            # Return 202 Accepted: Artifact is stored and pending validation in Stage 2.3.3
            response_serializer = ModelArtifactSerializer(artifact)
            return Response(response_serializer.data, status=status.HTTP_202_ACCEPTED)

        return handle_idempotent_request(request, _execute_upload)
