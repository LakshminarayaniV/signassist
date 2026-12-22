import hashlib
import uuid
from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers

from .authentication import DeviceHMACSigner
from .models import Device


class DeviceSerializer(serializers.ModelSerializer):
    """
    Serializer for listing, retrieving, and updating devices.
    Never exposes raw secrets or secret hashes.
    Derives `connection_status` from real authenticated activity (`last_seen_at`),
    never marking a device online simply because it was registered previously.
    """

    connection_status = serializers.SerializerMethodField()

    class Meta:
        model = Device
        fields = [
            "id",
            "device_name",
            "device_type",
            "os_info",
            "is_active",
            "connection_status",
            "key_version",
            "master_key_version",
            "registered_at",
            "last_seen_at",
            "last_sync_pull_at",
            "requires_full_resync",
        ]
        read_only_fields = [
            "id",
            "is_active",
            "connection_status",
            "key_version",
            "master_key_version",
            "registered_at",
            "last_seen_at",
            "last_sync_pull_at",
            "requires_full_resync",
        ]

    def get_connection_status(self, obj):
        if not obj.is_active:
            return "revoked"
        if not obj.last_seen_at:
            return "offline"
        age = timezone.now() - obj.last_seen_at
        if age <= timedelta(minutes=5):
            return "online"
        if age <= timedelta(hours=24):
            return "idle"
        return "offline"


class DeviceRegistrationSerializer(serializers.ModelSerializer):
    """
    Serializer for initial device registration.
    Returns the raw_secret ONCE in the 201 Created response.
    Never exposes secret_hash.
    If raw_secret is omitted by client, derives raw_secret using HKDF-SHA256.
    """

    raw_secret = serializers.CharField(
        required=False,
        min_length=16,
        max_length=128,
        write_only=False,
        help_text="One-time raw registration secret. Returned only once upon registration.",
    )

    class Meta:
        model = Device
        fields = [
            "id",
            "device_name",
            "device_type",
            "os_info",
            "raw_secret",
            "key_version",
            "is_active",
            "registered_at",
            "last_seen_at",
        ]
        read_only_fields = [
            "id",
            "key_version",
            "is_active",
            "registered_at",
            "last_seen_at",
        ]

    def create(self, validated_data):
        user = self.context["request"].user
        device_id = uuid.uuid4()
        key_version = 1
        master_key_version = "v1"

        client_secret = validated_data.pop("raw_secret", None)
        if client_secret:
            raw_secret = client_secret
        else:
            raw_secret = DeviceHMACSigner.derive_device_secret(
                device_id=device_id,
                user_id=user.id,
                key_version=key_version,
                master_key_version=master_key_version,
            )
        secret_hash = hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()

        device = Device.objects.create(
            id=device_id,
            user=user,
            secret_hash=secret_hash,
            key_version=key_version,
            master_key_version=master_key_version,
            **validated_data,
        )
        device._raw_secret = raw_secret
        return device

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        if hasattr(instance, "_raw_secret"):
            ret["raw_secret"] = instance._raw_secret
        else:
            ret.pop("raw_secret", None)
        return ret


class DeviceRotationResponseSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    pending_key_version = serializers.IntegerField()
    new_raw_secret = serializers.CharField()
    expires_at = serializers.DateTimeField()


class DeviceConfirmRotationResponseSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    status = serializers.CharField()
    key_version = serializers.IntegerField()
    confirmed_at = serializers.DateTimeField()


class DeviceVerifyResponseSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    authenticated = serializers.BooleanField(default=True)
    is_active = serializers.BooleanField()
    server_time = serializers.DateTimeField()
    key_version = serializers.IntegerField()
    last_seen_at = serializers.DateTimeField()
