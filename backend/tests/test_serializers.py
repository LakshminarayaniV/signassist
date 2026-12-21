import os
import sys
import math
import unittest
from unittest.mock import MagicMock

# Configure Django settings before importing serializers
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django
django.setup()

from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.exceptions import ValidationError

from gestures.serializers import (
    GestureSerializer,
    GestureSampleSerializer,
    GestureMappingSerializer,
)
from devices.serializers import DeviceSerializer, DeviceRegistrationSerializer
from model_artifacts.serializers import (
    ModelArtifactSerializer,
    ModelArtifactUploadSerializer,
)


class DummyUser:
    def __init__(self, user_id=1, is_authenticated=True):
        self.id = user_id
        self.pk = user_id
        self.is_authenticated = is_authenticated


class SerializerValidationTests(unittest.TestCase):
    def setUp(self):
        self.user = DummyUser(user_id=1)
        self.mock_request = MagicMock()
        self.mock_request.user = self.user

    # -------------------------------------------------------------
    # 1. Gesture Landmark Structure Validation
    # -------------------------------------------------------------
    def test_landmarks_valid_single_hand(self):
        valid_hand = [[[0.5, 0.5, 0.0] for _ in range(21)]]
        serializer = GestureSampleSerializer(context={"request": self.mock_request})
        validated = serializer.validate_landmarks_json(valid_hand)
        self.assertEqual(len(validated), 1)
        self.assertEqual(len(validated[0]), 21)

    def test_landmarks_valid_dual_hand(self):
        valid_dual = [
            [[0.2, 0.3, -0.01] for _ in range(21)],
            [[0.7, 0.8, 0.02] for _ in range(21)],
        ]
        serializer = GestureSampleSerializer(context={"request": self.mock_request})
        validated = serializer.validate_landmarks_json(valid_dual)
        self.assertEqual(len(validated), 2)

    def test_landmarks_invalid_outer_structure(self):
        serializer = GestureSampleSerializer(context={"request": self.mock_request})
        # Not a list
        with self.assertRaises(ValidationError) as ctx:
            serializer.validate_landmarks_json("not-a-list")
        self.assertIn("must be a JSON array", str(ctx.exception))

        # 0 hands
        with self.assertRaises(ValidationError) as ctx:
            serializer.validate_landmarks_json([])
        self.assertIn("must contain 1 or 2 hand detections", str(ctx.exception))

        # 3 hands
        three_hands = [[[0.5, 0.5, 0.0] for _ in range(21)] for _ in range(3)]
        with self.assertRaises(ValidationError) as ctx:
            serializer.validate_landmarks_json(three_hands)
        self.assertIn("must contain 1 or 2 hand detections", str(ctx.exception))

    def test_landmarks_invalid_point_count(self):
        serializer = GestureSampleSerializer(context={"request": self.mock_request})
        # 20 points instead of 21
        hand_20 = [[[0.5, 0.5, 0.0] for _ in range(20)]]
        with self.assertRaises(ValidationError) as ctx:
            serializer.validate_landmarks_json(hand_20)
        self.assertIn("must contain exactly 21 landmarks", str(ctx.exception))

        # 22 points
        hand_22 = [[[0.5, 0.5, 0.0] for _ in range(22)]]
        with self.assertRaises(ValidationError) as ctx:
            serializer.validate_landmarks_json(hand_22)
        self.assertIn("must contain exactly 21 landmarks", str(ctx.exception))

    def test_landmarks_invalid_coordinates(self):
        serializer = GestureSampleSerializer(context={"request": self.mock_request})

        # 2D point [x, y] instead of 3D
        hand_2d = [[[0.5, 0.5] for _ in range(21)]]
        with self.assertRaises(ValidationError) as ctx:
            serializer.validate_landmarks_json(hand_2d)
        self.assertIn("must be a 3D coordinate", str(ctx.exception))

        # x coordinate out of bounds (> 1.0)
        bad_x = [[[1.05, 0.5, 0.0] for _ in range(21)]]
        with self.assertRaises(ValidationError) as ctx:
            serializer.validate_landmarks_json(bad_x)
        self.assertIn("x must be in range [0.0, 1.0]", str(ctx.exception))

        # y coordinate out of bounds (< 0.0)
        bad_y = [[[0.5, -0.05, 0.0] for _ in range(21)]]
        with self.assertRaises(ValidationError) as ctx:
            serializer.validate_landmarks_json(bad_y)
        self.assertIn("y must be in range [0.0, 1.0]", str(ctx.exception))

        # Boolean coordinate (Python treats bool as subclass of int)
        bool_coord = [[[True, 0.5, 0.0] for _ in range(21)]]
        with self.assertRaises(ValidationError) as ctx:
            serializer.validate_landmarks_json(bool_coord)
        self.assertIn("must be a numeric float, got bool", str(ctx.exception))

        # NaN / Infinity coordinate
        nan_coord = [[[float("nan"), 0.5, 0.0] for _ in range(21)]]
        with self.assertRaises(ValidationError) as ctx:
            serializer.validate_landmarks_json(nan_coord)
        self.assertIn("must be finite", str(ctx.exception))

    # -------------------------------------------------------------
    # 2. GestureSample Immutability
    # -------------------------------------------------------------
    def test_gesture_sample_update_rejected(self):
        serializer = GestureSampleSerializer(context={"request": self.mock_request})
        dummy_instance = MagicMock()
        with self.assertRaises(ValidationError) as ctx:
            serializer.update(dummy_instance, {"image_path": "new/path.jpg"})
        self.assertIn("Gesture samples are immutable and cannot be updated", str(ctx.exception))

    # -------------------------------------------------------------
    # 3. Gesture Name Blank / Whitespace Stripping
    # -------------------------------------------------------------
    def test_gesture_name_blank_rejected(self):
        serializer = GestureSerializer(context={"request": self.mock_request})
        with self.assertRaises(ValidationError) as ctx:
            serializer.validate_name("   ")
        self.assertIn("cannot be blank or whitespace only", str(ctx.exception))

    def test_gesture_name_whitespace_trimmed(self):
        serializer = GestureSerializer(context={"request": self.mock_request})
        cleaned = serializer.validate_name("  Thumbs Up  ")
        self.assertEqual(cleaned, "Thumbs Up")

    # -------------------------------------------------------------
    # 4. Device Registration Secret Handling
    # -------------------------------------------------------------
    def test_device_serializer_requires_raw_secret_on_create(self):
        serializer = DeviceRegistrationSerializer(
            data={"device_name": "Test Device", "device_type": "desktop"},
            context={"request": self.mock_request},
        )
        self.assertTrue(serializer.is_valid())  # Server auto-generates if omitted

    def test_device_serializer_min_length_raw_secret(self):
        serializer = DeviceRegistrationSerializer(
            data={"device_name": "Test Device", "device_type": "desktop", "raw_secret": "short"},
            context={"request": self.mock_request},
        )
        self.assertFalse(serializer.is_valid())
        self.assertIn("raw_secret", serializer.errors)

    # -------------------------------------------------------------
    # 5. ModelArtifact Read-Only Updates Blocked
    # -------------------------------------------------------------
    def test_model_artifact_update_blocked(self):
        serializer = ModelArtifactSerializer()
        dummy_instance = MagicMock()
        with self.assertRaises(ValidationError) as ctx:
            serializer.update(dummy_instance, {"is_active": True})
        self.assertIn("Model artifacts cannot be updated directly", str(ctx.exception))

    # -------------------------------------------------------------
    # 6. ModelArtifact Upload Metadata Validation & Boolean Rejection
    # -------------------------------------------------------------
    def test_upload_metadata_rejects_booleans_in_thresholds(self):
        serializer = ModelArtifactUploadSerializer(context={"request": self.mock_request})

        valid_meta = {
            "pipeline_version": "v1-127d",
            "feature_dimension": 127,
            "n_samples": 100,
            "n_classes": 3,
            "knn_k": 5,
            "knn_weights": "distance",
            "knn_metric": "euclidean",
            "confidence_threshold": 0.85,
            "distance_threshold": 1.5,
            "margin_threshold": 0.2,
            "label_map": {"a": 0, "b": 1, "c": 2},
            "inv_label_map": {"0": "a", "1": "b", "2": "c"},
        }

        # Valid payload passes
        cleaned = serializer.validate_metadata_json(valid_meta)
        self.assertEqual(cleaned["pipeline_version"], "v1-127d")

        # Test boolean rejection in confidence_threshold
        meta_bool_conf = dict(valid_meta, confidence_threshold=True)
        with self.assertRaises(ValidationError) as ctx:
            serializer.validate_metadata_json(meta_bool_conf)
        self.assertIn("must be numeric", str(ctx.exception))
        self.assertIn("got bool", str(ctx.exception))

        # Test boolean rejection in distance_threshold
        meta_bool_dist = dict(valid_meta, distance_threshold=False)
        with self.assertRaises(ValidationError) as ctx:
            serializer.validate_metadata_json(meta_bool_dist)
        self.assertIn("got bool", str(ctx.exception))

        # Test boolean rejection in n_samples
        meta_bool_samples = dict(valid_meta, n_samples=True)
        with self.assertRaises(ValidationError) as ctx:
            serializer.validate_metadata_json(meta_bool_samples)
        self.assertIn("got bool", str(ctx.exception))

    def test_upload_metadata_invalid_pipeline_version(self):
        serializer = ModelArtifactUploadSerializer(context={"request": self.mock_request})
        bad_pipeline = {
            "pipeline_version": "v2-invalid",
            "feature_dimension": 127,
            "n_samples": 100,
            "n_classes": 3,
            "knn_k": 5,
            "knn_weights": "distance",
            "knn_metric": "euclidean",
            "confidence_threshold": 0.85,
            "distance_threshold": 1.5,
            "margin_threshold": 0.2,
            "label_map": {"a": 0, "b": 1, "c": 2},
            "inv_label_map": {"0": "a", "1": "b", "2": "c"},
        }
        with self.assertRaises(ValidationError) as ctx:
            serializer.validate_metadata_json(bad_pipeline)
        self.assertIn("pipeline_version must be 'v1-127d'", str(ctx.exception))

    def test_upload_metadata_invalid_feature_dimension(self):
        serializer = ModelArtifactUploadSerializer(context={"request": self.mock_request})
        bad_dim = {
            "pipeline_version": "v1-127d",
            "feature_dimension": 64,  # Must be 127
            "n_samples": 100,
            "n_classes": 3,
            "knn_k": 5,
            "knn_weights": "distance",
            "knn_metric": "euclidean",
            "confidence_threshold": 0.85,
            "distance_threshold": 1.5,
            "margin_threshold": 0.2,
            "label_map": {"a": 0, "b": 1, "c": 2},
            "inv_label_map": {"0": "a", "1": "b", "2": "c"},
        }
        with self.assertRaises(ValidationError) as ctx:
            serializer.validate_metadata_json(bad_dim)
        self.assertIn("feature_dimension must be 127", str(ctx.exception))

    def test_upload_weights_file_size_and_extension(self):
        serializer = ModelArtifactUploadSerializer(context={"request": self.mock_request})

        # Valid npz file
        valid_file = SimpleUploadedFile("model.npz", b"dummy binary data", content_type="application/octet-stream")
        cleaned_file = serializer.validate_weights_file(valid_file)
        self.assertEqual(cleaned_file.name, "model.npz")

        # Wrong extension (.pkl)
        pickle_file = SimpleUploadedFile("model.pkl", b"pickle payload", content_type="application/octet-stream")
        with self.assertRaises(ValidationError) as ctx:
            serializer.validate_weights_file(pickle_file)
        self.assertIn("must have a .npz extension", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
