import json
import uuid

from .mapping_codec import UnsupportedMappingError, to_backend

ENTITY_ORDER = {
    "gesture": 0,
    "gesture_mapping": 1,
    "user_settings": 2,
    "activity_event": 3,
    "gesture_sample": 4,
}


class OutboxRepository:
    """
    Transactional SQLite outbox manager supporting enqueue, batch claiming,
    idempotent persistent batch_id assignment, completion, failure, and
    crash/restart recovery.
    """

    def __init__(self, db_manager):
        self.db_manager = db_manager

    @staticmethod
    def enqueue(
        conn,
        local_user_id: int,
        entity_type: str,
        entity_uuid: str,
        operation: str,
        payload: dict,
        local_row_id: int = None,
    ) -> int:
        if entity_type not in ENTITY_ORDER:
            raise ValueError(f"Unsupported outbox entity_type: {entity_type}")
        if operation not in ("UPSERT", "DELETE"):
            raise ValueError(f"Unsupported outbox operation: {operation}")
        if not entity_uuid:
            raise ValueError("entity_uuid is required for outbox enqueue.")

        cur = conn.cursor()
        # Supersede still-pending identical entity events to prevent redundant queue bloat
        if operation == "DELETE":
            cur.execute(
                """
                DELETE FROM sync_outbox
                WHERE local_user_id = ? AND entity_type = ? AND entity_uuid = ? AND status = 'PENDING'
                """,
                (local_user_id, entity_type, str(entity_uuid)),
            )
        else:
            cur.execute(
                """
                DELETE FROM sync_outbox
                WHERE local_user_id = ? AND entity_type = ? AND entity_uuid = ?
                  AND operation = 'UPSERT' AND status = 'PENDING'
                """,
                (local_user_id, entity_type, str(entity_uuid)),
            )

        cur.execute(
            """
            INSERT INTO sync_outbox (
                local_user_id, entity_type, local_row_id, entity_uuid,
                operation, payload_json, status
            )
            VALUES (?, ?, ?, ?, ?, ?, 'PENDING')
            """,
            (
                local_user_id,
                entity_type,
                local_row_id,
                str(entity_uuid),
                operation,
                json.dumps(payload, sort_keys=True, separators=(",", ":")),
            ),
        )
        return cur.lastrowid

    def list_pending(self, local_user_id: int, limit: int = 100) -> list:
        with self.db_manager.get_connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM sync_outbox
                WHERE local_user_id = ? AND status = 'PENDING'
                ORDER BY
                    CASE entity_type
                        WHEN 'gesture' THEN 0
                        WHEN 'gesture_mapping' THEN 1
                        ELSE 2
                    END,
                    id ASC
                LIMIT ?
                """,
                (local_user_id, int(limit)),
            ).fetchall()
            return [dict(r) for r in rows]

    def recover_stale_in_flight(self, local_user_id: int = None) -> int:
        """
        Reverts interrupted IN_FLIGHT items back to PENDING while preserving
        any previously assigned batch_id so retries remain idempotent.
        """
        with self.db_manager.get_connection() as conn:
            cur = conn.cursor()
            if local_user_id is not None:
                cur.execute(
                    """
                    UPDATE sync_outbox
                    SET status = 'PENDING', updated_at = CURRENT_TIMESTAMP
                    WHERE local_user_id = ? AND status = 'IN_FLIGHT'
                    """,
                    (local_user_id,),
                )
            else:
                cur.execute(
                    """
                    UPDATE sync_outbox
                    SET status = 'PENDING', updated_at = CURRENT_TIMESTAMP
                    WHERE status = 'IN_FLIGHT'
                    """
                )
            conn.commit()
            return cur.rowcount

    def claim_pending_batch(
        self, local_user_id: int, limit: int = 100, allow_samples: bool = False
    ) -> tuple:
        """
        Atomically claims up to `limit` PENDING rows for push.
        If all claimed rows already share an uncommitted retry batch_id,
        reuses that batch_id; otherwise allocates a new batch_id and persists it.
        """
        capped = max(1, min(int(limit), 100))
        with self.db_manager.get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.cursor()
            if allow_samples:
                rows = cur.execute(
                    """
                    SELECT * FROM sync_outbox
                    WHERE local_user_id = ? AND status = 'PENDING'
                    ORDER BY
                        CASE entity_type
                            WHEN 'gesture' THEN 0
                            WHEN 'gesture_mapping' THEN 1
                            WHEN 'user_settings' THEN 2
                            WHEN 'activity_event' THEN 3
                            ELSE 4
                        END,
                        id ASC
                    LIMIT ?
                    """,
                    (local_user_id, capped),
                ).fetchall()
            else:
                rows = cur.execute(
                    """
                    SELECT * FROM sync_outbox
                    WHERE local_user_id = ? AND status = 'PENDING'
                      AND entity_type IN ('gesture', 'gesture_mapping', 'user_settings', 'activity_event')
                    ORDER BY
                        CASE entity_type
                            WHEN 'gesture' THEN 0
                            WHEN 'gesture_mapping' THEN 1
                            WHEN 'user_settings' THEN 2
                            ELSE 3
                        END,
                        id ASC
                    LIMIT ?
                    """,
                    (local_user_id, capped),
                ).fetchall()

            if not rows:
                conn.commit()
                return None, []

            existing_batch_ids = {r["batch_id"] for r in rows if r["batch_id"]}
            if len(existing_batch_ids) == 1 and all(r["batch_id"] for r in rows):
                candidate_batch_id = next(iter(existing_batch_ids))
                total_in_batch = cur.execute(
                    "SELECT COUNT(*) FROM sync_outbox WHERE local_user_id = ? AND batch_id = ?",
                    (local_user_id, candidate_batch_id),
                ).fetchone()[0]
                if total_in_batch == len(rows):
                    batch_id = candidate_batch_id
                else:
                    batch_id = str(uuid.uuid4())
            else:
                batch_id = str(uuid.uuid4())

            row_ids = [r["id"] for r in rows]
            placeholders = ",".join("?" for _ in row_ids)
            cur.execute(
                f"""
                UPDATE sync_outbox
                SET status = 'IN_FLIGHT',
                    batch_id = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id IN ({placeholders}) AND local_user_id = ?
                """,
                [batch_id, *row_ids, local_user_id],
            )
            claimed = cur.execute(
                f"SELECT * FROM sync_outbox WHERE id IN ({placeholders}) ORDER BY id ASC",
                row_ids,
            ).fetchall()
            conn.commit()
            return batch_id, [dict(r) for r in claimed]

    def mark_sent(self, local_user_id: int, batch_id: str, outbox_rows: list):
        if not outbox_rows:
            return
        with self.db_manager.get_connection() as conn:
            cur = conn.cursor()
            for item in outbox_rows:
                cur.execute(
                    """
                    UPDATE sync_outbox
                    SET status = 'SENT', last_error = '', updated_at = CURRENT_TIMESTAMP
                    WHERE id = ? AND local_user_id = ? AND batch_id = ?
                    """,
                    (item["id"], local_user_id, batch_id),
                )
                etype = item["entity_type"]
                euuid = item["entity_uuid"]
                if item["operation"] == "UPSERT":
                    if etype == "gesture":
                        cur.execute(
                            "UPDATE gestures SET sync_status = 'CLEAN' WHERE uuid = ? AND user_id = ?",
                            (euuid, local_user_id),
                        )
                    elif etype == "gesture_mapping":
                        cur.execute(
                            "UPDATE gesture_mappings SET sync_status = 'CLEAN' WHERE uuid = ? AND user_id = ?",
                            (euuid, local_user_id),
                        )
                    elif etype == "gesture_sample":
                        cur.execute(
                            """
                            UPDATE gesture_samples
                            SET sync_status = 'CLEAN'
                            WHERE uuid = ?
                              AND gesture_id IN (SELECT id FROM gestures WHERE user_id = ?)
                            """,
                            (euuid, local_user_id),
                        )
                    elif etype in ("user_settings", "activity_event"):
                        # Settings and activity events have no separate sync_status column
                        pass
            conn.commit()

    def mark_failed(
        self, local_user_id: int, row_ids: list, error_message: str, terminal: bool = False
    ):
        if not row_ids:
            return
        new_status = "FAILED" if terminal else "PENDING"
        safe_err = str(error_message)[:1000]
        placeholders = ",".join("?" for _ in row_ids)
        with self.db_manager.get_connection() as conn:
            conn.execute(
                f"""
                UPDATE sync_outbox
                SET status = ?,
                    retry_count = retry_count + 1,
                    last_error = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id IN ({placeholders}) AND local_user_id = ?
                """,
                [new_status, safe_err, *row_ids, local_user_id],
            )
            conn.commit()

    @staticmethod
    def has_pending_for_entity(
        conn, local_user_id: int, entity_type: str, entity_uuid: str
    ) -> bool:
        row = conn.execute(
            """
            SELECT 1 FROM sync_outbox
            WHERE local_user_id = ? AND entity_type = ? AND entity_uuid = ?
              AND status IN ('PENDING', 'IN_FLIGHT')
            LIMIT 1
            """,
            (local_user_id, entity_type, str(entity_uuid)),
        ).fetchone()
        return row is not None

    def backfill_pending_entities(
        self, local_user_id: int, include_samples: bool = False, sample_limit: int = 200
    ) -> dict:
        """
        Enqueues owned, non-deleted gestures and supported mappings whose
        sync_status != 'CLEAN' and which do not already have a queued outbox item.
        Historical samples without verified backend-compatible format remain local-only.
        When `include_samples=True`, only verified `pixel_int_z_float` v2 samples
        with capture dimensions are eligible for Sample Sync v2.
        """
        enqueued_gestures = 0
        enqueued_mappings = 0
        skipped_mappings = 0
        enqueued_samples = 0
        skipped_samples = 0

        with self.db_manager.get_connection() as conn:
            cur = conn.cursor()
            gestures = cur.execute(
                """
                SELECT g.id, g.uuid, g.name, g.description
                FROM gestures g
                INNER JOIN users u ON g.user_id = u.id
                WHERE g.user_id = ? AND g.is_deleted = 0 AND g.uuid IS NOT NULL
                  AND g.sync_status != 'CLEAN'
                ORDER BY g.id ASC
                """,
                (local_user_id,),
            ).fetchall()
            for g in gestures:
                if not self.has_pending_for_entity(conn, local_user_id, "gesture", g["uuid"]):
                    self.enqueue(
                        conn,
                        local_user_id=local_user_id,
                        entity_type="gesture",
                        entity_uuid=g["uuid"],
                        operation="UPSERT",
                        payload={"name": g["name"], "description": g["description"] or ""},
                        local_row_id=g["id"],
                    )
                    enqueued_gestures += 1

            mappings = cur.execute(
                """
                SELECT m.id, m.uuid, m.category, m.action_name, m.action_param, m.is_active,
                       g.uuid AS gesture_uuid
                FROM gesture_mappings m
                INNER JOIN gestures g ON m.gesture_id = g.id
                INNER JOIN users u ON m.user_id = u.id
                WHERE m.user_id = ? AND g.user_id = ? AND m.is_deleted = 0
                  AND g.is_deleted = 0 AND m.uuid IS NOT NULL AND g.uuid IS NOT NULL
                  AND m.sync_status != 'CLEAN'
                ORDER BY m.id ASC
                """,
                (local_user_id, local_user_id),
            ).fetchall()
            for m in mappings:
                if self.has_pending_for_entity(
                    conn, local_user_id, "gesture_mapping", m["uuid"]
                ):
                    continue
                try:
                    encoded = to_backend(
                        m["category"], m["action_name"], m["action_param"] or ""
                    )
                except UnsupportedMappingError:
                    skipped_mappings += 1
                    continue
                self.enqueue(
                    conn,
                    local_user_id=local_user_id,
                    entity_type="gesture_mapping",
                    entity_uuid=m["uuid"],
                    operation="UPSERT",
                    payload={
                        "gesture_uuid": m["gesture_uuid"],
                        "action_type": encoded["action_type"],
                        "action_param": encoded["action_param"],
                        "is_active": bool(m["is_active"]),
                    },
                    local_row_id=m["id"],
                )
                enqueued_mappings += 1

            if include_samples:
                from .sample_sync import COORDINATE_SPACE_PIXEL_V2, validate_v2_sample_payload

                samples = cur.execute(
                    """
                    SELECT s.id, s.uuid, s.landmarks_json, s.image_path,
                           s.capture_width, s.capture_height, s.coordinate_space,
                           g.uuid AS gesture_uuid
                    FROM gesture_samples s
                    INNER JOIN gestures g ON s.gesture_id = g.id
                    INNER JOIN users u ON g.user_id = u.id
                    WHERE g.user_id = ? AND g.is_deleted = 0 AND s.is_deleted = 0
                      AND s.uuid IS NOT NULL AND g.uuid IS NOT NULL
                      AND s.coordinate_space = ?
                      AND s.capture_width IS NOT NULL AND s.capture_height IS NOT NULL
                      AND s.sync_status != 'CLEAN'
                    ORDER BY s.id ASC
                    LIMIT ?
                    """,
                    (local_user_id, COORDINATE_SPACE_PIXEL_V2, max(1, int(sample_limit))),
                ).fetchall()
                for s in samples:
                    if self.has_pending_for_entity(
                        conn, local_user_id, "gesture_sample", s["uuid"]
                    ):
                        continue
                    try:
                        lm = json.loads(s["landmarks_json"])
                        validate_v2_sample_payload(
                            lm,
                            s["coordinate_space"],
                            s["capture_width"],
                            s["capture_height"],
                        )
                    except Exception:
                        skipped_samples += 1
                        continue
                    self.enqueue(
                        conn,
                        local_user_id=local_user_id,
                        entity_type="gesture_sample",
                        entity_uuid=s["uuid"],
                        operation="UPSERT",
                        payload={
                            "gesture_uuid": s["gesture_uuid"],
                            "landmarks_json": lm,
                            "coordinate_space": s["coordinate_space"],
                            "capture_width": int(s["capture_width"]),
                            "capture_height": int(s["capture_height"]),
                            "image_path": s["image_path"] or "",
                        },
                        local_row_id=s["id"],
                    )
                    enqueued_samples += 1

            conn.commit()

        return {
            "enqueued_gestures": enqueued_gestures,
            "enqueued_mappings": enqueued_mappings,
            "skipped_mappings": skipped_mappings,
            "enqueued_samples": enqueued_samples,
            "skipped_samples": skipped_samples,
        }

    def count_pending(self, local_user_id: int) -> int:
        with self.db_manager.get_connection() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) FROM sync_outbox
                WHERE local_user_id = ? AND status IN ('PENDING', 'IN_FLIGHT')
                """,
                (local_user_id,),
            ).fetchone()
            return int(row[0]) if row else 0
