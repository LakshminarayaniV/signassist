import math
from rest_framework import serializers
from .models import Gesture, GestureSample, GestureMapping


class GestureSerializer(serializers.ModelSerializer):
    sample_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Gesture
        fields = [
            "id",
            "uuid",
            "name",
            "description",
            "sample_count",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "uuid", "created_at", "updated_at", "sample_count"]

    def validate_name(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Gesture name cannot be blank or whitespace only.")
        return cleaned

    def validate(self, attrs):
        name = attrs.get("name")
        request = self.context.get("request")
        user = getattr(request, "user", None)

        if name and user and user.is_authenticated:
            qs = Gesture.objects.filter(user=user, name__iexact=name)
            if self.instance:
                qs = qs.exclude(id=self.instance.id)
            if qs.exists():
                raise serializers.ValidationError(
                    {"name": "A gesture with this name already exists for your account."}
                )
        return attrs

    def create(self, validated_data):
        user = self.context["request"].user
        return Gesture.objects.create(user=user, **validated_data)


VALID_COORDINATE_SPACES = ("normalized_unit", "pixel_int_z_float")
MIN_CAPTURE_DIM = 16
MAX_CAPTURE_DIM = 16384


def _validate_capture_dim(value, field_name: str):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise serializers.ValidationError({field_name: f"{field_name} must be an integer."})
    if not (MIN_CAPTURE_DIM <= value <= MAX_CAPTURE_DIM):
        raise serializers.ValidationError(
            {field_name: f"{field_name} must be between {MIN_CAPTURE_DIM} and {MAX_CAPTURE_DIM}."}
        )
    return value


def validate_sample_coordinates(
    landmarks_json,
    coordinate_space: str = "normalized_unit",
    capture_width=None,
    capture_height=None,
):
    """
    Validates landmark coordinates according to declared `coordinate_space`:
    - `normalized_unit`: strict 0.0 <= x, y <= 1.0 floats (Stage 2 invariant).
    - `pixel_int_z_float`: requires verified integer capture dimensions and exact
      integer pixel (x, y) within [-dim, 2*dim] off-frame margin + finite float z.
    """
    if coordinate_space not in VALID_COORDINATE_SPACES:
        raise serializers.ValidationError(
            {"coordinate_space": f"Unsupported coordinate_space '{coordinate_space}'."}
        )

    w = _validate_capture_dim(capture_width, "capture_width")
    h = _validate_capture_dim(capture_height, "capture_height")

    if coordinate_space == "pixel_int_z_float" and (w is None or h is None):
        raise serializers.ValidationError(
            {
                "capture_width": "capture_width and capture_height are required for pixel_int_z_float samples."
            }
        )

    if not isinstance(landmarks_json, list):
        raise serializers.ValidationError({"landmarks_json": "landmarks_json must be a JSON array."})

    if len(landmarks_json) not in (1, 2):
        raise serializers.ValidationError(
            {
                "landmarks_json": f"landmarks_json must contain 1 or 2 hand detections, got {len(landmarks_json)}."
            }
        )

    for hand_idx, hand in enumerate(landmarks_json):
        if not isinstance(hand, list):
            raise serializers.ValidationError(
                {"landmarks_json": f"Hand {hand_idx} must be a list of landmarks."}
            )
        if len(hand) != 21:
            raise serializers.ValidationError(
                {
                    "landmarks_json": f"Hand {hand_idx} must contain exactly 21 landmarks, got {len(hand)}."
                }
            )

        for pt_idx, point in enumerate(hand):
            if not isinstance(point, (list, tuple)) or len(point) != 3:
                raise serializers.ValidationError(
                    {
                        "landmarks_json": f"Hand {hand_idx} point {pt_idx} must be a 3D coordinate [x, y, z]."
                    }
                )

            x, y, z = point
            for c_name, c_val in [("x", x), ("y", y), ("z", z)]:
                if isinstance(c_val, bool) or not isinstance(c_val, (int, float)):
                    raise serializers.ValidationError(
                        {
                            "landmarks_json": f"Hand {hand_idx} point {pt_idx} {c_name} must be a numeric float, got {type(c_val).__name__}."
                        }
                    )
                if math.isnan(c_val) or math.isinf(c_val):
                    raise serializers.ValidationError(
                        {
                            "landmarks_json": f"Hand {hand_idx} point {pt_idx} {c_name} must be finite (got {c_val})."
                        }
                    )

            if coordinate_space == "normalized_unit":
                if not (0.0 <= x <= 1.0):
                    raise serializers.ValidationError(
                        {
                            "landmarks_json": f"Hand {hand_idx} point {pt_idx} x must be in range [0.0, 1.0], got {x}."
                        }
                    )
                if not (0.0 <= y <= 1.0):
                    raise serializers.ValidationError(
                        {
                            "landmarks_json": f"Hand {hand_idx} point {pt_idx} y must be in range [0.0, 1.0], got {y}."
                        }
                    )
            else:
                if not isinstance(x, int) or not isinstance(y, int):
                    raise serializers.ValidationError(
                        {
                            "landmarks_json": f"Hand {hand_idx} point {pt_idx} pixel x/y must be integers for pixel_int_z_float."
                        }
                    )
                if not (-w <= x <= 2 * w):
                    raise serializers.ValidationError(
                        {
                            "landmarks_json": f"Hand {hand_idx} point {pt_idx} x ({x}) outside allowed pixel range [{-w}, {2 * w}]."
                        }
                    )
                if not (-h <= y <= 2 * h):
                    raise serializers.ValidationError(
                        {
                            "landmarks_json": f"Hand {hand_idx} point {pt_idx} y ({y}) outside allowed pixel range [{-h}, {2 * h}]."
                        }
                    )
                if not (-10.0 <= float(z) <= 10.0):
                    raise serializers.ValidationError(
                        {
                            "landmarks_json": f"Hand {hand_idx} point {pt_idx} z ({z}) outside expected depth range [-10.0, 10.0]."
                        }
                    )

    return landmarks_json, coordinate_space, w, h


class GestureSampleSerializer(serializers.ModelSerializer):
    gesture_id = serializers.PrimaryKeyRelatedField(
        queryset=Gesture.objects.none(),
        source="gesture",
        write_only=False,
    )
    coordinate_space = serializers.ChoiceField(
        choices=GestureSample.COORDINATE_SPACE_CHOICES,
        default="normalized_unit",
        required=False,
    )
    capture_width = serializers.IntegerField(
        required=False, allow_null=True, min_value=MIN_CAPTURE_DIM, max_value=MAX_CAPTURE_DIM
    )
    capture_height = serializers.IntegerField(
        required=False, allow_null=True, min_value=MIN_CAPTURE_DIM, max_value=MAX_CAPTURE_DIM
    )

    class Meta:
        model = GestureSample
        fields = [
            "id",
            "uuid",
            "gesture_id",
            "landmarks_json",
            "coordinate_space",
            "capture_width",
            "capture_height",
            "image_path",
            "created_at",
        ]
        read_only_fields = ["id", "uuid", "created_at"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request and hasattr(request, "user") and request.user.is_authenticated:
            user_id = getattr(request.user, "pk", getattr(request.user, "id", None))
            if user_id is not None:
                self.fields["gesture_id"].queryset = Gesture.objects.filter(user_id=user_id)

    def validate_landmarks_json(self, value):
        # Preserve direct unit-test calls on serializer.validate_landmarks_json(val)
        # while allowing DRF validate() to enforce cross-field coordinate_space + dims.
        if not hasattr(self, "initial_data"):
            validated, _, _, _ = validate_sample_coordinates(
                value, coordinate_space="normalized_unit"
            )
            return validated
        return value

    def validate(self, attrs):
        landmarks_json = attrs.get("landmarks_json")
        coordinate_space = attrs.get("coordinate_space", "normalized_unit")
        capture_width = attrs.get("capture_width")
        capture_height = attrs.get("capture_height")
        validate_sample_coordinates(
            landmarks_json,
            coordinate_space=coordinate_space,
            capture_width=capture_width,
            capture_height=capture_height,
        )
        return attrs

    def create(self, validated_data):
        user = self.context["request"].user
        return GestureSample.objects.create(user=user, **validated_data)

    def update(self, instance, validated_data):
        raise serializers.ValidationError("Gesture samples are immutable and cannot be updated.")


class GestureMappingSerializer(serializers.ModelSerializer):
    ACTION_TYPE_CHOICES = [
        ("cursor_move", "Cursor Move"),
        ("mouse_click", "Mouse Click"),
        ("volume_control", "Volume Control"),
        ("keyboard_shortcut", "Keyboard Shortcut"),
        ("launch_app", "Launch Application"),
        ("none", "None"),
    ]

    action_type = serializers.ChoiceField(choices=ACTION_TYPE_CHOICES)
    gesture_id = serializers.PrimaryKeyRelatedField(
        queryset=Gesture.objects.none(),
        source="gesture",
    )

    class Meta:
        model = GestureMapping
        fields = [
            "id",
            "uuid",
            "gesture_id",
            "action_type",
            "action_param",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "uuid", "created_at", "updated_at"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request and hasattr(request, "user") and request.user.is_authenticated:
            user_id = getattr(request.user, "pk", getattr(request.user, "id", None))
            if user_id is not None:
                self.fields["gesture_id"].queryset = Gesture.objects.filter(user_id=user_id)

    def validate(self, attrs):
        gesture = attrs.get("gesture") or (self.instance.gesture if self.instance else None)
        is_active = attrs.get("is_active", self.instance.is_active if self.instance else True)

        if gesture and is_active:
            qs = GestureMapping.objects.filter(gesture=gesture, is_active=True)
            if self.instance:
                qs = qs.exclude(id=self.instance.id)
            if qs.exists():
                raise serializers.ValidationError(
                    {"is_active": "An active mapping already exists for this gesture. Deactivate it first."}
                )
        return attrs

    def create(self, validated_data):
        user = self.context["request"].user
        return GestureMapping.objects.create(user=user, **validated_data)
