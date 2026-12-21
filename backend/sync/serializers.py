from django.utils import timezone
from rest_framework import serializers


class MutationItemSerializer(serializers.Serializer):
    mutation_id = serializers.CharField(max_length=64)
    entity_type = serializers.ChoiceField(choices=["gesture", "gesture_sample", "gesture_mapping"])
    operation = serializers.ChoiceField(choices=["UPSERT", "DELETE"])
    entity_uuid = serializers.UUIDField()
    client_timestamp = serializers.DateTimeField(required=False, default=timezone.now)
    data = serializers.DictField(required=False, default=dict)


class SyncPushRequestSerializer(serializers.Serializer):
    device_id = serializers.UUIDField()
    batch_id = serializers.UUIDField()
    mutations = MutationItemSerializer(many=True, allow_empty=False)

    def validate_mutations(self, mutations):
        if len(mutations) > 100:
            raise serializers.ValidationError("Batch size exceeds limit of 100 mutations.")
        return mutations


class SyncPullRequestSerializer(serializers.Serializer):
    device_id = serializers.UUIDField(required=True)
    cursor = serializers.CharField(required=False, allow_null=True, allow_blank=True, default=None)
    since = serializers.CharField(required=False, allow_null=True, allow_blank=True, default=None)
    limit = serializers.IntegerField(min_value=1, max_value=200, default=100, required=False)
