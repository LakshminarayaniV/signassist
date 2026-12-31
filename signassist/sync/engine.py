import json
from datetime import datetime, timezone

from .api_client import (
    AuthenticationError,
    CloudAPIError,
    DeviceRevokedError,
    IdempotencyConflictError,
    NetworkUnavailableError,
    StaleCursorError,
    TransientServerError,
    ValidationFailedError,
    redact_sensitive_text,
)
from .mapping_codec import UnsupportedMappingError, to_desktop
from .outbox import OutboxRepository
from .sample_sync import SampleSyncService


class SyncEngine:
    """
    Executes push-before-pull offline-first synchronization against the Stage 2 API.
    Runs strictly off the Tkinter UI/camera thread and commits pulled entities
    and cursor updates atomically per page.
    """

    def __init__(
        self,
        db_manager,
        auth_manager,
        model_sync_service=None,
        enable_sample_sync: bool = True,
    ):
        self.db_manager = db_manager
        self.auth_manager = auth_manager
        self.outbox = OutboxRepository(db_manager)
        self.model_sync_service = model_sync_service
        self.sample_sync = SampleSyncService(db_manager)
        self._sample_sync_requested = bool(enable_sample_sync)

    @property
    def sample_sync_enabled(self) -> bool:
        return bool(self._sample_sync_requested and self.sample_sync.is_parity_verified())

    def sync_once(self, local_user_id: int) -> dict:
        account = self.auth_manager.get_linked_account(local_user_id)
        dev = self.auth_manager.get_device_credentials(local_user_id)
        if not account or not account.get("is_cloud_enabled") or not dev:
            return {"status": "UNLINKED", "pushed": 0, "pulled_gestures": 0, "pulled_mappings": 0}
        if dev.get("is_revoked"):
            return {"status": "DEVICE_REVOKED", "pushed": 0, "pulled_gestures": 0, "pulled_mappings": 0}

        device_uuid = dev["device_uuid"]
        client = self.auth_manager.get_client(local_user_id)

        self._set_sync_status(local_user_id, "SYNCING", "")

        try:
            # 1. Recover interrupted IN_FLIGHT items + enqueue un-queued local entities
            sample_sync_active = self.sample_sync_enabled
            self.outbox.recover_stale_in_flight(local_user_id)
            self.outbox.backfill_pending_entities(
                local_user_id, include_samples=sample_sync_active
            )

            # 2. Push phase MUST precede Pull phase
            pushed_count = self._push_outbox(
                local_user_id, device_uuid, client, allow_samples=sample_sync_active
            )

            # 3. Pull phase (paginated atomic page + cursor commits)
            pull_summary = self._pull_all_pages(local_user_id, device_uuid, client)

            # 4. Milestone 5: Synchronize active/local NPZ model if attached
            model_summary = {"action": "none"}
            if self.model_sync_service is not None:
                model_summary = self.model_sync_service.sync_models_for_user(
                    local_user_id=local_user_id,
                    device_uuid=device_uuid,
                    client=client,
                    remote_active_model=pull_summary.get("active_model"),
                )

            self._set_sync_status(local_user_id, "SYNCED", "")
            return {
                "status": "SYNCED",
                "pushed": pushed_count,
                "pulled_gestures": pull_summary["pulled_gestures"],
                "pulled_mappings": pull_summary["pulled_mappings"],
                "tombstones_applied": pull_summary["tombstones_applied"],
                "skipped_remote_mappings": pull_summary["skipped_remote_mappings"],
                "active_model": pull_summary.get("active_model"),
                "model_sync": model_summary,
                "sample_sync_enabled": sample_sync_active,
                "full_resync": bool(pull_summary.get("full_resync")),
            }

        except DeviceRevokedError as exc:
            self.auth_manager.mark_device_revoked(local_user_id, str(exc))
            raise
        except AuthenticationError as exc:
            self._set_sync_status(local_user_id, "REAUTH_REQUIRED", str(exc))
            raise
        except (NetworkUnavailableError, TransientServerError) as exc:
            self._set_sync_status(local_user_id, "OFFLINE", str(exc))
            raise
        except CloudAPIError as exc:
            self._set_sync_status(local_user_id, "ERROR", str(exc))
            raise

    def _set_sync_status(self, local_user_id: int, status_val: str, error_msg: str):
        safe_msg = redact_sensitive_text(error_msg, max_len=300)
        with self.db_manager.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO sync_state (local_user_id, sync_status, last_error)
                VALUES (?, ?, ?)
                ON CONFLICT(local_user_id) DO UPDATE SET
                    sync_status = excluded.sync_status,
                    last_error = excluded.last_error
                """,
                (local_user_id, status_val, safe_msg),
            )
            conn.commit()

    def pull_gesture_samples(self, local_user_id: int, gesture_uuid: str) -> dict:
        if not self.sample_sync_enabled:
            raise RuntimeError(
                "Sample Sync v2 is disabled because mathematical/feature/KNN parity is not verified."
            )
        account = self.auth_manager.get_linked_account(local_user_id)
        dev = self.auth_manager.get_device_credentials(local_user_id)
        if not account or not account.get("is_cloud_enabled") or not dev:
            raise RuntimeError("Cloud account and device credentials are required to pull samples.")
        if dev.get("is_revoked"):
            raise DeviceRevokedError("Registered device has been revoked.")
        client = self.auth_manager.get_client(local_user_id)
        return self.sample_sync.pull_samples_for_gesture(
            local_user_id=local_user_id,
            client=client,
            gesture_uuid=gesture_uuid,
        )

    def _push_outbox(
        self, local_user_id: int, device_uuid: str, client, allow_samples: bool = False
    ) -> int:
        total_pushed = 0
        while True:
            batch_id, rows = self.outbox.claim_pending_batch(
                local_user_id, limit=100, allow_samples=allow_samples
            )
            if not rows:
                break

            mutations = []
            for row in rows:
                stable_ts = row["created_at"]
                if not stable_ts:
                    stable_ts = "1970-01-01T00:00:00+00:00"
                elif "T" not in str(stable_ts):
                    # Convert SQLite CURRENT_TIMESTAMP ('YYYY-MM-DD HH:MM:SS') to ISO-8601 UTC
                    stable_ts = str(stable_ts).replace(" ", "T") + "+00:00"
                mutations.append(
                    {
                        "mutation_id": str(row["id"]),
                        "entity_type": row["entity_type"],
                        "operation": row["operation"],
                        "entity_uuid": row["entity_uuid"],
                        "client_timestamp": str(stable_ts),
                        "data": json.loads(row["payload_json"]),
                    }
                )

            try:
                resp = client.push_sync(device_uuid, batch_id, mutations)
            except (ValidationFailedError, IdempotencyConflictError) as exc:
                self.outbox.mark_failed(
                    local_user_id, [r["id"] for r in rows], str(exc), terminal=True
                )
                raise
            except (NetworkUnavailableError, TransientServerError) as exc:
                # Preserve batch_id and return to PENDING for idempotent retry
                self.outbox.mark_failed(
                    local_user_id, [r["id"] for r in rows], str(exc), terminal=False
                )
                raise

            # Handle deterministic server ALIASING before marking SENT
            results_by_mut = {
                str(r.get("mutation_id")): r for r in resp.get("results", [])
            }
            self._apply_push_aliases(local_user_id, rows, results_by_mut)

            self.outbox.mark_sent(local_user_id, batch_id, rows)
            total_pushed += len(rows)
            with self.db_manager.get_connection() as conn:
                conn.execute(
                    "UPDATE sync_state SET last_push_at = CURRENT_TIMESTAMP WHERE local_user_id = ?",
                    (local_user_id,),
                )
                conn.commit()

        return total_pushed

    def _apply_push_aliases(self, local_user_id: int, rows: list, results_by_mut: dict):
        aliases = []
        for row in rows:
            res = results_by_mut.get(str(row["id"]))
            if not res:
                continue
            if row["entity_type"] == "gesture" and res.get("status") == "ALIASED":
                resolved_uuid = res.get("entity_uuid")
                if resolved_uuid and resolved_uuid != row["entity_uuid"]:
                    aliases.append((row["entity_uuid"], resolved_uuid))
        if not aliases:
            return

        with self.db_manager.get_connection() as conn:
            for old_uuid, resolved_uuid in aliases:
                conn.execute(
                    "UPDATE gestures SET uuid = ?, sync_status = 'CLEAN' WHERE uuid = ? AND user_id = ?",
                    (resolved_uuid, old_uuid, local_user_id),
                )
                # Rewrite queued mapping and v2 sample payloads pointing at old gesture UUID
                queued = conn.execute(
                    """
                    SELECT id, payload_json FROM sync_outbox
                    WHERE local_user_id = ?
                      AND entity_type IN ('gesture_mapping', 'gesture_sample')
                      AND status IN ('PENDING', 'IN_FLIGHT')
                    """,
                    (local_user_id,),
                ).fetchall()
                for q in queued:
                    p = json.loads(q["payload_json"])
                    if p.get("gesture_uuid") == old_uuid:
                        p["gesture_uuid"] = resolved_uuid
                        conn.execute(
                            "UPDATE sync_outbox SET payload_json = ? WHERE id = ?",
                            (json.dumps(p, sort_keys=True, separators=(",", ":")), q["id"]),
                        )
            conn.commit()

    def _pull_all_pages(self, local_user_id: int, device_uuid: str, client) -> dict:
        with self.db_manager.get_connection() as conn:
            state_row = conn.execute(
                "SELECT pull_cursor FROM sync_state WHERE local_user_id = ?",
                (local_user_id,),
            ).fetchone()
            cursor = state_row["pull_cursor"] if state_row else ""

        try:
            return self._fetch_and_apply_pages(
                local_user_id, device_uuid, client, initial_cursor=cursor, reconcile_missing=False
            )
        except StaleCursorError:
            with self.db_manager.get_connection() as conn:
                conn.execute(
                    "UPDATE sync_state SET pull_cursor = '' WHERE local_user_id = ?",
                    (local_user_id,),
                )
                conn.commit()
            res = self._fetch_and_apply_pages(
                local_user_id, device_uuid, client, initial_cursor="", reconcile_missing=True
            )
            res["full_resync"] = True
            return res

    def _fetch_and_apply_pages(
        self,
        local_user_id: int,
        device_uuid: str,
        client,
        initial_cursor: str = "",
        reconcile_missing: bool = False,
    ) -> dict:
        cursor = initial_cursor or ""
        pulled_gestures = 0
        pulled_mappings = 0
        tombstones_applied = 0
        skipped_remote_mappings = 0
        latest_active_model = None
        seen_gesture_uuids = set()
        seen_mapping_uuids = set()
        completed_full_snapshot = False
        max_pages = 50

        for _ in range(max_pages):
            page = client.pull_sync(device_uuid, cursor=cursor, limit=100)
            for g in page.get("gestures") or []:
                if g.get("uuid"):
                    seen_gesture_uuids.add(str(g["uuid"]))
            for m in page.get("mappings") or []:
                if m.get("uuid"):
                    seen_mapping_uuids.add(str(m["uuid"]))

            stats = self._apply_pull_page_atomically(local_user_id, page)
            pulled_gestures += stats["gestures"]
            pulled_mappings += stats["mappings"]
            tombstones_applied += stats["tombstones"]
            skipped_remote_mappings += stats["skipped_mappings"]
            latest_active_model = page.get("active_model")
            cursor = page.get("next_cursor") or cursor
            if not page.get("has_more"):
                completed_full_snapshot = True
                break

        if reconcile_missing and completed_full_snapshot:
            tombstones_applied += self._reconcile_deleted_entities_after_full_resync(
                local_user_id=local_user_id,
                client=client,
                authoritative_gesture_uuids=seen_gesture_uuids,
                authoritative_mapping_uuids=seen_mapping_uuids,
            )

        return {
            "pulled_gestures": pulled_gestures,
            "pulled_mappings": pulled_mappings,
            "tombstones_applied": tombstones_applied,
            "skipped_remote_mappings": skipped_remote_mappings,
            "active_model": latest_active_model,
            "full_resync": False,
        }

    def _reconcile_deleted_entities_after_full_resync(
        self,
        local_user_id: int,
        client,
        authoritative_gesture_uuids: set,
        authoritative_mapping_uuids: set,
    ) -> int:
        """
        After a full authoritative pull completes cleanly (`has_more=False`), removes
        previously-synced (`sync_status = 'CLEAN'`) local gestures, mappings, and v2 samples
        that no longer exist on the server. Never removes unsent local items, historical
        samples (`capture_width IS NULL`), or orphan records.
        """
        reconciled = 0
        with self.db_manager.get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.cursor()

            local_mappings = cur.execute(
                """
                SELECT id, uuid FROM gesture_mappings
                WHERE user_id = ? AND sync_status = 'CLEAN' AND uuid IS NOT NULL
                """,
                (local_user_id,),
            ).fetchall()
            for row in local_mappings:
                m_uuid = str(row["uuid"])
                if m_uuid not in authoritative_mapping_uuids and not self.outbox.has_pending_for_entity(
                    conn, local_user_id, "gesture_mapping", m_uuid
                ):
                    cur.execute(
                        "DELETE FROM gesture_mappings WHERE id = ? AND user_id = ?",
                        (row["id"], local_user_id),
                    )
                    reconciled += cur.rowcount

            local_gestures = cur.execute(
                """
                SELECT id, uuid FROM gestures
                WHERE user_id = ? AND sync_status = 'CLEAN' AND uuid IS NOT NULL
                """,
                (local_user_id,),
            ).fetchall()
            surviving_synced_gestures = []
            for row in local_gestures:
                g_uuid = str(row["uuid"])
                if g_uuid not in authoritative_gesture_uuids and not self.outbox.has_pending_for_entity(
                    conn, local_user_id, "gesture", g_uuid
                ):
                    cur.execute(
                        "DELETE FROM gestures WHERE id = ? AND user_id = ?",
                        (row["id"], local_user_id),
                    )
                    reconciled += cur.rowcount
                else:
                    surviving_synced_gestures.append((row["id"], g_uuid))
            conn.commit()

        # Reconcile deleted v2 pixel samples only for surviving gestures that hold synced CLEAN v2 samples
        if self.sample_sync_enabled and surviving_synced_gestures:
            for local_gid, g_uuid in surviving_synced_gestures:
                with self.db_manager.get_connection() as conn:
                    clean_v2_rows = conn.execute(
                        """
                        SELECT id, uuid FROM gesture_samples
                        WHERE gesture_id = ? AND sync_status = 'CLEAN'
                          AND coordinate_space = 'pixel_int_z_float'
                          AND capture_width IS NOT NULL AND capture_height IS NOT NULL
                          AND uuid IS NOT NULL
                        """,
                        (local_gid,),
                    ).fetchall()
                if not clean_v2_rows:
                    continue
                server_gid = self.sample_sync.resolve_server_gesture_id(client, g_uuid)
                if server_gid is None:
                    continue
                active_remote_sample_uuids = set()
                for page in range(1, 51):
                    resp = client.list_gesture_samples(server_gid, page=page, page_size=100)
                    results = resp.get("results") if isinstance(resp, dict) else resp
                    for item in results or []:
                        if item.get("uuid"):
                            active_remote_sample_uuids.add(str(item["uuid"]))
                    if not isinstance(resp, dict) or not resp.get("next"):
                        break

                with self.db_manager.get_connection() as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    cur = conn.cursor()
                    for srow in clean_v2_rows:
                        s_uuid = str(srow["uuid"])
                        if s_uuid not in active_remote_sample_uuids and not self.outbox.has_pending_for_entity(
                            conn, local_user_id, "gesture_sample", s_uuid
                        ):
                            cur.execute("DELETE FROM gesture_samples WHERE id = ?", (srow["id"],))
                            reconciled += cur.rowcount
                    conn.commit()

        return reconciled

    def _apply_pull_page_atomically(self, local_user_id: int, page: dict) -> dict:
        applied_gestures = 0
        applied_mappings = 0
        applied_tombstones = 0
        skipped_mappings = 0

        with self.db_manager.get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.cursor()

            # 1. Apply remote tombstones cleanly without overwriting unsent local creates/edits
            for m_uuid in page.get("deleted_mappings") or []:
                if not m_uuid or self.outbox.has_pending_for_entity(
                    conn, local_user_id, "gesture_mapping", m_uuid
                ):
                    continue
                cur.execute(
                    "DELETE FROM gesture_mappings WHERE uuid = ? AND user_id = ?",
                    (str(m_uuid), local_user_id),
                )
                applied_tombstones += cur.rowcount

            for s_uuid in page.get("deleted_samples") or []:
                if not s_uuid:
                    continue
                cur.execute(
                    """
                    DELETE FROM gesture_samples
                    WHERE uuid = ?
                      AND gesture_id IN (SELECT id FROM gestures WHERE user_id = ?)
                    """,
                    (str(s_uuid), local_user_id),
                )
                applied_tombstones += cur.rowcount

            for g_uuid in page.get("deleted_gestures") or []:
                if not g_uuid or self.outbox.has_pending_for_entity(
                    conn, local_user_id, "gesture", g_uuid
                ):
                    continue
                cur.execute(
                    "DELETE FROM gestures WHERE uuid = ? AND user_id = ?",
                    (str(g_uuid), local_user_id),
                )
                applied_tombstones += cur.rowcount

            # 1b. Apply remote user_settings if no unsent local settings exist
            remote_settings = page.get("user_settings")
            if isinstance(remote_settings, dict):
                s_uuid = remote_settings.get("uuid")
                if not s_uuid or not self.outbox.has_pending_for_entity(
                    conn, local_user_id, "user_settings", str(s_uuid)
                ):
                    rec_cfg = remote_settings.get("recognition_settings") or {}
                    pref_cfg = remote_settings.get("preferences") or {}
                    merged_cfg = {**pref_cfg, **rec_cfg}
                    if remote_settings.get("theme"):
                        merged_cfg["theme"] = remote_settings["theme"]
                    allowed_cols = {
                        "camera_id": int,
                        "detection_confidence": float,
                        "tracking_confidence": float,
                        "prediction_threshold": float,
                        "cooldown_sec": float,
                        "stability_frames": int,
                        "pointer_smoothening": int,
                        "pointer_click_threshold": float,
                        "theme": str,
                        "sound_enabled": int,
                        "auto_start": int,
                    }
                    clean_remote = {
                        k: caster(merged_cfg[k])
                        for k, caster in allowed_cols.items()
                        if k in merged_cfg and merged_cfg[k] is not None
                    }
                    if clean_remote:
                        cur.execute(
                            "INSERT OR IGNORE INTO user_settings (user_id) VALUES (?)",
                            (local_user_id,),
                        )
                        set_clause = ", ".join(f"{k} = ?" for k in clean_remote)
                        cur.execute(
                            f"UPDATE user_settings SET {set_clause} WHERE user_id = ?",
                            [*clean_remote.values(), local_user_id],
                        )

            # 1c. Apply remote activity_events directly to app_logs without re-enqueuing
            for ev in page.get("activity_events") or []:
                ev_title = str(ev.get("title") or ev.get("activity_type") or "INFO")[:32]
                ev_detail = str(ev.get("detail") or "")
                ev_ts = str(ev.get("occurred_at") or "")
                if not ev_detail:
                    continue
                exists = cur.execute(
                    "SELECT 1 FROM app_logs WHERE user_id = ? AND log_level = ? AND message = ? LIMIT 1",
                    (local_user_id, ev_title, ev_detail),
                ).fetchone()
                if not exists:
                    cur.execute(
                        "INSERT INTO app_logs (user_id, log_level, message) VALUES (?, ?, ?)",
                        (local_user_id, ev_title, ev_detail),
                    )

            # 2. Upsert pulled gestures (never overwrite unsent local mutations)
            for g in page.get("gestures") or []:
                g_uuid = str(g["uuid"])
                if self.outbox.has_pending_for_entity(conn, local_user_id, "gesture", g_uuid):
                    continue
                existing = cur.execute(
                    "SELECT id, sync_status FROM gestures WHERE uuid = ? AND user_id = ?",
                    (g_uuid, local_user_id),
                ).fetchone()
                if existing:
                    if existing["sync_status"] != "CLEAN":
                        continue
                    cur.execute(
                        """
                        UPDATE gestures
                        SET name = ?, description = ?, updated_at = ?, is_deleted = 0, sync_status = 'CLEAN'
                        WHERE id = ? AND user_id = ?
                        """,
                        (g["name"], g.get("description", ""), g.get("updated_at"), existing["id"], local_user_id),
                    )
                    applied_gestures += 1
                else:
                    # Handle case-insensitive local gesture name match cleanly
                    by_name = cur.execute(
                        "SELECT id, uuid, sync_status FROM gestures WHERE user_id = ? AND LOWER(name) = LOWER(?)",
                        (local_user_id, g["name"]),
                    ).fetchone()
                    if by_name:
                        if by_name["sync_status"] != "CLEAN" or (
                            by_name["uuid"]
                            and self.outbox.has_pending_for_entity(
                                conn, local_user_id, "gesture", by_name["uuid"]
                            )
                        ):
                            continue
                        cur.execute(
                            """
                            UPDATE gestures
                            SET uuid = ?, name = ?, description = ?, updated_at = ?, is_deleted = 0, sync_status = 'CLEAN'
                            WHERE id = ? AND user_id = ?
                            """,
                            (g_uuid, g["name"], g.get("description", ""), g.get("updated_at"), by_name["id"], local_user_id),
                        )
                        applied_gestures += 1
                    else:
                        cur.execute(
                            """
                            INSERT INTO gestures (
                                user_id, name, hand_type, description, uuid, updated_at, is_deleted, sync_status
                            )
                            VALUES (?, ?, 'single', ?, ?, ?, 0, 'CLEAN')
                            """,
                            (local_user_id, g["name"], g.get("description", ""), g_uuid, g.get("updated_at")),
                        )
                        applied_gestures += 1

            # 3. Upsert pulled mappings
            for m in page.get("mappings") or []:
                m_uuid = str(m["uuid"])
                if self.outbox.has_pending_for_entity(
                    conn, local_user_id, "gesture_mapping", m_uuid
                ):
                    continue

                if not m.get("is_active", True):
                    cur.execute(
                        "DELETE FROM gesture_mappings WHERE uuid = ? AND user_id = ? AND sync_status = 'CLEAN'",
                        (m_uuid, local_user_id),
                    )
                    continue

                try:
                    cat, act, param = to_desktop(m["action_type"], m.get("action_param", ""))
                except UnsupportedMappingError:
                    skipped_mappings += 1
                    continue

                target_gesture = cur.execute(
                    "SELECT id FROM gestures WHERE uuid = ? AND user_id = ? AND is_deleted = 0",
                    (str(m["gesture_uuid"]), local_user_id),
                ).fetchone()
                if not target_gesture:
                    skipped_mappings += 1
                    continue

                gid = target_gesture["id"]
                existing_map = cur.execute(
                    "SELECT id, sync_status FROM gesture_mappings WHERE gesture_id = ? AND user_id = ?",
                    (gid, local_user_id),
                ).fetchone()
                if existing_map and existing_map["sync_status"] != "CLEAN":
                    continue

                cur.execute(
                    """
                    INSERT INTO gesture_mappings (
                        user_id, gesture_id, category, action_name, action_param,
                        uuid, is_active, updated_at, is_deleted, sync_status
                    )
                    VALUES (?, ?, ?, ?, ?, ?, 1, ?, 0, 'CLEAN')
                    ON CONFLICT(gesture_id) DO UPDATE SET
                        category = excluded.category,
                        action_name = excluded.action_name,
                        action_param = excluded.action_param,
                        uuid = excluded.uuid,
                        is_active = 1,
                        updated_at = excluded.updated_at,
                        is_deleted = 0,
                        sync_status = 'CLEAN'
                    WHERE gesture_mappings.user_id = excluded.user_id
                      AND gesture_mappings.sync_status = 'CLEAN'
                    """,
                    (local_user_id, gid, cat, act, param, m_uuid, m.get("updated_at")),
                )
                applied_mappings += 1

            # 4. Persist cursor atomically inside the exact same transaction
            cur.execute(
                """
                INSERT INTO sync_state (
                    local_user_id, pull_cursor, last_pull_at, last_server_timestamp
                )
                VALUES (?, ?, CURRENT_TIMESTAMP, ?)
                ON CONFLICT(local_user_id) DO UPDATE SET
                    pull_cursor = excluded.pull_cursor,
                    last_pull_at = CURRENT_TIMESTAMP,
                    last_server_timestamp = excluded.last_server_timestamp
                """,
                (
                    local_user_id,
                    page.get("next_cursor") or "",
                    page.get("server_timestamp") or "",
                ),
            )
            conn.commit()

        return {
            "gestures": applied_gestures,
            "mappings": applied_mappings,
            "tombstones": applied_tombstones,
            "skipped_mappings": skipped_mappings,
        }
