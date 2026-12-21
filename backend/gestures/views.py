import hashlib
from django.db import IntegrityError, OperationalError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import exceptions, permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response

from idempotency.models import OutboxMessage
from idempotency.services import (
    IdempotentModelViewSetMixin,
    handle_idempotent_request,
    is_transaction_abort_error,
)
from .models import Gesture, GestureSample, GestureMapping
from .serializers import (
    GestureSerializer,
    GestureSampleSerializer,
    GestureMappingSerializer,
)


class ActiveMappingConflictException(exceptions.APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "An active mapping already exists for this gesture. Deactivate it first."
    default_code = "active_mapping_conflict"


class GestureSamplePagination(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 100


class GestureViewSet(IdempotentModelViewSetMixin, viewsets.ModelViewSet):
    serializer_class = GestureSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Gesture.objects.filter(user=self.request.user).order_by("name")

    def perform_destroy(self, instance):
        with transaction.atomic():
            OutboxMessage.objects.create(
                user=instance.user,
                event_type="gesture.deleted",
                payload={"uuid": str(instance.uuid)},
                dedup_key=hashlib.sha256(f"gesture.deleted:{instance.uuid}:{timezone.now().timestamp()}".encode("utf-8")).hexdigest(),
                status="PENDING",
            )
            instance.delete()

    @action(detail=True, methods=["get"], url_path="samples", pagination_class=GestureSamplePagination)
    def samples(self, request, pk=None):
        # Scoped lookup: raises 404 if gesture does not exist or belongs to another user
        gesture = self.get_object()
        queryset = GestureSample.objects.filter(gesture=gesture, user=request.user).order_by("-created_at")
        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = GestureSampleSerializer(page, many=True, context={"request": request})
            return self.get_paginated_response(serializer.data)
        serializer = GestureSampleSerializer(queryset, many=True, context={"request": request})
        return Response(serializer.data)


class GestureSampleViewSet(viewsets.GenericViewSet, viewsets.mixins.CreateModelMixin, viewsets.mixins.ListModelMixin, viewsets.mixins.RetrieveModelMixin, viewsets.mixins.DestroyModelMixin):
    serializer_class = GestureSampleSerializer
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = GestureSamplePagination

    MAX_BIGINT = 9223372036854775807

    def get_queryset(self):
        qs = GestureSample.objects.filter(user=self.request.user).order_by("-created_at")
        gesture_id = self.request.query_params.get("gesture_id")
        if gesture_id is not None and gesture_id != "":
            try:
                gesture_id_int = int(gesture_id)
            except (TypeError, ValueError):
                raise exceptions.ValidationError(
                    {"gesture_id": "Invalid gesture_id; must be a positive integer."}
                )
            if gesture_id_int <= 0 or gesture_id_int > self.MAX_BIGINT:
                raise exceptions.ValidationError(
                    {"gesture_id": "Invalid gesture_id; must be a positive integer."}
                )
            # Enforce that the specified gesture belongs to request.user
            get_object_or_404(Gesture, id=gesture_id_int, user=self.request.user)
            qs = qs.filter(gesture_id=gesture_id_int)
        return qs

    def create(self, request, *args, **kwargs):
        return handle_idempotent_request(
            request, lambda: super(GestureSampleViewSet, self).create(request, *args, **kwargs)
        )

    def destroy(self, request, *args, **kwargs):
        return handle_idempotent_request(
            request, lambda: super(GestureSampleViewSet, self).destroy(request, *args, **kwargs)
        )

    def perform_destroy(self, instance):
        with transaction.atomic():
            OutboxMessage.objects.create(
                user=instance.user,
                event_type="sample.deleted",
                payload={"uuid": str(instance.uuid), "gesture_uuid": str(instance.gesture.uuid)},
                dedup_key=hashlib.sha256(f"sample.deleted:{instance.uuid}:{timezone.now().timestamp()}".encode("utf-8")).hexdigest(),
                status="PENDING",
            )
            instance.delete()


class GestureMappingViewSet(IdempotentModelViewSetMixin, viewsets.ModelViewSet):
    serializer_class = GestureMappingSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return GestureMapping.objects.filter(user=self.request.user).order_by("-created_at")

    def _save_mapping(self, serializer, instance=None):
        gesture = serializer.validated_data.get("gesture") or (instance.gesture if instance else None)
        is_active = serializer.validated_data.get(
            "is_active",
            instance.is_active if instance else True,
        )
        try:
            with transaction.atomic():
                if gesture is not None and is_active:
                    Gesture.objects.select_for_update().filter(
                        id=gesture.id,
                        user=self.request.user,
                    ).first()
                    conflict_qs = GestureMapping.objects.filter(gesture=gesture, is_active=True)
                    if instance is not None:
                        conflict_qs = conflict_qs.exclude(id=instance.id)
                    if conflict_qs.exists():
                        raise serializers.ValidationError(
                            {"is_active": "An active mapping already exists for this gesture. Deactivate it first."}
                        )
                serializer.save()
        except IntegrityError as exc:
            raise ActiveMappingConflictException() from exc
        except OperationalError as exc:
            if is_transaction_abort_error(exc):
                raise ActiveMappingConflictException() from exc
            raise

    def perform_create(self, serializer):
        # User is automatically bound to request.user in serializer.create()
        self._save_mapping(serializer)

    def perform_update(self, serializer):
        # Ownership of mapping and referenced gesture is validated in serializer and scoped in queryset
        self._save_mapping(serializer, instance=serializer.instance)

    def perform_destroy(self, instance):
        with transaction.atomic():
            OutboxMessage.objects.create(
                user=instance.user,
                event_type="mapping.deleted",
                payload={"uuid": str(instance.uuid)},
                dedup_key=hashlib.sha256(f"mapping.deleted:{instance.uuid}:{timezone.now().timestamp()}".encode("utf-8")).hexdigest(),
                status="PENDING",
            )
            instance.delete()
