import uuid
from django.conf import settings
from django.db import models


class ModelArtifact(models.Model):
    VALIDATION_STATUS_CHOICES = [
        ("PENDING", "Pending"),
        ("VALIDATED", "Validated"),
        ("FAILED", "Failed"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        related_name="model_artifacts",
    )
    device = models.ForeignKey(
        "devices.Device",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="model_artifacts",
    )
    trained_on_device_name = models.CharField(max_length=120, blank=True, default="")
    trained_on_device_uuid = models.UUIDField(null=True, blank=True, editable=False)
    validation_status = models.CharField(
        max_length=10,
        choices=VALIDATION_STATUS_CHOICES,
        default="PENDING",
    )
    is_active = models.BooleanField(default=False)
    pipeline_version = models.CharField(max_length=20)
    feature_dimension = models.PositiveSmallIntegerField()
    n_samples = models.IntegerField()
    n_classes = models.PositiveSmallIntegerField()
    knn_k = models.PositiveSmallIntegerField()
    knn_weights = models.CharField(max_length=20, default="distance")
    knn_metric = models.CharField(max_length=20, default="euclidean")
    confidence_threshold = models.FloatField()
    distance_threshold = models.FloatField()
    margin_threshold = models.FloatField()
    label_map = models.JSONField()
    inv_label_map = models.JSONField()
    weights_checksum = models.CharField(max_length=64)
    metadata_checksum = models.CharField(max_length=64)
    weights_path = models.CharField(max_length=500, blank=True, default="")
    weights_blob = models.BinaryField(null=True, blank=True)
    validation_error = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    validated_at = models.DateTimeField(null=True, blank=True)
    activated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                check=(
                    models.Q(is_active=False)
                    | (
                        models.Q(validation_status="VALIDATED")
                        & models.Q(device__isnull=False)
                    )
                ),
                name="active_model_must_be_validated_with_device",
            ),
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(is_active=True),
                name="unique_active_model_per_user",
            ),
            models.CheckConstraint(
                check=models.Q(validation_status__in=["PENDING", "VALIDATED", "FAILED"]),
                name="valid_model_validation_status",
            ),
            models.CheckConstraint(
                check=models.Q(n_samples__gte=5) & models.Q(n_samples__lte=100000),
                name="n_samples_range",
            ),
            models.CheckConstraint(
                check=models.Q(n_classes__gte=2),
                name="n_classes_min",
            ),
            models.CheckConstraint(
                check=models.Q(knn_k__gte=1) & models.Q(knn_k__lte=15),
                name="knn_k_range",
            ),
            models.CheckConstraint(
                check=models.Q(confidence_threshold__gt=0.0) & models.Q(confidence_threshold__lte=1.0),
                name="confidence_threshold_range",
            ),
            models.CheckConstraint(
                check=models.Q(distance_threshold__gt=0.0) & models.Q(distance_threshold__lte=5.0),
                name="distance_threshold_range",
            ),
            models.CheckConstraint(
                check=models.Q(margin_threshold__gt=0.0) & models.Q(margin_threshold__lte=1.0),
                name="margin_threshold_range",
            ),
        ]
        indexes = [
            models.Index(fields=["user", "validation_status"], name="model_art_user_stat_idx"),
            models.Index(fields=["user", "is_active"], name="model_art_user_act_idx"),
            models.Index(fields=["device"], name="model_art_device_idx"),
            models.Index(fields=["created_at"], name="model_art_created_idx"),
        ]

    def __str__(self):
        return f"ModelArtifact {self.id} (User {self.user_id}, Status: {self.validation_status}, Active: {self.is_active})"
