import hashlib
import io
import json
import os
import pickle
import tempfile
import time
import numpy as np

from sklearn.neighbors import KNeighborsClassifier
from sklearn.model_selection import train_test_split
from sklearn.metrics import (
    accuracy_score,
    precision_score,
    recall_score,
    f1_score,
    confusion_matrix
)

if __package__:
    from .app_paths import get_models_dir
else:
    from app_paths import get_models_dir


class KNNModelManager:
    """
    KNN model manager with rejection logic.

    The important improvement here is that KNN is no longer forced
    to classify every input as one of the registered gestures.

    A prediction is rejected as UNKNOWN when:
        1. Confidence is too low
        2. Nearest training sample is too far away
        3. Best class is too close to second-best class

    This prevents random/unregistered hand poses from triggering
    registered actions.
    """

    def __init__(self, base_model_dir=None, user_id=None, **kwargs):

        resolved_base = kwargs.get("model_dir", base_model_dir)
        self.base_model_dir = resolved_base if resolved_base is not None else get_models_dir()
        self.user_id = user_id

        if self.user_id is not None:
            self.model_dir = os.path.join(
                self.base_model_dir,
                f"user_{self.user_id}"
            )
        else:
            self.model_dir = self.base_model_dir

        os.makedirs(self.model_dir, exist_ok=True)

        self.model_path = os.path.join(
            self.model_dir,
            "model.pkl"
        )

        self.labels_path = os.path.join(
            self.model_dir,
            "labels.pkl"
        )

        self.npz_path = os.path.join(
            self.model_dir,
            "model.npz"
        )

        self.meta_path = os.path.join(
            self.model_dir,
            "artifact_meta.json"
        )

        self.model = None
        self._last_artifact_info = None

        self.label_map = {}
        self.inv_label_map = {}

        # --------------------------------------------------
        # REJECTION SETTINGS
        # --------------------------------------------------

        self.default_confidence_threshold = 0.80

        # Initial value.
        # This should be tuned using your own dataset later.
        self.default_distance_threshold = 0.55

        # Difference between best and second-best class.
        self.default_margin_threshold = 0.15

        # Store thresholds loaded from model if available
        self.confidence_threshold = (
            self.default_confidence_threshold
        )

        self.distance_threshold = (
            self.default_distance_threshold
        )

        self.margin_threshold = (
            self.default_margin_threshold
        )

    def set_user(self, user_id):
        """
        Switch active model context to a specific user.
        Loads the user's independent model if present; otherwise unloads.
        """
        self.user_id = user_id

        if self.user_id is not None:
            self.model_dir = os.path.join(
                self.base_model_dir,
                f"user_{self.user_id}"
            )
        else:
            self.model_dir = self.base_model_dir

        os.makedirs(self.model_dir, exist_ok=True)

        self.model_path = os.path.join(
            self.model_dir,
            "model.pkl"
        )

        self.labels_path = os.path.join(
            self.model_dir,
            "labels.pkl"
        )

        self.npz_path = os.path.join(
            self.model_dir,
            "model.npz"
        )

        self.meta_path = os.path.join(
            self.model_dir,
            "artifact_meta.json"
        )

        if not self.load_model():
            self.unload_model()
            return False

        return True

    def unload_model(self):
        """
        Unload in-memory model and reset label mappings.
        """
        self.model = None
        self.label_map = {}
        self.inv_label_map = {}

    def migrate_legacy_model(self, target_user_id):
        """
        Safe opt-in migration: Copies root legacy model/labels to user-specific
        directory without altering or deleting the original root model files.
        """
        root_model = os.path.join(self.base_model_dir, "model.pkl")
        root_labels = os.path.join(self.base_model_dir, "labels.pkl")

        if not (os.path.exists(root_model) and os.path.exists(root_labels)):
            return False, "Legacy root model files not found."

        dest_dir = os.path.join(self.base_model_dir, f"user_{target_user_id}")
        os.makedirs(dest_dir, exist_ok=True)

        dest_model = os.path.join(dest_dir, "model.pkl")
        dest_labels = os.path.join(dest_dir, "labels.pkl")

        import shutil
        shutil.copy2(root_model, dest_model)
        shutil.copy2(root_labels, dest_labels)

        if self.user_id == target_user_id:
            self.load_model()

        return True, f"Legacy model successfully copied to user_{target_user_id}."

    # ======================================================
    # TRAIN MODEL
    # ======================================================

    def train(self, X, y, k=5, test_size=0.2):

        if len(X) < 5:
            raise ValueError(
                "Insufficient dataset size. "
                "At least 5 samples are required."
            )

        # --------------------------------------------------
        # Convert input
        # --------------------------------------------------

        X = np.asarray(
            X,
            dtype=np.float32
        )

        y = np.asarray(y)

        if X.ndim != 2:
            raise ValueError(
                f"Feature matrix must be 2-dimensional. "
                f"Received shape: {X.shape}"
            )

        # --------------------------------------------------
        # Check feature dimension
        # --------------------------------------------------

        print(
            f"[KNN] Training feature shape: {X.shape}"
        )

        # --------------------------------------------------
        # Label mapping
        # --------------------------------------------------

        unique_labels = sorted(
            list(set(y))
        )

        if len(unique_labels) < 2:
            raise ValueError(
                "At least 2 different gestures are required."
            )

        self.label_map = {
            name: idx
            for idx, name in enumerate(unique_labels)
        }

        self.inv_label_map = {
            idx: name
            for idx, name in enumerate(unique_labels)
        }

        y_encoded = np.array(
            [
                self.label_map[label]
                for label in y
            ],
            dtype=np.int32
        )

        # --------------------------------------------------
        # Check samples per class
        # --------------------------------------------------

        class_counts = {}

        for label in unique_labels:
            class_counts[label] = int(
                np.sum(y == label)
            )

        print(
            "[KNN] Samples per gesture:"
        )

        for label, count in class_counts.items():
            print(
                f"    {label}: {count}"
            )

        # --------------------------------------------------
        # Train / test split
        # --------------------------------------------------

        t_start = time.time()

        try:

            X_train, X_test, y_train, y_test = (
                train_test_split(
                    X,
                    y_encoded,
                    test_size=test_size,
                    random_state=42,
                    stratify=y_encoded
                )
            )

        except ValueError:

            print(
                "[KNN] Stratified split unavailable. "
                "Using normal split."
            )

            X_train, X_test, y_train, y_test = (
                train_test_split(
                    X,
                    y_encoded,
                    test_size=test_size,
                    random_state=42
                )
            )

        # --------------------------------------------------
        # K value
        # --------------------------------------------------

        actual_k = min(
            int(k),
            len(X_train)
        )

        actual_k = max(
            1,
            actual_k
        )

        print(
            f"[KNN] Using K = {actual_k}"
        )

        # --------------------------------------------------
        # Train evaluation model
        # --------------------------------------------------

        evaluation_model = (
            KNeighborsClassifier(
                n_neighbors=actual_k,
                weights="distance",
                metric="euclidean"
            )
        )

        evaluation_model.fit(
            X_train,
            y_train
        )

        training_time = (
            time.time() - t_start
        )

        # --------------------------------------------------
        # Evaluation
        # --------------------------------------------------

        y_pred = evaluation_model.predict(
            X_test
        )

        accuracy = accuracy_score(
            y_test,
            y_pred
        )

        precision = precision_score(
            y_test,
            y_pred,
            average="macro",
            zero_division=0
        )

        recall = recall_score(
            y_test,
            y_pred,
            average="macro",
            zero_division=0
        )

        f1 = f1_score(
            y_test,
            y_pred,
            average="macro",
            zero_division=0
        )

        matrix = confusion_matrix(
            y_test,
            y_pred,
            labels=list(
                range(len(unique_labels))
            )
        )

        # --------------------------------------------------
        # Final model trained on ALL samples
        # --------------------------------------------------

        self.model = (
            KNeighborsClassifier(
                n_neighbors=min(
                    actual_k,
                    len(X)
                ),
                weights="distance",
                metric="euclidean"
            )
        )

        self.model.fit(
            X,
            y_encoded
        )

        # --------------------------------------------------
        # SAVE MODEL (Atomic + NPZ Export)
        # --------------------------------------------------

        self._last_artifact_info = self.save_model(
            training_X=X,
            training_y=y_encoded,
            knn_k=min(actual_k, len(X)),
        )

        print(
            "[KNN] Model saved successfully."
        )

        return {
            "accuracy": float(accuracy),
            "precision": float(precision),
            "recall": float(recall),
            "f1_score": float(f1),
            "confusion_matrix": matrix.tolist(),
            "labels": unique_labels,
            "training_time": training_time,
            "sample_count": len(X),
            "k": actual_k,
            "confidence_threshold": (
                self.confidence_threshold
            ),
            "distance_threshold": (
                self.distance_threshold
            ),
            "margin_threshold": (
                self.margin_threshold
            )
        }

    # ======================================================
    # SAVE MODEL (ATOMIC)
    # ======================================================

    @staticmethod
    def _atomic_write_bytes(target_path: str, data_bytes: bytes):
        target_dir = os.path.dirname(os.path.abspath(target_path))
        os.makedirs(target_dir, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(dir=target_dir, prefix=".tmp_", suffix=".part")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data_bytes)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, target_path)
        except Exception:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            raise

    @classmethod
    def build_npz_package(
        cls,
        X,
        y_encoded,
        label_map: dict,
        inv_label_map: dict,
        knn_k: int,
        confidence_threshold: float,
        distance_threshold: float,
        margin_threshold: float,
    ) -> dict:
        X_arr = np.ascontiguousarray(np.asarray(X, dtype=np.float32))
        y_arr = np.ascontiguousarray(np.asarray(y_encoded, dtype=np.int32))
        if X_arr.ndim != 2 or X_arr.shape[1] != 127:
            raise ValueError(f"Expected X shape (N, 127), got {X_arr.shape}")
        if y_arr.ndim != 1 or y_arr.shape[0] != X_arr.shape[0]:
            raise ValueError(f"Expected y shape ({X_arr.shape[0]},), got {y_arr.shape}")

        buf = io.BytesIO()
        np.savez(buf, X=X_arr, y=y_arr)
        npz_bytes = buf.getvalue()
        weights_checksum = hashlib.sha256(npz_bytes).hexdigest()

        str_inv_label_map = {str(k): str(v) for k, v in inv_label_map.items()}
        meta_dict = {
            "pipeline_version": "v1-127d",
            "feature_dimension": 127,
            "n_samples": int(X_arr.shape[0]),
            "n_classes": int(len(label_map)),
            "knn_k": int(max(1, min(int(knn_k), 15))),
            "knn_weights": "distance",
            "knn_metric": "euclidean",
            "confidence_threshold": float(confidence_threshold),
            "distance_threshold": float(distance_threshold),
            "margin_threshold": float(margin_threshold),
            "label_map": {str(k): int(v) for k, v in label_map.items()},
            "inv_label_map": str_inv_label_map,
        }
        canonical_meta = json.dumps(meta_dict, sort_keys=True, separators=(",", ":"))
        metadata_checksum = hashlib.sha256(canonical_meta.encode("utf-8")).hexdigest()
        return {
            "npz_bytes": npz_bytes,
            "metadata": meta_dict,
            "weights_checksum": weights_checksum,
            "metadata_checksum": metadata_checksum,
        }

    def save_model(self, training_X=None, training_y=None, knn_k=None):
        os.makedirs(self.model_dir, exist_ok=True)
        model_bytes = pickle.dumps(self.model)
        payload = {
            "label_map": self.label_map,
            "inv_label_map": self.inv_label_map,
            "confidence_threshold": self.confidence_threshold,
            "distance_threshold": self.distance_threshold,
            "margin_threshold": self.margin_threshold,
        }
        labels_bytes = pickle.dumps(payload)

        artifact_info = None
        if (
            training_X is not None
            and training_y is not None
            and self.model is not None
            and np.asarray(training_X).ndim == 2
            and np.asarray(training_X).shape[1] == 127
            and 5 <= len(training_X) <= 100000
            and 2 <= len(self.label_map) <= 1000
        ):
            k_eff = knn_k if knn_k is not None else getattr(self.model, "n_neighbors", 5)
            artifact_info = self.build_npz_package(
                training_X,
                training_y,
                self.label_map,
                self.inv_label_map,
                k_eff,
                self.confidence_threshold,
                self.distance_threshold,
                self.margin_threshold,
            )
            self._atomic_write_bytes(self.npz_path, artifact_info["npz_bytes"])
            meta_record = {
                "metadata": artifact_info["metadata"],
                "weights_checksum": artifact_info["weights_checksum"],
                "metadata_checksum": artifact_info["metadata_checksum"],
            }
            self._atomic_write_bytes(
                self.meta_path,
                json.dumps(meta_record, sort_keys=True, separators=(",", ":")).encode("utf-8"),
            )

        self._atomic_write_bytes(self.model_path, model_bytes)
        self._atomic_write_bytes(self.labels_path, labels_bytes)
        return artifact_info

    @classmethod
    def install_validated_npz_for_user(
        cls,
        base_model_dir: str,
        user_id: int,
        X: np.ndarray,
        y: np.ndarray,
        metadata: dict,
        npz_bytes: bytes,
        weights_checksum: str,
        metadata_checksum: str,
    ) -> str:
        """
        Reconstructs KNeighborsClassifier strictly from validated NPZ arrays using
        trusted local scikit-learn code and installs artifacts atomically for `user_id`.
        """
        if user_id is None:
            raise ValueError("user_id is required to install a user model artifact.")

        user_dir = os.path.join(base_model_dir, f"user_{int(user_id)}")
        os.makedirs(user_dir, exist_ok=True)

        k_eff = max(1, min(int(metadata["knn_k"]), len(X)))
        clf = KNeighborsClassifier(
            n_neighbors=k_eff,
            weights=str(metadata["knn_weights"]),
            metric=str(metadata["knn_metric"]),
        )
        clf.fit(X, y)

        label_map = {str(k): int(v) for k, v in metadata["label_map"].items()}
        inv_label_map = {int(k): str(v) for k, v in metadata["inv_label_map"].items()}
        labels_payload = {
            "label_map": label_map,
            "inv_label_map": inv_label_map,
            "confidence_threshold": float(metadata["confidence_threshold"]),
            "distance_threshold": float(metadata["distance_threshold"]),
            "margin_threshold": float(metadata["margin_threshold"]),
        }
        meta_record = {
            "metadata": metadata,
            "weights_checksum": weights_checksum,
            "metadata_checksum": metadata_checksum,
        }

        # Write all files atomically via temp+os.replace
        cls._atomic_write_bytes(os.path.join(user_dir, "model.npz"), npz_bytes)
        cls._atomic_write_bytes(
            os.path.join(user_dir, "artifact_meta.json"),
            json.dumps(meta_record, sort_keys=True, separators=(",", ":")).encode("utf-8"),
        )
        cls._atomic_write_bytes(os.path.join(user_dir, "labels.pkl"), pickle.dumps(labels_payload))
        cls._atomic_write_bytes(os.path.join(user_dir, "model.pkl"), pickle.dumps(clf))
        return user_dir

    # ======================================================
    # LOAD MODEL
    # ======================================================

    def load_model(self):

        if not (
            os.path.exists(
                self.model_path
            )
            and
            os.path.exists(
                self.labels_path
            )
        ):
            return False

        try:

            with open(
                self.model_path,
                "rb"
            ) as f:

                self.model = pickle.load(f)

            with open(
                self.labels_path,
                "rb"
            ) as f:

                data = pickle.load(f)

            self.label_map = data.get(
                "label_map",
                {}
            )

            self.inv_label_map = data.get(
                "inv_label_map",
                {}
            )

            # --------------------------------------------------
            # Load rejection settings if they exist
            # --------------------------------------------------

            self.confidence_threshold = data.get(
                "confidence_threshold",
                self.default_confidence_threshold
            )

            self.distance_threshold = data.get(
                "distance_threshold",
                self.default_distance_threshold
            )

            self.margin_threshold = data.get(
                "margin_threshold",
                self.default_margin_threshold
            )

            print(
                "[KNN] Model loaded successfully."
            )

            print(
                f"[KNN] Confidence threshold: "
                f"{self.confidence_threshold}"
            )

            print(
                f"[KNN] Distance threshold: "
                f"{self.distance_threshold}"
            )

            print(
                f"[KNN] Margin threshold: "
                f"{self.margin_threshold}"
            )

            return True

        except Exception as e:

            print(
                f"[KNN] Model loading error: {e}"
            )

            self.model = None

            return False

    # ======================================================
    # PREDICTION WITH REJECTION
    # ======================================================

    def predict(
        self,
        feature_vector,
        confidence_threshold=None,
        distance_threshold=None,
        margin_threshold=None
    ):
        """
        Returns:

            gesture_name
            confidence

        Registered gesture:
            ("Open_Palm", 0.91)

        Rejected gesture:
            ("Unknown", 0.42)

        IMPORTANT:
        KNN normally always selects a class.
        Our rejection layer allows the system to say UNKNOWN.
        """

        # --------------------------------------------------
        # Load model if necessary
        # --------------------------------------------------

        if self.model is None:

            if not self.load_model():

                return (
                    "Unknown",
                    0.0
                )

        # --------------------------------------------------
        # Use configured thresholds
        # --------------------------------------------------

        if confidence_threshold is None:
            confidence_threshold = (
                self.confidence_threshold
            )

        if distance_threshold is None:
            distance_threshold = (
                self.distance_threshold
            )

        if margin_threshold is None:
            margin_threshold = (
                self.margin_threshold
            )

        # --------------------------------------------------
        # Convert feature vector
        # --------------------------------------------------

        feature_vector = np.asarray(
            feature_vector,
            dtype=np.float32
        ).reshape(
            1,
            -1
        )

        # --------------------------------------------------
        # Check feature dimension
        # --------------------------------------------------

        if hasattr(
            self.model,
            "n_features_in_"
        ):

            expected_features = (
                self.model.n_features_in_
            )

            actual_features = (
                feature_vector.shape[1]
            )

            if (
                expected_features
                != actual_features
            ):

                print(
                    "[KNN] FEATURE DIMENSION ERROR"
                )

                print(
                    f"[KNN] Model expects "
                    f"{expected_features}"
                )

                print(
                    f"[KNN] Received "
                    f"{actual_features}"
                )

                return (
                    "Unknown",
                    0.0
                )

        # ==================================================
        # 1. NEAREST SAMPLE DISTANCE
        # ==================================================

        try:

            distances, indices = (
                self.model.kneighbors(
                    feature_vector,
                    n_neighbors=1
                )
            )

            nearest_distance = float(
                distances[0][0]
            )

        except Exception as e:

            print(
                f"[KNN] Distance calculation error: {e}"
            )

            return (
                "Unknown",
                0.0
            )

        # ==================================================
        # 2. CLASS PROBABILITIES
        # ==================================================

        try:

            probabilities = (
                self.model.predict_proba(
                    feature_vector
                )[0]
            )

        except Exception as e:

            print(
                f"[KNN] Probability error: {e}"
            )

            return (
                "Unknown",
                0.0
            )

        # --------------------------------------------------
        # Best class
        # --------------------------------------------------

        best_idx = int(
            np.argmax(probabilities)
        )

        best_confidence = float(
            probabilities[best_idx]
        )

        # --------------------------------------------------
        # Second best
        # --------------------------------------------------

        sorted_probabilities = np.sort(
            probabilities
        )[::-1]

        if len(
            sorted_probabilities
        ) >= 2:

            second_confidence = float(
                sorted_probabilities[1]
            )

        else:

            second_confidence = 0.0

        # --------------------------------------------------
        # Prediction margin
        # --------------------------------------------------

        prediction_margin = (
            best_confidence
            -
            second_confidence
        )

        gesture_name = (
            self.inv_label_map.get(
                best_idx,
                "Unknown"
            )
        )

        # ==================================================
        # DEBUG INFORMATION
        # ==================================================

        print(
            f"[PREDICT] "
            f"{gesture_name} | "
            f"conf={best_confidence:.3f} | "
            f"distance={nearest_distance:.3f} | "
            f"margin={prediction_margin:.3f}"
        )

        # ==================================================
        # REJECTION 1 — CONFIDENCE
        # ==================================================

        if (
            best_confidence
            <
            confidence_threshold
        ):

            return (
                "Unknown",
                best_confidence
            )

        # ==================================================
        # REJECTION 2 — DISTANCE
        # ==================================================

        if (
            nearest_distance
            >
            distance_threshold
        ):

            return (
                "Unknown",
                best_confidence
            )

        # ==================================================
        # REJECTION 3 — AMBIGUOUS PREDICTION
        # ==================================================

        if (
            prediction_margin
            <
            margin_threshold
        ):

            return (
                "Unknown",
                best_confidence
            )

        # ==================================================
        # ACCEPT
        # ==================================================

        return (
            gesture_name,
            best_confidence
        )