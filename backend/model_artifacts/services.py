import hashlib
import io
import json
import os
import time
import zipfile
from django.core.exceptions import ValidationError, PermissionDenied
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from devices.models import Device
from .models import ModelArtifact


class ModelValidationService:
    """
    Security-critical model validation service.
    Validates uploaded NPZ archives, array shapes, dtypes, numerical stability,
    and label map reversibility without ever unpickling untrusted data.
    """

    MAX_UNCOMPRESSED_ENTRY_BYTES = 60 * 1024 * 1024   # 60 MB per entry
    MAX_UNCOMPRESSED_TOTAL_BYTES = 100 * 1024 * 1024  # 100 MB total archive
    MAX_COMPRESSION_RATIO = 25.0                       # Max 25:1 ratio

    @classmethod
    def validate_artifact(cls, artifact_id) -> ModelArtifact:
        """
        Validates the specified ModelArtifact.
        Updates validation_status to 'VALIDATED' or 'FAILED' without touching active models.
        Immediately returns if already VALIDATED.
        """
        with transaction.atomic():
            try:
                artifact = ModelArtifact.objects.select_for_update().get(id=artifact_id)
            except ModelArtifact.DoesNotExist:
                raise ValidationError(f"ModelArtifact with id {artifact_id} does not exist.")

            # 1. Prevent repeated validation abuse / redundant work
            if artifact.validation_status == "VALIDATED":
                return artifact

            # Device check: Must belong to user and be active
            if not artifact.device_id:
                return cls._fail(artifact, "Associated device has been deleted.")

            device = Device.objects.filter(id=artifact.device_id, user_id=artifact.user_id).first()
            if not device:
                return cls._fail(artifact, "Device does not belong to the artifact's owner.")
            if not device.is_active:
                return cls._fail(artifact, "Training device has been revoked.")

            # File or DB blob existence
            if artifact.weights_blob is not None:
                try:
                    with io.BytesIO(bytes(artifact.weights_blob)) as fh:
                        cls._verify_file_checksum(fh, artifact.weights_checksum)
                        cls._verify_metadata_checksum(artifact)
                        cls._validate_zip_container(fh)
                        X, y = cls._extract_and_validate_arrays(fh, artifact)
                    cls._validate_label_maps(artifact)
                    cls._verify_knn_reconstruction(X, y, artifact)
                except Exception as exc:
                    return cls._fail(artifact, str(exc))
            else:
                file_path = artifact.weights_path
                if not file_path or not os.path.exists(file_path):
                    return cls._fail(artifact, f"Weights file does not exist at path: {file_path}")

                try:
                    # Open single stable file handle to eliminate TOCTOU race condition
                    with open(file_path, "rb") as fh:
                        cls._verify_file_checksum(fh, artifact.weights_checksum)
                        cls._verify_metadata_checksum(artifact)
                        cls._validate_zip_container(fh)
                        X, y = cls._extract_and_validate_arrays(fh, artifact)

                    cls._validate_label_maps(artifact)
                    cls._verify_knn_reconstruction(X, y, artifact)
                except Exception as exc:
                    return cls._fail(artifact, str(exc))

            # Success: Mark as VALIDATED
            artifact.validation_status = "VALIDATED"
            artifact.validation_error = ""
            artifact.validated_at = timezone.now()
            artifact.save(update_fields=["validation_status", "validation_error", "validated_at"])
            return artifact

    @classmethod
    def _fail(cls, artifact: ModelArtifact, error_message: str) -> ModelArtifact:
        artifact.validation_status = "FAILED"
        artifact.validation_error = error_message[:2000]
        artifact.validated_at = timezone.now()
        artifact.save(update_fields=["validation_status", "validation_error", "validated_at"])
        return artifact

    @classmethod
    def _verify_file_checksum(cls, fh, expected_checksum: str):
        fh.seek(0)
        sha256 = hashlib.sha256()
        while chunk := fh.read(65536):
            sha256.update(chunk)
        actual_weights_hash = sha256.hexdigest()

        if actual_weights_hash != expected_checksum:
            raise ValidationError(
                f"Weights file checksum mismatch: expected {expected_checksum}, got {actual_weights_hash}."
            )

    @classmethod
    def _verify_metadata_checksum(cls, artifact: ModelArtifact):
        meta_dict = {
            "pipeline_version": artifact.pipeline_version,
            "feature_dimension": artifact.feature_dimension,
            "n_samples": artifact.n_samples,
            "n_classes": artifact.n_classes,
            "knn_k": artifact.knn_k,
            "knn_weights": artifact.knn_weights,
            "knn_metric": artifact.knn_metric,
            "confidence_threshold": artifact.confidence_threshold,
            "distance_threshold": artifact.distance_threshold,
            "margin_threshold": artifact.margin_threshold,
            "label_map": artifact.label_map,
            "inv_label_map": artifact.inv_label_map,
        }
        canonical_meta = json.dumps(meta_dict, sort_keys=True, separators=(",", ":"))
        actual_meta_hash = hashlib.sha256(canonical_meta.encode("utf-8")).hexdigest()
        if actual_meta_hash != artifact.metadata_checksum:
            raise ValidationError(
                f"Metadata checksum mismatch: expected {artifact.metadata_checksum}, got {actual_meta_hash}."
            )

    @classmethod
    def _validate_zip_container(cls, file_obj):
        file_obj.seek(0)
        try:
            zf = zipfile.ZipFile(file_obj, "r")
        except zipfile.BadZipFile:
            raise ValidationError("File is not a valid ZIP/NPZ archive.")

        with zf:
            infolist = zf.infolist()
            expected_entries = {"X.npy", "y.npy"}
            entry_names = [info.filename for info in infolist]
            actual_entries = set(entry_names)

            if len(entry_names) != len(actual_entries):
                raise ValidationError("Archive contains duplicate entry names.")

            if actual_entries != expected_entries or len(infolist) != 2:
                raise ValidationError(
                    f"Archive must contain exactly {expected_entries}, found {actual_entries}."
                )

            total_uncompressed = 0
            for info in infolist:
                # Path traversal guard
                if "/" in info.filename or "\\" in info.filename or ".." in info.filename:
                    raise ValidationError(f"Illegal entry filename in archive: {info.filename}")

                total_uncompressed += info.file_size
                if info.file_size > cls.MAX_UNCOMPRESSED_ENTRY_BYTES:
                    raise ValidationError(
                        f"Entry {info.filename} uncompressed size ({info.file_size} bytes) exceeds limit."
                    )

                if info.compress_size > 0:
                    ratio = info.file_size / info.compress_size
                    if ratio > cls.MAX_COMPRESSION_RATIO:
                        raise ValidationError(
                            f"Entry {info.filename} compression ratio ({ratio:.1f}:1) exceeds safety threshold."
                        )

            if total_uncompressed > cls.MAX_UNCOMPRESSED_TOTAL_BYTES:
                raise ValidationError(
                    f"Total uncompressed archive size ({total_uncompressed} bytes) exceeds ceiling."
                )

    @classmethod
    def _extract_and_validate_arrays(cls, file_obj, artifact: ModelArtifact):
        import numpy as np
        # Load safely using allow_pickle=False strictly on the open file object
        file_obj.seek(0)
        try:
            with np.load(file_obj, allow_pickle=False) as data:
                if "X" not in data or "y" not in data:
                    raise ValidationError("Missing 'X' or 'y' array in archive.")
                X = data["X"]
                y = data["y"]
        except ValueError as e:
            raise ValidationError(f"Failed to load arrays safely: {e}")

        # X validations
        if X.dtype != np.float32:
            raise ValidationError(f"X array must have dtype float32, got {X.dtype}.")
        if X.ndim != 2:
            raise ValidationError(f"X array must be 2D, got ndim={X.ndim}.")
        if X.shape[1] != 127:
            raise ValidationError(f"X feature dimension must be 127, got {X.shape[1]}.")

        N = X.shape[0]
        if not (5 <= N <= 100000):
            raise ValidationError(f"Sample count {N} must be within [5, 100000].")
        if N != artifact.n_samples:
            raise ValidationError(f"X sample count {N} does not match metadata n_samples {artifact.n_samples}.")

        if not np.isfinite(X).all():
            raise ValidationError("X array contains NaN or infinite values.")

        # y validations
        if y.dtype != np.int32:
            raise ValidationError(f"y array must have dtype int32, got {y.dtype}.")
        if y.ndim != 1:
            raise ValidationError(f"y array must be 1D, got ndim={y.ndim}.")
        if y.shape[0] != N:
            raise ValidationError(f"y length ({y.shape[0]}) does not match X sample count ({N}).")

        C = artifact.n_classes
        unique_labels = np.unique(y)
        if len(unique_labels) != C:
            raise ValidationError(
                f"Unique classes in y ({len(unique_labels)}) does not match metadata n_classes ({C})."
            )
        if int(unique_labels.min()) != 0 or int(unique_labels.max()) != C - 1:
            raise ValidationError(f"y classes must be contiguous integers from 0 to {C - 1}.")

        # Check every class index has at least one sample
        for c in range(C):
            if np.sum(y == c) == 0:
                raise ValidationError(f"Class index {c} has 0 samples.")

        # KNN k compatibility
        if artifact.knn_k > N:
            raise ValidationError(f"knn_k ({artifact.knn_k}) cannot exceed total sample count ({N}).")

        return X, y

    @classmethod
    def _validate_label_maps(cls, artifact: ModelArtifact):
        label_map = artifact.label_map
        inv_label_map = artifact.inv_label_map
        C = artifact.n_classes

        if len(label_map) != C:
            raise ValidationError(f"label_map size ({len(label_map)}) does not match n_classes ({C}).")
        if len(inv_label_map) != C:
            raise ValidationError(f"inv_label_map size ({len(inv_label_map)}) does not match n_classes ({C}).")

        # Verify bijective reversibility: inv_label_map[str(label_map[name])] == name
        for name, idx in label_map.items():
            if not isinstance(idx, int) or not (0 <= idx < C):
                raise ValidationError(f"Label '{name}' maps to invalid class index {idx}.")
            str_idx = str(idx)
            if str_idx not in inv_label_map:
                raise ValidationError(f"Class index {idx} missing from inv_label_map.")
            if inv_label_map[str_idx] != name:
                raise ValidationError(f"Label map bijection mismatch: {name} -> {idx} -> {inv_label_map[str_idx]}.")

    @classmethod
    def _verify_knn_reconstruction(cls, X, y, artifact: ModelArtifact):
        from sklearn.neighbors import KNeighborsClassifier
        # Fit KNeighborsClassifier using trusted local Scikit-Learn code
        k = min(artifact.knn_k, len(X))
        clf = KNeighborsClassifier(
            n_neighbors=k,
            weights=artifact.knn_weights,
            metric=artifact.knn_metric,
        )
        try:
            clf.fit(X, y)
        except Exception as e:
            raise ValidationError(f"Scikit-learn KNN fit failed: {e}")

        # Quick prediction sanity check on first 3 samples
        test_samples = X[:min(3, len(X))]
        try:
            preds = clf.predict(test_samples)
            probs = clf.predict_proba(test_samples)
            if len(preds) != len(test_samples) or probs.shape[1] != artifact.n_classes:
                raise ValidationError("KNN inference returned unexpected output dimensions.")
        except Exception as e:
            raise ValidationError(f"KNN sanity test failed: {e}")


class ModelActivationService:
    """
    Serializes and executes model activation per user.
    Ensures at most one active model per user at all times.
    """

    @classmethod
    def activate_artifact(cls, user: User, artifact_id) -> ModelArtifact:
        max_retries = 3
        for attempt in range(max_retries):
            try:
                with transaction.atomic():
                    # 1. Lock the user row to serialize concurrent activation requests per user
                    locked_user = User.objects.select_for_update().get(id=user.id)

                    # 2. Lock and fetch the target artifact
                    try:
                        artifact = ModelArtifact.objects.select_for_update().get(
                            id=artifact_id,
                            user=locked_user,
                        )
                    except ModelArtifact.DoesNotExist:
                        raise ValidationError("ModelArtifact not found or does not belong to you.")

                    # 3. Check validation status
                    if artifact.validation_status != "VALIDATED":
                        raise ValidationError(
                            f"Artifact cannot be activated because its status is '{artifact.validation_status}' "
                            f"(must be 'VALIDATED')."
                        )

                    # 4. Check device active ownership with select_for_update() to serialize device revocation
                    if not artifact.device_id:
                        raise ValidationError("Artifact device has been deleted; cannot activate.")

                    try:
                        device = Device.objects.select_for_update().get(id=artifact.device_id)
                    except Device.DoesNotExist:
                        raise ValidationError("Artifact device does not exist.")

                    if device.user_id != locked_user.id:
                        raise PermissionDenied("Training device belongs to another user.")
                    if not device.is_active:
                        raise ValidationError("Training device has been revoked; cannot activate model.")

                    # 5. Atomic swap: Deactivate existing active model, activate selected artifact
                    ModelArtifact.objects.filter(user=locked_user, is_active=True).update(is_active=False)

                    artifact.is_active = True
                    artifact.activated_at = timezone.now()
                    artifact.save(update_fields=["is_active", "activated_at"])

                    return artifact
            except Exception as exc:
                # If PostgreSQL SSI 40001 serialization conflict, retry with brief backoff
                if "could not serialize access" in str(exc).lower() and attempt < max_retries - 1:
                    time.sleep(0.05 * (attempt + 1))
                    continue
                raise exc
