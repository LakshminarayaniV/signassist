import hashlib
import io
import json
import os
import zipfile

import numpy as np

if __package__ and __package__.startswith("signassist."):
    from ..knn_model import KNNModelManager
else:
    from knn_model import KNNModelManager


class ModelValidationError(ValueError):
    """Raised when a remote or local NPZ artifact fails security/schema verification."""


class ModelSyncService:
    """
    Secure NPZ model synchronization engine:
    - Uploads locally trained Phase 1 127D NPZ artifacts, validates & activates on server.
    - Downloads remote active NPZ artifacts, strictly validates ZIP/checksums/dtypes/
      dimensions/bijection with `allow_pickle=False`, reconstructs KNN locally,
      and activates atomically per user without replacing working models on failure.
    """

    MAX_UPLOAD_BYTES = 15 * 1024 * 1024
    MAX_UNCOMPRESSED_ENTRY_BYTES = 60 * 1024 * 1024
    MAX_UNCOMPRESSED_TOTAL_BYTES = 100 * 1024 * 1024
    MAX_COMPRESSION_RATIO = 25.0

    def __init__(self, db_manager, base_model_dir: str = "models"):
        self.db_manager = db_manager
        self.base_model_dir = base_model_dir

    def record_local_trained_model(self, local_user_id: int, device_uuid: str = "") -> int:
        """
        Records a newly trained local model artifact (created by KNNModelManager.train)
        in `local_model_artifacts` atomically as active for `local_user_id`.
        """
        user_dir = os.path.join(self.base_model_dir, f"user_{int(local_user_id)}")
        npz_path = os.path.join(user_dir, "model.npz")
        meta_path = os.path.join(user_dir, "artifact_meta.json")
        if not (os.path.exists(npz_path) and os.path.exists(meta_path)):
            return None

        with open(meta_path, "r", encoding="utf-8") as fh:
            meta_record = json.load(fh)
        meta = meta_record["metadata"]
        w_hash = meta_record["weights_checksum"]
        m_hash = meta_record["metadata_checksum"]

        with self.db_manager.get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "UPDATE local_model_artifacts SET is_active = 0 WHERE local_user_id = ? AND is_active = 1",
                (local_user_id,),
            )
            cur = conn.execute(
                """
                INSERT INTO local_model_artifacts (
                    local_user_id, remote_artifact_uuid, trained_on_device_uuid,
                    pipeline_version, feature_dimension, n_samples, n_classes, knn_k,
                    weights_checksum, metadata_checksum, validation_status, is_active,
                    source, local_dir, activated_at
                )
                VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, 'VALIDATED', 1, 'local', ?, CURRENT_TIMESTAMP)
                """,
                (
                    local_user_id,
                    device_uuid or "",
                    meta["pipeline_version"],
                    int(meta["feature_dimension"]),
                    int(meta["n_samples"]),
                    int(meta["n_classes"]),
                    int(meta["knn_k"]),
                    w_hash,
                    m_hash,
                    user_dir,
                ),
            )
            row_id = cur.lastrowid
            conn.commit()
            return row_id

    @classmethod
    def validate_npz_package(
        cls,
        npz_bytes: bytes,
        metadata: dict,
        expected_weights_checksum: str,
        expected_metadata_checksum: str = None,
    ) -> tuple:
        """
        Strictly validates an untrusted NPZ byte payload + metadata dictionary
        using `np.load(..., allow_pickle=False)`. Never touches pickles.
        Returns (X, y, weights_checksum, metadata_checksum).
        """
        if not npz_bytes or len(npz_bytes) > cls.MAX_UPLOAD_BYTES:
            raise ModelValidationError("Model NPZ payload size is empty or exceeds 15 MB ceiling.")

        actual_w_hash = hashlib.sha256(npz_bytes).hexdigest()
        if not expected_weights_checksum or actual_w_hash != expected_weights_checksum:
            raise ModelValidationError("NPZ weights SHA-256 checksum mismatch.")

        if not isinstance(metadata, dict):
            raise ModelValidationError("Artifact metadata must be a JSON object.")

        required_fields = (
            "pipeline_version",
            "feature_dimension",
            "n_samples",
            "n_classes",
            "knn_k",
            "knn_weights",
            "knn_metric",
            "confidence_threshold",
            "distance_threshold",
            "margin_threshold",
            "label_map",
            "inv_label_map",
        )
        for field in required_fields:
            if field not in metadata:
                raise ModelValidationError(f"Missing required metadata field: '{field}'.")

        if metadata["pipeline_version"] != "v1-127d":
            raise ModelValidationError(
                f"Incompatible pipeline_version '{metadata['pipeline_version']}'."
            )
        if metadata["feature_dimension"] != 127:
            raise ModelValidationError(
                f"Incompatible feature_dimension '{metadata['feature_dimension']}'."
            )
        if metadata["knn_weights"] != "distance" or metadata["knn_metric"] != "euclidean":
            raise ModelValidationError("Unsupported KNN weights or distance metric.")

        bounds = {
            "n_samples": (int, 5, 100000),
            "n_classes": (int, 2, 1000),
            "knn_k": (int, 1, 15),
            "confidence_threshold": ((int, float), 0.0001, 1.0),
            "distance_threshold": ((int, float), 0.0001, 5.0),
            "margin_threshold": ((int, float), 0.0001, 1.0),
        }
        for name, (tp, lo, hi) in bounds.items():
            val = metadata[name]
            if isinstance(val, bool) or not isinstance(val, tp) or not (lo <= val <= hi):
                raise ModelValidationError(f"Invalid metadata field '{name}': {val!r}.")

        canonical_dict = {k: metadata[k] for k in required_fields}
        canonical_meta = json.dumps(canonical_dict, sort_keys=True, separators=(",", ":"))
        actual_m_hash = hashlib.sha256(canonical_meta.encode("utf-8")).hexdigest()
        if expected_metadata_checksum and actual_m_hash != expected_metadata_checksum:
            raise ModelValidationError("Artifact metadata SHA-256 checksum mismatch.")

        # Validate ZIP structure before np.load
        bio = io.BytesIO(npz_bytes)
        try:
            zf = zipfile.ZipFile(bio, "r")
        except zipfile.BadZipFile as exc:
            raise ModelValidationError(f"Invalid ZIP/NPZ archive: {exc}")

        with zf:
            infos = zf.infolist()
            names = [i.filename for i in infos]
            if len(names) != len(set(names)) or set(names) != {"X.npy", "y.npy"}:
                raise ModelValidationError(f"Unexpected NPZ archive entries: {names}")

            total_uncompressed = 0
            for info in infos:
                if "/" in info.filename or "\\" in info.filename or ".." in info.filename:
                    raise ModelValidationError(f"Illegal archive entry name: {info.filename}")
                total_uncompressed += info.file_size
                if info.file_size > cls.MAX_UNCOMPRESSED_ENTRY_BYTES:
                    raise ModelValidationError("NPZ entry uncompressed size exceeds 60 MB limit.")
                if info.compress_size > 0 and (info.file_size / info.compress_size) > cls.MAX_COMPRESSION_RATIO:
                    raise ModelValidationError("NPZ compression ratio exceeds 25:1 safety threshold.")
            if total_uncompressed > cls.MAX_UNCOMPRESSED_TOTAL_BYTES:
                raise ModelValidationError("NPZ total uncompressed size exceeds 100 MB limit.")

        # Safe load strictly forbidding pickle / object arrays
        bio.seek(0)
        try:
            with np.load(bio, allow_pickle=False) as archive:
                if "X" not in archive or "y" not in archive:
                    raise ModelValidationError("Missing 'X' or 'y' array in NPZ archive.")
                X = archive["X"]
                y = archive["y"]
        except ValueError as exc:
            raise ModelValidationError(f"Refused unsafe/pickled NPZ array: {exc}")

        if X.dtype != np.float32 or X.ndim != 2 or X.shape[1] != 127:
            raise ModelValidationError(f"Invalid X shape/dtype: {X.shape}, {X.dtype}")
        if X.shape[0] != metadata["n_samples"]:
            raise ModelValidationError("X sample count does not match metadata n_samples.")
        if not np.isfinite(X).all():
            raise ModelValidationError("X contains non-finite values.")

        if y.dtype != np.int32 or y.ndim != 1 or y.shape[0] != X.shape[0]:
            raise ModelValidationError(f"Invalid y shape/dtype: {y.shape}, {y.dtype}")
        C = metadata["n_classes"]
        uniq = np.unique(y)
        if len(uniq) != C or int(uniq.min()) != 0 or int(uniq.max()) != C - 1:
            raise ModelValidationError("y classes must be contiguous 0..n_classes-1.")
        if metadata["knn_k"] > X.shape[0]:
            raise ModelValidationError("knn_k cannot exceed sample count.")

        # Bijective label map validation
        label_map = metadata["label_map"]
        inv_label_map = metadata["inv_label_map"]
        if not isinstance(label_map, dict) or not isinstance(inv_label_map, dict):
            raise ModelValidationError("label_map and inv_label_map must be JSON objects.")
        if len(label_map) != C or len(inv_label_map) != C:
            raise ModelValidationError("Label map sizes do not match n_classes.")
        for label_name, idx in label_map.items():
            if not isinstance(idx, int) or not (0 <= idx < C):
                raise ModelValidationError(f"Invalid class index {idx!r} in label_map.")
            if inv_label_map.get(str(idx)) != label_name:
                raise ModelValidationError("Label map bijection verification failed.")

        return X, y, actual_w_hash, actual_m_hash

    def _get_active_local_record(self, local_user_id: int):
        with self.db_manager.get_connection() as conn:
            row = conn.execute(
                """
                SELECT * FROM local_model_artifacts
                WHERE local_user_id = ? AND is_active = 1
                ORDER BY id DESC LIMIT 1
                """,
                (local_user_id,),
            ).fetchone()
            return dict(row) if row else None

    def sync_models_for_user(
        self,
        local_user_id: int,
        device_uuid: str,
        client,
        remote_active_model: dict = None,
    ) -> dict:
        """
        Synchronizes active model artifacts for `local_user_id`:
        1. Uploads & activates an un-uploaded local active NPZ model first.
        2. Otherwise checks remote active model and safely downloads/validates/installs
           into `models/user_<id>/` if newer/different from local active model.
        """
        local_active = self._get_active_local_record(local_user_id)

        # Case 1: Locally trained un-uploaded model takes priority over remote pull
        if local_active and local_active["source"] == "local" and not local_active["remote_artifact_uuid"]:
            uploaded = self._upload_and_activate_local(local_user_id, device_uuid, client, local_active)
            return {"action": "uploaded", "activated": False, **uploaded}

        # Case 2: Resolve active remote model metadata (from pull or explicit GET)
        remote_info = remote_active_model
        if remote_info is None:
            try:
                remote_info = client.get_active_model_artifact()
            except Exception:
                remote_info = None

        if not remote_info:
            return {"action": "none", "activated": False}

        remote_id = str(remote_info["id"])
        remote_checksum = remote_info.get("weights_checksum", "")
        if local_active and (
            local_active.get("remote_artifact_uuid") == remote_id
            or (remote_checksum and local_active.get("weights_checksum") == remote_checksum)
        ):
            return {"action": "up_to_date", "activated": False, "artifact_id": remote_id}

        installed = self.download_and_activate_remote(local_user_id, client, remote_id)
        return {"action": "downloaded", "activated": True, **installed}

    def _upload_and_activate_local(
        self, local_user_id: int, device_uuid: str, client, local_record: dict
    ) -> dict:
        local_dir = local_record.get("local_dir") or os.path.join(
            self.base_model_dir, f"user_{int(local_user_id)}"
        )
        npz_path = os.path.join(local_dir, "model.npz")
        meta_path = os.path.join(local_dir, "artifact_meta.json")
        if not (os.path.exists(npz_path) and os.path.exists(meta_path)):
            return {"artifact_id": None}

        with open(npz_path, "rb") as fh:
            npz_bytes = fh.read()
        with open(meta_path, "r", encoding="utf-8") as fh:
            meta_record = json.load(fh)
        meta = meta_record["metadata"]

        up_res = client.upload_model_artifact(device_uuid, npz_bytes, meta)
        artifact_id = str(up_res["id"])
        val_res = client.validate_model_artifact(artifact_id)
        if val_res.get("validation_status") != "VALIDATED":
            raise ModelValidationError(
                f"Server validation failed: {val_res.get('validation_error', 'unknown error')}"
            )
        act_res = client.activate_model_artifact(artifact_id)

        with self.db_manager.get_connection() as conn:
            conn.execute(
                """
                UPDATE local_model_artifacts
                SET remote_artifact_uuid = ?,
                    trained_on_device_uuid = ?,
                    validation_status = 'VALIDATED'
                WHERE id = ? AND local_user_id = ?
                """,
                (artifact_id, device_uuid, local_record["id"], local_user_id),
            )
            conn.commit()
        return {"artifact_id": artifact_id, "server_active": bool(act_res.get("is_active"))}

    def download_and_activate_remote(self, local_user_id: int, client, artifact_id: str) -> dict:
        detail = client.get_model_artifact_detail(artifact_id)
        if detail.get("validation_status") != "VALIDATED" or not detail.get("is_active"):
            raise ModelValidationError("Remote artifact is not validated and active.")

        npz_bytes, headers = client.download_model_artifact(artifact_id)
        header_w_hash = headers.get("X-Weights-Checksum") or headers.get("x-weights-checksum")
        header_m_hash = headers.get("X-Metadata-Checksum") or headers.get("x-metadata-checksum")

        expected_w_hash = detail["weights_checksum"]
        expected_m_hash = detail["metadata_checksum"]
        if header_w_hash and header_w_hash != expected_w_hash:
            raise ModelValidationError("Download response weights checksum header mismatch.")
        if header_m_hash and header_m_hash != expected_m_hash:
            raise ModelValidationError("Download response metadata checksum header mismatch.")

        meta_keys = (
            "pipeline_version",
            "feature_dimension",
            "n_samples",
            "n_classes",
            "knn_k",
            "knn_weights",
            "knn_metric",
            "confidence_threshold",
            "distance_threshold",
            "margin_threshold",
            "label_map",
            "inv_label_map",
        )
        metadata = {k: detail[k] for k in meta_keys}

        # Strict security validation BEFORE touching disk or DB
        X, y, actual_w_hash, actual_m_hash = self.validate_npz_package(
            npz_bytes=npz_bytes,
            metadata=metadata,
            expected_weights_checksum=expected_w_hash,
            expected_metadata_checksum=expected_m_hash,
        )

        # Atomic local KNN reconstruction & disk replacement
        user_dir = KNNModelManager.install_validated_npz_for_user(
            base_model_dir=self.base_model_dir,
            user_id=local_user_id,
            X=X,
            y=y,
            metadata=metadata,
            npz_bytes=npz_bytes,
            weights_checksum=actual_w_hash,
            metadata_checksum=actual_m_hash,
        )

        # Atomic SQLite active swap
        with self.db_manager.get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "UPDATE local_model_artifacts SET is_active = 0 WHERE local_user_id = ? AND is_active = 1",
                (local_user_id,),
            )
            conn.execute(
                """
                INSERT INTO local_model_artifacts (
                    local_user_id, remote_artifact_uuid, trained_on_device_uuid,
                    pipeline_version, feature_dimension, n_samples, n_classes, knn_k,
                    weights_checksum, metadata_checksum, validation_status, is_active,
                    source, local_dir, activated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'VALIDATED', 1, 'remote', ?, CURRENT_TIMESTAMP)
                """,
                (
                    local_user_id,
                    str(artifact_id),
                    str(detail.get("device_id") or detail.get("trained_on_device_uuid") or ""),
                    metadata["pipeline_version"],
                    int(metadata["feature_dimension"]),
                    int(metadata["n_samples"]),
                    int(metadata["n_classes"]),
                    int(metadata["knn_k"]),
                    actual_w_hash,
                    actual_m_hash,
                    user_dir,
                ),
            )
            conn.commit()

        return {
            "artifact_id": str(artifact_id),
            "weights_checksum": actual_w_hash,
            "local_dir": user_dir,
        }
