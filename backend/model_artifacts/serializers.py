import hashlib
import json
from rest_framework import serializers
from devices.models import Device
from .models import ModelArtifact


class ModelArtifactSerializer(serializers.ModelSerializer):
    device_id = serializers.UUIDField(source="device.id", read_only=True, allow_null=True)

    class Meta:
        model = ModelArtifact
        fields = [
            "id",
            "device_id",
            "trained_on_device_name",
            "trained_on_device_uuid",
            "validation_status",
            "is_active",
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
            "weights_checksum",
            "metadata_checksum",
            "validation_error",
            "created_at",
            "validated_at",
            "activated_at",
        ]
        read_only_fields = fields

    def update(self, instance, validated_data):
        raise serializers.ValidationError(
            "Model artifacts cannot be updated directly. Model activation must be performed via the dedicated activation endpoint."
        )


class ModelArtifactUploadSerializer(serializers.Serializer):
    device_id = serializers.UUIDField(required=True)
    weights_file = serializers.FileField(required=True)
    metadata_json = serializers.JSONField(required=True)

    MAX_UPLOAD_SIZE = 15 * 1024 * 1024  # 15 MB

    def validate_device_id(self, value):
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            raise serializers.ValidationError("Authentication required to associate device.")

        device = Device.objects.filter(id=value, user=user).first()
        if not device:
            raise serializers.ValidationError("Device not found or belongs to another user.")
        if not device.is_active:
            raise serializers.ValidationError("Device has been revoked and cannot upload model artifacts.")
        return device

    def validate_weights_file(self, value):
        if value.size > self.MAX_UPLOAD_SIZE:
            raise serializers.ValidationError(
                f"Weights file size ({value.size} bytes) exceeds maximum allowed size of 15 MB."
            )
        name = getattr(value, "name", "").lower()
        if not name.endswith(".npz"):
            raise serializers.ValidationError("Weights file must have a .npz extension.")
        return value

    def validate_metadata_json(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("metadata_json must be a JSON object.")

        required_fields = [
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
        ]
        for f in required_fields:
            if f not in value:
                raise serializers.ValidationError(f"Missing required metadata field: '{f}'.")

        # pipeline_version & feature_dimension invariants
        if value["pipeline_version"] != "v1-127d":
            raise serializers.ValidationError(f"pipeline_version must be 'v1-127d', got '{value['pipeline_version']}'.")
        if value["feature_dimension"] != 127:
            raise serializers.ValidationError(f"feature_dimension must be 127, got {value['feature_dimension']}.")

        # Numeric thresholds: strictly reject Python booleans
        numeric_fields = {
            "n_samples": (int, 5, 100000),
            "n_classes": (int, 2, 1000),
            "knn_k": (int, 1, 15),
            "confidence_threshold": ((int, float), 0.0001, 1.0),
            "distance_threshold": ((int, float), 0.0001, 5.0),
            "margin_threshold": ((int, float), 0.0001, 1.0),
        }

        for field_name, (expected_type, min_val, max_val) in numeric_fields.items():
            val = value[field_name]
            if isinstance(val, bool) or not isinstance(val, expected_type):
                raise serializers.ValidationError(
                    f"Metadata '{field_name}' must be numeric ({expected_type}), got {type(val).__name__}."
                )
            if not (min_val <= val <= max_val):
                raise serializers.ValidationError(
                    f"Metadata '{field_name}' must be within range [{min_val}, {max_val}], got {val}."
                )

        if value["knn_weights"] != "distance":
            raise serializers.ValidationError(f"knn_weights must be 'distance', got '{value['knn_weights']}'.")
        if value["knn_metric"] != "euclidean":
            raise serializers.ValidationError(f"knn_metric must be 'euclidean', got '{value['knn_metric']}'.")

        if not isinstance(value["label_map"], dict) or not isinstance(value["inv_label_map"], dict):
            raise serializers.ValidationError("label_map and inv_label_map must be JSON objects.")

        return value

    def create(self, validated_data):
        device = validated_data["device_id"]
        weights_file = validated_data["weights_file"]
        meta = validated_data["metadata_json"]
        user = self.context["request"].user

        # Compute checksums
        weights_content = weights_file.read()
        weights_checksum = hashlib.sha256(weights_content).hexdigest()

        canonical_metadata = json.dumps(meta, sort_keys=True, separators=(",", ":"))
        metadata_checksum = hashlib.sha256(canonical_metadata.encode("utf-8")).hexdigest()

        return ModelArtifact.objects.create(
            user=user,
            device=device,
            trained_on_device_name=device.device_name,
            trained_on_device_uuid=device.id,
            validation_status="PENDING",
            is_active=False,
            pipeline_version=meta["pipeline_version"],
            feature_dimension=meta["feature_dimension"],
            n_samples=meta["n_samples"],
            n_classes=meta["n_classes"],
            knn_k=meta["knn_k"],
            knn_weights=meta["knn_weights"],
            knn_metric=meta["knn_metric"],
            confidence_threshold=meta["confidence_threshold"],
            distance_threshold=meta["distance_threshold"],
            margin_threshold=meta["margin_threshold"],
            label_map=meta["label_map"],
            inv_label_map=meta["inv_label_map"],
            weights_checksum=weights_checksum,
            metadata_checksum=metadata_checksum,
            weights_path="",  # Populated after physical storage by service layer
        )
