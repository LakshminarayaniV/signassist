import uuid
from django.conf import settings
from django.db import models


class Gesture(models.Model):
    id = models.BigAutoField(primary_key=True)
    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        related_name="gestures",
    )
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=500, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "name"],
                name="unique_gesture_name_per_user",
            ),
        ]
        indexes = [
            models.Index(fields=["uuid"], name="gestures_gesture_uuid_idx"),
            models.Index(fields=["user"], name="gestures_gesture_user_id_idx"),
        ]

    def __str__(self):
        return f"{self.name} (User {self.user_id})"


class GestureSample(models.Model):
    COORDINATE_SPACE_CHOICES = [
        ("normalized_unit", "Normalized Unit [0.0, 1.0]"),
        ("pixel_int_z_float", "Desktop Pixel Int (X, Y) + Normalized Z"),
    ]

    id = models.BigAutoField(primary_key=True)
    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    gesture = models.ForeignKey(
        Gesture,
        on_delete=models.CASCADE,
        related_name="samples",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        related_name="gesture_samples",
    )
    landmarks_json = models.JSONField()
    coordinate_space = models.CharField(
        max_length=32,
        choices=COORDINATE_SPACE_CHOICES,
        default="normalized_unit",
    )
    capture_width = models.PositiveIntegerField(null=True, blank=True)
    capture_height = models.PositiveIntegerField(null=True, blank=True)
    image_path = models.CharField(max_length=500, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                check=(
                    models.Q(coordinate_space="normalized_unit")
                    | (
                        models.Q(coordinate_space="pixel_int_z_float")
                        & models.Q(capture_width__isnull=False)
                        & models.Q(capture_height__isnull=False)
                        & models.Q(capture_width__gte=16)
                        & models.Q(capture_width__lte=16384)
                        & models.Q(capture_height__gte=16)
                        & models.Q(capture_height__lte=16384)
                    )
                ),
                name="valid_sample_coordinate_space_and_dims",
            ),
        ]
        indexes = [
            models.Index(fields=["gesture"], name="gestures_sample_gesture_idx"),
            models.Index(fields=["user"], name="gestures_sample_user_idx"),
        ]

    def __str__(self):
        return f"Sample {self.id} for Gesture {self.gesture_id} (User {self.user_id})"


class GestureMapping(models.Model):
    id = models.BigAutoField(primary_key=True)
    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    gesture = models.ForeignKey(
        Gesture,
        on_delete=models.CASCADE,
        related_name="mappings",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        related_name="gesture_mappings",
    )
    action_type = models.CharField(max_length=60)
    action_param = models.CharField(max_length=500, blank=True, default="")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["gesture"],
                condition=models.Q(is_active=True),
                name="unique_active_mapping_per_gesture",
            ),
        ]
        indexes = [
            models.Index(fields=["gesture"], name="gestures_map_gesture_idx"),
            models.Index(fields=["user", "is_active"], name="gestures_map_user_act_idx"),
        ]

    def __str__(self):
        return f"Mapping {self.action_type} for Gesture {self.gesture_id} (User {self.user_id})"
