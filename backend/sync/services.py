import base64
import hashlib
import json
from datetime import datetime, timedelta, timezone as dt_timezone
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from rest_framework import serializers as drf_serializers

from devices.models import Device
from gestures.models import Gesture, GestureSample, GestureMapping
from gestures.serializers import validate_sample_coordinates
from idempotency.models import OutboxMessage, TombstoneCompactionCheckpoint
from .models import ActivityEvent, UserSettings
from model_artifacts.models import ModelArtifact


TOMBSTONE_EVENT_TYPES = ("gesture.deleted", "mapping.deleted", "sample.deleted")


class StaleCursorError(Exception):
    """Raised when a device sync cursor is expired, compacted, malformed, or invalidated."""
    pass


class TombstoneRetentionService:
    """
    Explicit bounded tombstone compaction service.
    Never automatically runs during generic OutboxMessage processing; instead
    purges expired SENT deletion tombstones older than the configured retention
    window and advances `TombstoneCompactionCheckpoint.compacted_before` so
    any device returning with an older cursor is safely routed to full resync.
    """

    @classmethod
    def compact_expired_tombstones(cls, retention_days: int = None, dry_run: bool = False) -> dict:
        eff_days = retention_days if retention_days is not None else getattr(
            settings, "SYNC_TOMBSTONE_RETENTION_DAYS", 30
        )
        if isinstance(eff_days, bool) or not isinstance(eff_days, int) or eff_days < 1:
            raise ValueError("retention_days must be a positive integer >= 1.")

        now = timezone.now()
        cutoff = now - timedelta(days=eff_days)

        with transaction.atomic():
            expired_qs = OutboxMessage.objects.filter(
                event_type__in=TOMBSTONE_EVENT_TYPES,
                status="SENT",
                created_at__lt=cutoff,
            )
            eligible_count = expired_qs.count()

            stale_devices_qs = Device.objects.filter(
                is_active=True,
                requires_full_resync=False,
            ).filter(
                Q(last_cursor_timestamp__lt=cutoff)
                | (Q(last_cursor_timestamp__isnull=True) & Q(last_sync_pull_at__lt=cutoff))
            )
            stale_device_count = stale_devices_qs.count()

            if dry_run:
                return {
                    "dry_run": True,
                    "retention_days": eff_days,
                    "cutoff": cutoff.isoformat(),
                    "deleted_tombstones": eligible_count,
                    "marked_stale_devices": stale_device_count,
                }

            deleted_count, _ = expired_qs.delete()
            marked_devices = stale_devices_qs.update(requires_full_resync=True)

            checkpoint, _ = TombstoneCompactionCheckpoint.objects.select_for_update().get_or_create(
                key="global",
                defaults={"compacted_before": cutoff, "deleted_count": deleted_count},
            )
            if checkpoint.compacted_before is None or cutoff > checkpoint.compacted_before:
                checkpoint.compacted_before = cutoff
            checkpoint.deleted_count += deleted_count
            checkpoint.save(update_fields=["compacted_before", "deleted_count", "updated_at"])

            return {
                "dry_run": False,
                "retention_days": eff_days,
                "cutoff": checkpoint.compacted_before.isoformat(),
                "deleted_tombstones": deleted_count,
                "marked_stale_devices": marked_devices,
            }


class SyncEngineService:
    """
    Core synchronization engine orchestrating two-way pull/push synchronization,
    conflict resolution, and transactional outbox event creation.
    """

    @classmethod
    def validate_active_device(cls, user, device_id) -> Device:
        device = Device.objects.filter(id=device_id).first()
        if not device or device.user_id != user.id:
            raise PermissionDenied("Device does not belong to the authenticated user.")
        if not device.is_active:
            raise PermissionDenied("Device has been revoked.")
        return device

    @classmethod
    def process_push_batch(cls, user, device_id, batch_id: str, mutations: list) -> dict:
        device = cls.validate_active_device(user, device_id)

        results = []
        now = timezone.now()

        with transaction.atomic():
            for m in mutations:
                mut_id = m["mutation_id"]
                entity_type = m["entity_type"]
                op = m["operation"]
                entity_uuid = m["entity_uuid"]
                data = m.get("data", {})

                # -------------------------------------------------------------
                # 1. GESTURE MUTATIONS
                # -------------------------------------------------------------
                if entity_type == "gesture":
                    if op == "UPSERT":
                        name = str(data.get("name", "")).strip()
                        description = str(data.get("description", "")).strip()
                        if not name:
                            raise ValidationError(f"Mutation {mut_id}: Gesture name cannot be empty.")

                        # Cross-user UUID collision check
                        if Gesture.objects.filter(uuid=entity_uuid).exclude(user=user).exists():
                            raise ValidationError(f"Mutation {mut_id}: Gesture UUID {entity_uuid} belongs to another user.")

                        # Check if gesture with this UUID already exists for this user
                        gesture = Gesture.objects.filter(user=user, uuid=entity_uuid).first()
                        if gesture:
                            gesture.name = name
                            gesture.description = description
                            gesture.save(update_fields=["name", "description", "updated_at"])
                            res_status = "SUCCESS"
                            res_uuid = str(gesture.uuid)
                        else:
                            # Check if gesture name exists with another UUID -> Deterministic Alias
                            existing = Gesture.objects.filter(user=user, name__iexact=name).first()
                            if existing:
                                gesture = existing
                                res_status = "ALIASED"
                                res_uuid = str(gesture.uuid)
                            else:
                                gesture = Gesture.objects.create(
                                    user=user,
                                    uuid=entity_uuid,
                                    name=name,
                                    description=description,
                                )
                                res_status = "SUCCESS"
                                res_uuid = str(gesture.uuid)

                        # Outbox event
                        OutboxMessage.objects.create(
                            user=user,
                            event_type="gesture.upserted",
                            payload={"uuid": str(gesture.uuid), "name": gesture.name},
                            dedup_key=hashlib.sha256(f"gesture.upserted:{gesture.uuid}:{batch_id}:{mut_id}".encode("utf-8")).hexdigest(),
                            status="PENDING",
                        )
                        results.append({"mutation_id": mut_id, "status": res_status, "entity_uuid": res_uuid})

                    elif op == "DELETE":
                        if Gesture.objects.filter(uuid=entity_uuid).exclude(user=user).exists():
                            raise ValidationError(f"Mutation {mut_id}: Cannot delete gesture belonging to another user.")
                        gesture = Gesture.objects.filter(user=user, uuid=entity_uuid).first()
                        if gesture:
                            gesture.delete()
                            OutboxMessage.objects.create(
                                user=user,
                                event_type="gesture.deleted",
                                payload={"uuid": str(entity_uuid)},
                                dedup_key=hashlib.sha256(f"gesture.deleted:{entity_uuid}:{batch_id}:{mut_id}".encode("utf-8")).hexdigest(),
                                status="PENDING",
                            )
                        results.append({"mutation_id": mut_id, "status": "SUCCESS", "entity_uuid": str(entity_uuid)})

                # -------------------------------------------------------------
                # 4. USER SETTINGS MUTATIONS (Optimistic Version/Timestamp)
                # -------------------------------------------------------------
                elif entity_type == "user_settings":
                    if op == "UPSERT":
                        settings_obj, created = UserSettings.objects.get_or_create(
                            user=user,
                            defaults={"updated_at": now},
                        )
                        expected_version = data.get("version")
                        if (
                            not created
                            and expected_version is not None
                            and int(expected_version) < settings_obj.version
                        ):
                            results.append(
                                {
                                    "mutation_id": mut_id,
                                    "status": "CONFLICT",
                                    "entity_uuid": str(settings_obj.uuid),
                                    "server_version": settings_obj.version,
                                }
                            )
                            continue

                        if isinstance(data.get("recognition_settings"), dict):
                            settings_obj.recognition_settings = {
                                **settings_obj.recognition_settings,
                                **data["recognition_settings"],
                            }
                        if isinstance(data.get("preferences"), dict):
                            settings_obj.preferences = {
                                **settings_obj.preferences,
                                **data["preferences"],
                            }
                        if isinstance(data.get("theme"), str) and data["theme"].strip():
                            settings_obj.theme = data["theme"].strip()[:32]
                        settings_obj.version += 1
                        settings_obj.updated_at = now
                        settings_obj.save(
                            update_fields=[
                                "recognition_settings",
                                "preferences",
                                "theme",
                                "version",
                                "updated_at",
                            ]
                        )
                        results.append(
                            {
                                "mutation_id": mut_id,
                                "status": "SUCCESS",
                                "entity_uuid": str(settings_obj.uuid),
                                "version": settings_obj.version,
                            }
                        )

                # -------------------------------------------------------------
                # 5. ACTIVITY EVENT MUTATIONS (Idempotent Append by UUID)
                # -------------------------------------------------------------
                elif entity_type == "activity_event":
                    if op == "UPSERT":
                        if ActivityEvent.objects.filter(uuid=entity_uuid).exclude(user=user).exists():
                            raise ValidationError(
                                f"Mutation {mut_id}: Activity UUID {entity_uuid} belongs to another user."
                            )
                        occurred_at = now
                        if data.get("occurred_at"):
                            try:
                                occurred_at = cls._parse_iso_datetime(data["occurred_at"])
                            except Exception:
                                occurred_at = now
                        ActivityEvent.objects.get_or_create(
                            user=user,
                            uuid=entity_uuid,
                            defaults={
                                "device": device,
                                "activity_type": str(data.get("activity_type") or "desktop_event")[:64],
                                "title": str(data.get("title") or "")[:255],
                                "detail": str(data.get("detail") or ""),
                                "metadata": data.get("metadata") if isinstance(data.get("metadata"), dict) else {},
                                "occurred_at": occurred_at,
                            },
                        )
                        results.append(
                            {
                                "mutation_id": mut_id,
                                "status": "SUCCESS",
                                "entity_uuid": str(entity_uuid),
                            }
                        )

                # -------------------------------------------------------------
                # 2. GESTURE SAMPLE MUTATIONS (Append-Only)
                # -------------------------------------------------------------
                elif entity_type == "gesture_sample":
                    if op == "UPSERT":
                        gesture_uuid = data.get("gesture_uuid")
                        landmarks_json = data.get("landmarks_json")
                        coordinate_space = data.get("coordinate_space", "normalized_unit")
                        capture_width = data.get("capture_width")
                        capture_height = data.get("capture_height")
                        if not gesture_uuid:
                            raise ValidationError(f"Mutation {mut_id}: gesture_uuid is required.")

                        gesture = Gesture.objects.filter(user=user, uuid=gesture_uuid).first()
                        if not gesture:
                            raise ValidationError(f"Mutation {mut_id}: Target gesture {gesture_uuid} not found or deleted.")

                        try:
                            landmarks_json, coordinate_space, cap_w, cap_h = validate_sample_coordinates(
                                landmarks_json,
                                coordinate_space=coordinate_space,
                                capture_width=capture_width,
                                capture_height=capture_height,
                            )
                        except drf_serializers.ValidationError as exc:
                            raise ValidationError(f"Mutation {mut_id}: Invalid sample coordinates: {exc.detail}")

                        # Explicit ownership check and cross-user collision prevention
                        existing_sample = GestureSample.objects.filter(uuid=entity_uuid).first()
                        if existing_sample:
                            if existing_sample.user_id != user.id:
                                raise ValidationError(f"Mutation {mut_id}: Sample UUID {entity_uuid} belongs to another user.")
                            sample = existing_sample
                            created = False
                        else:
                            sample = GestureSample.objects.create(
                                uuid=entity_uuid,
                                gesture=gesture,
                                user=user,
                                landmarks_json=landmarks_json,
                                coordinate_space=coordinate_space,
                                capture_width=cap_w,
                                capture_height=cap_h,
                                image_path=str(data.get("image_path", "")),
                            )
                            created = True

                        if created:
                            OutboxMessage.objects.create(
                                user=user,
                                event_type="sample.created",
                                payload={"uuid": str(sample.uuid), "gesture_uuid": str(gesture.uuid)},
                                dedup_key=hashlib.sha256(f"sample.created:{sample.uuid}:{batch_id}:{mut_id}".encode("utf-8")).hexdigest(),
                                status="PENDING",
                            )

                        results.append({"mutation_id": mut_id, "status": "SUCCESS", "entity_uuid": str(sample.uuid)})

                    elif op == "DELETE":
                        if GestureSample.objects.filter(uuid=entity_uuid).exclude(user=user).exists():
                            raise ValidationError(f"Mutation {mut_id}: Cannot delete sample belonging to another user.")
                        sample = GestureSample.objects.filter(user=user, uuid=entity_uuid).first()
                        if sample:
                            sample.delete()
                            OutboxMessage.objects.create(
                                user=user,
                                event_type="sample.deleted",
                                payload={"uuid": str(entity_uuid)},
                                dedup_key=hashlib.sha256(f"sample.deleted:{entity_uuid}:{batch_id}:{mut_id}".encode("utf-8")).hexdigest(),
                                status="PENDING",
                            )
                        results.append({"mutation_id": mut_id, "status": "SUCCESS", "entity_uuid": str(entity_uuid)})

                # -------------------------------------------------------------
                # 4. USER SETTINGS MUTATIONS (Optimistic Version/Timestamp)
                # -------------------------------------------------------------
                elif entity_type == "user_settings":
                    if op == "UPSERT":
                        settings_obj, created = UserSettings.objects.get_or_create(
                            user=user,
                            defaults={"updated_at": now},
                        )
                        expected_version = data.get("version")
                        if (
                            not created
                            and expected_version is not None
                            and int(expected_version) < settings_obj.version
                        ):
                            results.append(
                                {
                                    "mutation_id": mut_id,
                                    "status": "CONFLICT",
                                    "entity_uuid": str(settings_obj.uuid),
                                    "server_version": settings_obj.version,
                                }
                            )
                            continue

                        if isinstance(data.get("recognition_settings"), dict):
                            settings_obj.recognition_settings = {
                                **settings_obj.recognition_settings,
                                **data["recognition_settings"],
                            }
                        if isinstance(data.get("preferences"), dict):
                            settings_obj.preferences = {
                                **settings_obj.preferences,
                                **data["preferences"],
                            }
                        if isinstance(data.get("theme"), str) and data["theme"].strip():
                            settings_obj.theme = data["theme"].strip()[:32]
                        settings_obj.version += 1
                        settings_obj.updated_at = now
                        settings_obj.save(
                            update_fields=[
                                "recognition_settings",
                                "preferences",
                                "theme",
                                "version",
                                "updated_at",
                            ]
                        )
                        results.append(
                            {
                                "mutation_id": mut_id,
                                "status": "SUCCESS",
                                "entity_uuid": str(settings_obj.uuid),
                                "version": settings_obj.version,
                            }
                        )

                # -------------------------------------------------------------
                # 5. ACTIVITY EVENT MUTATIONS (Idempotent Append by UUID)
                # -------------------------------------------------------------
                elif entity_type == "activity_event":
                    if op == "UPSERT":
                        if ActivityEvent.objects.filter(uuid=entity_uuid).exclude(user=user).exists():
                            raise ValidationError(
                                f"Mutation {mut_id}: Activity UUID {entity_uuid} belongs to another user."
                            )
                        occurred_at = now
                        if data.get("occurred_at"):
                            try:
                                occurred_at = cls._parse_iso_datetime(data["occurred_at"])
                            except Exception:
                                occurred_at = now
                        ActivityEvent.objects.get_or_create(
                            user=user,
                            uuid=entity_uuid,
                            defaults={
                                "device": device,
                                "activity_type": str(data.get("activity_type") or "desktop_event")[:64],
                                "title": str(data.get("title") or "")[:255],
                                "detail": str(data.get("detail") or ""),
                                "metadata": data.get("metadata") if isinstance(data.get("metadata"), dict) else {},
                                "occurred_at": occurred_at,
                            },
                        )
                        results.append(
                            {
                                "mutation_id": mut_id,
                                "status": "SUCCESS",
                                "entity_uuid": str(entity_uuid),
                            }
                        )

                # -------------------------------------------------------------
                # 3. GESTURE MAPPING MUTATIONS (Single-Active Invariant)
                # -------------------------------------------------------------
                elif entity_type == "gesture_mapping":
                    if op == "UPSERT":
                        gesture_uuid = data.get("gesture_uuid")
                        action_type = data.get("action_type")
                        action_param = str(data.get("action_param", ""))
                        is_active = bool(data.get("is_active", True))

                        if not gesture_uuid or not action_type:
                            raise ValidationError(f"Mutation {mut_id}: gesture_uuid and action_type are required.")

                        gesture = Gesture.objects.filter(user=user, uuid=gesture_uuid).first()
                        if not gesture:
                            raise ValidationError(f"Mutation {mut_id}: Target gesture {gesture_uuid} not found.")

                        # Cross-user collision check
                        if GestureMapping.objects.filter(uuid=entity_uuid).exclude(user=user).exists():
                            raise ValidationError(f"Mutation {mut_id}: Mapping UUID {entity_uuid} belongs to another user.")

                        # If activating this mapping, atomically deactivate existing active mapping for gesture
                        if is_active:
                            GestureMapping.objects.filter(gesture=gesture, is_active=True).exclude(uuid=entity_uuid).update(is_active=False)

                        mapping = GestureMapping.objects.filter(user=user, uuid=entity_uuid).first()
                        if mapping:
                            mapping.gesture = gesture
                            mapping.action_type = action_type
                            mapping.action_param = action_param
                            mapping.is_active = is_active
                            mapping.save(update_fields=["gesture", "action_type", "action_param", "is_active", "updated_at"])
                        else:
                            mapping = GestureMapping.objects.create(
                                user=user,
                                uuid=entity_uuid,
                                gesture=gesture,
                                action_type=action_type,
                                action_param=action_param,
                                is_active=is_active,
                            )

                        OutboxMessage.objects.create(
                            user=user,
                            event_type="mapping.upserted",
                            payload={"uuid": str(mapping.uuid), "action_type": mapping.action_type, "is_active": mapping.is_active},
                            dedup_key=hashlib.sha256(f"mapping.upserted:{mapping.uuid}:{batch_id}:{mut_id}".encode("utf-8")).hexdigest(),
                            status="PENDING",
                        )
                        results.append({"mutation_id": mut_id, "status": "SUCCESS", "entity_uuid": str(mapping.uuid)})

                    elif op == "DELETE":
                        if GestureMapping.objects.filter(uuid=entity_uuid).exclude(user=user).exists():
                            raise ValidationError(f"Mutation {mut_id}: Cannot delete mapping belonging to another user.")
                        mapping = GestureMapping.objects.filter(user=user, uuid=entity_uuid).first()
                        if mapping:
                            mapping.delete()
                            OutboxMessage.objects.create(
                                user=user,
                                event_type="mapping.deleted",
                                payload={"uuid": str(entity_uuid)},
                                dedup_key=hashlib.sha256(f"mapping.deleted:{entity_uuid}:{batch_id}:{mut_id}".encode("utf-8")).hexdigest(),
                                status="PENDING",
                            )
                        results.append({"mutation_id": mut_id, "status": "SUCCESS", "entity_uuid": str(entity_uuid)})

                # -------------------------------------------------------------
                # 4. USER SETTINGS MUTATIONS (Optimistic Version/Timestamp)
                # -------------------------------------------------------------
                elif entity_type == "user_settings":
                    if op == "UPSERT":
                        settings_obj, created = UserSettings.objects.get_or_create(
                            user=user,
                            defaults={"updated_at": now},
                        )
                        expected_version = data.get("version")
                        if (
                            not created
                            and expected_version is not None
                            and int(expected_version) < settings_obj.version
                        ):
                            results.append(
                                {
                                    "mutation_id": mut_id,
                                    "status": "CONFLICT",
                                    "entity_uuid": str(settings_obj.uuid),
                                    "server_version": settings_obj.version,
                                }
                            )
                            continue

                        if isinstance(data.get("recognition_settings"), dict):
                            settings_obj.recognition_settings = {
                                **settings_obj.recognition_settings,
                                **data["recognition_settings"],
                            }
                        if isinstance(data.get("preferences"), dict):
                            settings_obj.preferences = {
                                **settings_obj.preferences,
                                **data["preferences"],
                            }
                        if isinstance(data.get("theme"), str) and data["theme"].strip():
                            settings_obj.theme = data["theme"].strip()[:32]
                        settings_obj.version += 1
                        settings_obj.updated_at = now
                        settings_obj.save(
                            update_fields=[
                                "recognition_settings",
                                "preferences",
                                "theme",
                                "version",
                                "updated_at",
                            ]
                        )
                        results.append(
                            {
                                "mutation_id": mut_id,
                                "status": "SUCCESS",
                                "entity_uuid": str(settings_obj.uuid),
                                "version": settings_obj.version,
                            }
                        )

                # -------------------------------------------------------------
                # 5. ACTIVITY EVENT MUTATIONS (Idempotent Append by UUID)
                # -------------------------------------------------------------
                elif entity_type == "activity_event":
                    if op == "UPSERT":
                        if ActivityEvent.objects.filter(uuid=entity_uuid).exclude(user=user).exists():
                            raise ValidationError(
                                f"Mutation {mut_id}: Activity UUID {entity_uuid} belongs to another user."
                            )
                        occurred_at = now
                        if data.get("occurred_at"):
                            try:
                                occurred_at = cls._parse_iso_datetime(data["occurred_at"])
                            except Exception:
                                occurred_at = now
                        ActivityEvent.objects.get_or_create(
                            user=user,
                            uuid=entity_uuid,
                            defaults={
                                "device": device,
                                "activity_type": str(data.get("activity_type") or "desktop_event")[:64],
                                "title": str(data.get("title") or "")[:255],
                                "detail": str(data.get("detail") or ""),
                                "metadata": data.get("metadata") if isinstance(data.get("metadata"), dict) else {},
                                "occurred_at": occurred_at,
                            },
                        )
                        results.append(
                            {
                                "mutation_id": mut_id,
                                "status": "SUCCESS",
                                "entity_uuid": str(entity_uuid),
                            }
                        )

        return {
            "batch_id": str(batch_id),
            "status": "APPLIED",
            "server_timestamp": now.isoformat(),
            "results": results,
        }

    @staticmethod
    def _parse_iso_datetime(ts_str: str) -> datetime:
        dt = datetime.fromisoformat(str(ts_str).strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=dt_timezone.utc)
        return dt

    @classmethod
    def _parse_cursor(cls, cursor_str: str) -> dict:
        default_cursor = {
            "g_t": None, "g_id": 0,
            "m_t": None, "m_id": 0,
            "d_t": None, "d_id": 0,
        }
        if not cursor_str or not str(cursor_str).strip():
            return default_cursor

        cursor_str = str(cursor_str).strip()
        # Case 1: Base64-encoded JSON or direct JSON dictionary
        try:
            raw_json = None
            if cursor_str.startswith("{"):
                raw_json = cursor_str
            else:
                decoded_bytes = base64.urlsafe_b64decode(cursor_str.encode("utf-8"))
                raw_json = decoded_bytes.decode("utf-8")
            parsed = json.loads(raw_json)
            if isinstance(parsed, dict) and any(k in parsed for k in ("g_t", "m_t", "d_t", "g_id", "m_id", "d_id")):
                for k in ("g_t", "m_t", "d_t"):
                    if parsed.get(k) is not None:
                        cls._parse_iso_datetime(parsed[k])
                return {
                    "g_t": parsed.get("g_t"), "g_id": int(parsed.get("g_id", 0)),
                    "m_t": parsed.get("m_t"), "m_id": int(parsed.get("m_id", 0)),
                    "d_t": parsed.get("d_t"), "d_id": int(parsed.get("d_id", 0)),
                }
        except Exception:
            pass

        # Case 2: Legacy / plain ISO datetime string (e.g. "2026-11-18T00:00:00Z")
        try:
            cls._parse_iso_datetime(cursor_str)
            return {
                "g_t": cursor_str, "g_id": 0,
                "m_t": cursor_str, "m_id": 0,
                "d_t": cursor_str, "d_id": 0,
            }
        except Exception as exc:
            raise StaleCursorError(
                "Malformed or unrecognized sync cursor; full resync required."
            ) from exc

    @classmethod
    def _validate_cursor_freshness(cls, device: Device, raw_cursor: str, cursor_data: dict, now: datetime):
        if not raw_cursor:
            return
        if device.requires_full_resync:
            raise StaleCursorError(
                "Device cursor has been invalidated; full resync is required."
            )

        timestamps = []
        for k in ("g_t", "m_t", "d_t"):
            if cursor_data.get(k):
                timestamps.append(cls._parse_iso_datetime(cursor_data[k]))
        if not timestamps:
            return

        oldest_dt = min(timestamps)
        checkpoint = TombstoneCompactionCheckpoint.objects.filter(key="global").first()
        if checkpoint and checkpoint.compacted_before and oldest_dt <= checkpoint.compacted_before:
            Device.objects.filter(id=device.id).update(requires_full_resync=True)
            raise StaleCursorError(
                "Sync cursor predates compacted tombstone retention boundary; full resync required."
            )

        max_age_days = getattr(settings, "SYNC_CURSOR_MAX_AGE_DAYS", 30)
        max_age_cutoff = now - timedelta(days=max_age_days)
        if oldest_dt < max_age_cutoff:
            Device.objects.filter(id=device.id).update(requires_full_resync=True)
            raise StaleCursorError(
                "Sync cursor exceeded maximum retention age; full resync required."
            )

    @classmethod
    def get_pull_changes(cls, user, device_id, cursor=None, since=None, limit: int = 100) -> dict:
        device = cls.validate_active_device(user, device_id)
        now = timezone.now()
        raw_cursor = (cursor or since or "").strip()
        cursor_data = cls._parse_cursor(raw_cursor)
        cls._validate_cursor_freshness(device, raw_cursor, cursor_data, now)

        # 1. Query Gestures with composite tiebreaker (updated_at, id)
        gestures_qs = Gesture.objects.filter(user=user)
        if cursor_data["g_t"]:
            try:
                g_dt = datetime.fromisoformat(cursor_data["g_t"].replace("Z", "+00:00"))
                gestures_qs = gestures_qs.filter(
                    Q(updated_at__gt=g_dt) | Q(updated_at=g_dt, id__gt=cursor_data["g_id"])
                )
            except Exception:
                gestures_qs = gestures_qs.filter(updated_at__gt=cursor_data["g_t"])

        gestures_list = list(gestures_qs.order_by("updated_at", "id")[:limit])

        # 2. Query Mappings with composite tiebreaker (updated_at, id)
        mappings_qs = GestureMapping.objects.filter(user=user)
        if cursor_data["m_t"]:
            try:
                m_dt = datetime.fromisoformat(cursor_data["m_t"].replace("Z", "+00:00"))
                mappings_qs = mappings_qs.filter(
                    Q(updated_at__gt=m_dt) | Q(updated_at=m_dt, id__gt=cursor_data["m_id"])
                )
            except Exception:
                mappings_qs = mappings_qs.filter(updated_at__gt=cursor_data["m_t"])

        mappings_list = list(mappings_qs.order_by("updated_at", "id")[:limit])

        # 3. Active model info
        active_artifact = ModelArtifact.objects.filter(user=user, is_active=True).first()
        active_model_data = None
        if active_artifact:
            active_model_data = {
                "id": str(active_artifact.id),
                "pipeline_version": active_artifact.pipeline_version,
                "n_samples": active_artifact.n_samples,
                "n_classes": active_artifact.n_classes,
                "weights_checksum": active_artifact.weights_checksum,
                "activated_at": active_artifact.activated_at.isoformat() if active_artifact.activated_at else None,
            }

        # 3b. User settings snapshot
        settings_obj = UserSettings.objects.filter(user=user).first()
        user_settings_data = (
            {
                "uuid": str(settings_obj.uuid),
                "recognition_settings": settings_obj.recognition_settings,
                "preferences": settings_obj.preferences,
                "theme": settings_obj.theme,
                "version": settings_obj.version,
                "updated_at": settings_obj.updated_at.isoformat(),
            }
            if settings_obj
            else None
        )

        # 4. Query deleted entity tombstones from outbox
        deleted_gestures = []
        deleted_mappings = []
        deleted_samples = []

        tombstones_qs = OutboxMessage.objects.filter(
            user=user,
            event_type__in=["gesture.deleted", "mapping.deleted", "sample.deleted"],
        )
        if cursor_data["d_t"]:
            try:
                d_dt = datetime.fromisoformat(cursor_data["d_t"].replace("Z", "+00:00"))
                tombstones_qs = tombstones_qs.filter(
                    Q(created_at__gt=d_dt) | Q(created_at=d_dt, id__gt=cursor_data["d_id"])
                )
            except Exception:
                tombstones_qs = tombstones_qs.filter(created_at__gt=cursor_data["d_t"])

        tombstones = list(tombstones_qs.order_by("created_at", "id")[:limit])
        for t in tombstones:
            if t.event_type == "gesture.deleted":
                deleted_gestures.append(t.payload.get("uuid"))
            elif t.event_type == "mapping.deleted":
                deleted_mappings.append(t.payload.get("uuid"))
            elif t.event_type == "sample.deleted":
                deleted_samples.append(t.payload.get("uuid"))

        # Determine if any collection has more records
        has_more = (
            len(gestures_list) == limit
            or len(mappings_list) == limit
            or len(tombstones) == limit
        )

        # Derive next cursor strictly from the last returned records
        next_g_t = gestures_list[-1].updated_at.isoformat() if gestures_list else (cursor_data["g_t"] or now.isoformat())
        next_g_id = gestures_list[-1].id if gestures_list else cursor_data["g_id"]

        next_m_t = mappings_list[-1].updated_at.isoformat() if mappings_list else (cursor_data["m_t"] or now.isoformat())
        next_m_id = mappings_list[-1].id if mappings_list else cursor_data["m_id"]

        next_d_t = tombstones[-1].created_at.isoformat() if tombstones else (cursor_data["d_t"] or now.isoformat())
        next_d_id = tombstones[-1].id if tombstones else cursor_data["d_id"]

        next_cursor_dict = {
            "g_t": next_g_t, "g_id": next_g_id,
            "m_t": next_m_t, "m_id": next_m_id,
            "d_t": next_d_t, "d_id": next_d_id,
        }
        next_cursor = base64.urlsafe_b64encode(
            json.dumps(next_cursor_dict, separators=(",", ":")).encode("utf-8")
        ).decode("utf-8")

        min_cursor_ts = min(
            cls._parse_iso_datetime(ts)
            for ts in (next_g_t, next_m_t, next_d_t)
            if ts
        )
        Device.objects.filter(id=device.id).update(
            last_sync_pull_at=now,
            last_cursor_timestamp=min_cursor_ts,
            requires_full_resync=False if not raw_cursor else device.requires_full_resync,
        )

        return {
            "server_timestamp": now.isoformat(),
            "next_cursor": next_cursor,
            "has_more": has_more,
            "full_snapshot": not bool(raw_cursor),
            "gestures": [
                {
                    "uuid": str(g.uuid),
                    "name": g.name,
                    "description": g.description,
                    "updated_at": g.updated_at.isoformat(),
                }
                for g in gestures_list
            ],
            "mappings": [
                {
                    "uuid": str(m.uuid),
                    "gesture_uuid": str(m.gesture.uuid),
                    "action_type": m.action_type,
                    "action_param": m.action_param,
                    "is_active": m.is_active,
                    "updated_at": m.updated_at.isoformat(),
                }
                for m in mappings_list
            ],
            "deleted_gestures": deleted_gestures,
            "deleted_mappings": deleted_mappings,
            "deleted_samples": deleted_samples,
            "active_model": active_model_data,
            "user_settings": user_settings_data,
            "activity_events": [
                {
                    "uuid": str(ev.uuid),
                    "activity_type": ev.activity_type,
                    "title": ev.title,
                    "detail": ev.detail,
                    "metadata": ev.metadata,
                    "device_id": str(ev.device_id) if ev.device_id else None,
                    "occurred_at": ev.occurred_at.isoformat(),
                }
                for ev in ActivityEvent.objects.filter(user=user).order_by("-occurred_at", "-id")[:limit]
            ],
        }
