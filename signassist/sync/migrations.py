import os
import uuid
from datetime import datetime, timezone

SCHEMA_VERSION = 3


def _table_exists(cursor, table_name: str) -> bool:
    row = cursor.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone()
    return row is not None


def _ensure_column(cursor, table: str, column: str, coltype_default: str):
    cursor.execute(f"PRAGMA table_info({table})")
    existing = {row[1] for row in cursor.fetchall()}
    if column not in existing:
        cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {coltype_default}")


def apply_stage3_migrations(db_manager):
    """
    Safely and idempotently applies Stage 3 Milestone 2 additive SQLite schema
    migrations without modifying historical IDs, landmark coordinates, or
    pre-existing orphan records.
    """
    needs_pre_migration_backup = False
    if db_manager.db_path != ":memory:" and os.path.exists(db_manager.db_path):
        with db_manager.get_connection() as check_conn:
            check_cur = check_conn.cursor()
            has_users = _table_exists(check_cur, "users")
            has_mig = _table_exists(check_cur, "sync_schema_migrations")
            current_ver = 0
            if has_mig:
                row = check_cur.execute(
                    "SELECT COALESCE(MAX(version), 0) FROM sync_schema_migrations"
                ).fetchone()
                current_ver = int(row[0]) if row else 0
            if has_users and current_ver < SCHEMA_VERSION:
                needs_pre_migration_backup = True

    if needs_pre_migration_backup:
        db_dir = os.path.dirname(os.path.abspath(db_manager.db_path))
        db_stem = os.path.splitext(os.path.basename(db_manager.db_path))[0]
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
        backup_path = os.path.join(
            db_dir, "backups", f"{db_stem}_pre_m2_{ts}.db"
        )
        db_manager.create_backup(backup_path, verify=True)

    with db_manager.get_connection() as conn:
        cursor = conn.cursor()

        # 1. Migration ledger table
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS sync_schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        # Check current applied version
        ver_row = cursor.execute(
            "SELECT COALESCE(MAX(version), 0) FROM sync_schema_migrations"
        ).fetchone()
        current_version = int(ver_row[0]) if ver_row else 0

        # 2. Additive columns on existing Phase 1 tables (preserve legacy rows & nulls)
        _ensure_column(cursor, "users", "local_pw_scheme", "TEXT NOT NULL DEFAULT 'sha256'")

        _ensure_column(cursor, "gestures", "uuid", "TEXT")
        _ensure_column(cursor, "gestures", "updated_at", "TIMESTAMP")
        _ensure_column(cursor, "gestures", "is_deleted", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(cursor, "gestures", "sync_status", "TEXT NOT NULL DEFAULT 'PENDING'")

        _ensure_column(cursor, "gesture_samples", "uuid", "TEXT")
        _ensure_column(cursor, "gesture_samples", "capture_width", "INTEGER")
        _ensure_column(cursor, "gesture_samples", "capture_height", "INTEGER")
        _ensure_column(cursor, "gesture_samples", "coordinate_space", "TEXT")
        _ensure_column(cursor, "gesture_samples", "is_deleted", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(cursor, "gesture_samples", "sync_status", "TEXT NOT NULL DEFAULT 'PENDING'")

        _ensure_column(cursor, "gesture_mappings", "uuid", "TEXT")
        _ensure_column(cursor, "gesture_mappings", "is_active", "INTEGER NOT NULL DEFAULT 1")
        _ensure_column(cursor, "gesture_mappings", "updated_at", "TIMESTAMP")
        _ensure_column(cursor, "gesture_mappings", "is_deleted", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(cursor, "gesture_mappings", "sync_status", "TEXT NOT NULL DEFAULT 'PENDING'")

        # Partial unique indexes allow orphan historical rows to stay NULL safely
        cursor.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_gestures_uuid "
            "ON gestures(uuid) WHERE uuid IS NOT NULL"
        )
        cursor.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_gesture_samples_uuid "
            "ON gesture_samples(uuid) WHERE uuid IS NOT NULL"
        )
        cursor.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_gesture_mappings_uuid "
            "ON gesture_mappings(uuid) WHERE uuid IS NOT NULL"
        )

        # 3. Sync metadata tables (never store raw device secrets or refresh tokens)
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS sync_accounts (
                local_user_id INTEGER PRIMARY KEY,
                remote_user_uuid TEXT NOT NULL,
                remote_email TEXT NOT NULL,
                base_url TEXT NOT NULL,
                linked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_auth_at TIMESTAMP,
                is_cloud_enabled INTEGER NOT NULL DEFAULT 1,
                FOREIGN KEY (local_user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS device_credentials (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                local_user_id INTEGER NOT NULL UNIQUE,
                device_uuid TEXT NOT NULL UNIQUE,
                device_name TEXT NOT NULL,
                device_type TEXT NOT NULL DEFAULT 'desktop',
                os_info TEXT DEFAULT '',
                key_version INTEGER NOT NULL DEFAULT 1,
                pending_key_version INTEGER,
                is_revoked INTEGER NOT NULL DEFAULT 0,
                registered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_verified_at TIMESTAMP,
                FOREIGN KEY (local_user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS sync_outbox (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                local_user_id INTEGER NOT NULL,
                entity_type TEXT NOT NULL CHECK(entity_type IN ('gesture','gesture_mapping','gesture_sample','user_settings','activity_event')),
                local_row_id INTEGER,
                entity_uuid TEXT NOT NULL,
                operation TEXT NOT NULL CHECK(operation IN ('UPSERT','DELETE')),
                payload_json TEXT NOT NULL,
                batch_id TEXT,
                status TEXT NOT NULL DEFAULT 'PENDING' CHECK(status IN ('PENDING','IN_FLIGHT','SENT','FAILED')),
                retry_count INTEGER NOT NULL DEFAULT 0,
                last_error TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (local_user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_sync_outbox_user_status "
            "ON sync_outbox(local_user_id, status, id)"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_sync_outbox_entity "
            "ON sync_outbox(local_user_id, entity_type, entity_uuid, status)"
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS sync_state (
                local_user_id INTEGER PRIMARY KEY,
                device_uuid TEXT DEFAULT '',
                pull_cursor TEXT DEFAULT '',
                last_push_at TIMESTAMP,
                last_pull_at TIMESTAMP,
                last_server_timestamp TEXT DEFAULT '',
                clock_offset_sec REAL NOT NULL DEFAULT 0.0,
                sync_status TEXT NOT NULL DEFAULT 'IDLE',
                last_error TEXT DEFAULT '',
                FOREIGN KEY (local_user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS local_model_artifacts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                local_user_id INTEGER NOT NULL,
                remote_artifact_uuid TEXT,
                trained_on_device_uuid TEXT DEFAULT '',
                pipeline_version TEXT NOT NULL DEFAULT 'v1-127d',
                feature_dimension INTEGER NOT NULL DEFAULT 127,
                n_samples INTEGER NOT NULL DEFAULT 0,
                n_classes INTEGER NOT NULL DEFAULT 0,
                knn_k INTEGER NOT NULL DEFAULT 5,
                weights_checksum TEXT DEFAULT '',
                metadata_checksum TEXT DEFAULT '',
                validation_status TEXT NOT NULL DEFAULT 'PENDING',
                is_active INTEGER NOT NULL DEFAULT 0,
                source TEXT NOT NULL DEFAULT 'local' CHECK(source IN ('local','remote')),
                local_dir TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                activated_at TIMESTAMP,
                FOREIGN KEY (local_user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_local_model_user_active "
            "ON local_model_artifacts(local_user_id, is_active)"
        )

        # 4. Backfill UUIDs & timestamps strictly for valid owned non-orphan records
        valid_gestures = cursor.execute(
            """
            SELECT g.id
            FROM gestures g
            INNER JOIN users u ON g.user_id = u.id
            WHERE g.uuid IS NULL
            """
        ).fetchall()
        if valid_gestures:
            cursor.executemany(
                "UPDATE gestures SET uuid = ?, updated_at = COALESCE(updated_at, created_at, CURRENT_TIMESTAMP) WHERE id = ?",
                [(str(uuid.uuid4()), row[0]) for row in valid_gestures],
            )
        cursor.execute(
            """
            UPDATE gestures
            SET updated_at = COALESCE(updated_at, created_at, CURRENT_TIMESTAMP)
            WHERE updated_at IS NULL AND user_id IN (SELECT id FROM users)
            """
        )

        valid_samples = cursor.execute(
            """
            SELECT s.id
            FROM gesture_samples s
            INNER JOIN gestures g ON s.gesture_id = g.id
            INNER JOIN users u ON g.user_id = u.id
            WHERE s.uuid IS NULL
            """
        ).fetchall()
        if valid_samples:
            cursor.executemany(
                "UPDATE gesture_samples SET uuid = ? WHERE id = ?",
                [(str(uuid.uuid4()), row[0]) for row in valid_samples],
            )

        valid_mappings = cursor.execute(
            """
            SELECT m.id
            FROM gesture_mappings m
            INNER JOIN gestures g ON m.gesture_id = g.id
            INNER JOIN users u ON m.user_id = u.id
            WHERE m.uuid IS NULL AND g.user_id = m.user_id
            """
        ).fetchall()
        if valid_mappings:
            cursor.executemany(
                "UPDATE gesture_mappings SET uuid = ?, updated_at = COALESCE(updated_at, created_at, CURRENT_TIMESTAMP) WHERE id = ?",
                [(str(uuid.uuid4()), row[0]) for row in valid_mappings],
            )
        cursor.execute(
            """
            UPDATE gesture_mappings
            SET updated_at = COALESCE(updated_at, created_at, CURRENT_TIMESTAMP)
            WHERE updated_at IS NULL
              AND user_id IN (SELECT id FROM users)
              AND gesture_id IN (SELECT id FROM gestures)
            """
        )

        if current_version < 3:
            # Rebuild sync_outbox if it still has the v2 CHECK constraint
            ddl_row = cursor.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='sync_outbox'"
            ).fetchone()
            ddl_sql = ddl_row[0] if ddl_row and ddl_row[0] else ""
            if "user_settings" not in ddl_sql or "activity_event" not in ddl_sql:
                cursor.execute(
                    """
                    CREATE TABLE sync_outbox_v3 (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        local_user_id INTEGER NOT NULL,
                        entity_type TEXT NOT NULL CHECK(entity_type IN ('gesture','gesture_mapping','gesture_sample','user_settings','activity_event')),
                        local_row_id INTEGER,
                        entity_uuid TEXT NOT NULL,
                        operation TEXT NOT NULL CHECK(operation IN ('UPSERT','DELETE')),
                        payload_json TEXT NOT NULL,
                        batch_id TEXT,
                        status TEXT NOT NULL DEFAULT 'PENDING' CHECK(status IN ('PENDING','IN_FLIGHT','SENT','FAILED')),
                        retry_count INTEGER NOT NULL DEFAULT 0,
                        last_error TEXT DEFAULT '',
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        FOREIGN KEY (local_user_id) REFERENCES users(id) ON DELETE CASCADE
                    )
                    """
                )
                cursor.execute(
                    """
                    INSERT INTO sync_outbox_v3 (
                        id, local_user_id, entity_type, local_row_id, entity_uuid,
                        operation, payload_json, batch_id, status, retry_count,
                        last_error, created_at, updated_at
                    )
                    SELECT
                        id, local_user_id, entity_type, local_row_id, entity_uuid,
                        operation, payload_json, batch_id, status, retry_count,
                        last_error, created_at, updated_at
                    FROM sync_outbox
                    """
                )
                cursor.execute("DROP TABLE sync_outbox")
                cursor.execute("ALTER TABLE sync_outbox_v3 RENAME TO sync_outbox")
                cursor.execute(
                    "CREATE INDEX IF NOT EXISTS idx_sync_outbox_user_status "
                    "ON sync_outbox(local_user_id, status, id)"
                )
                cursor.execute(
                    "CREATE INDEX IF NOT EXISTS idx_sync_outbox_entity "
                    "ON sync_outbox(local_user_id, entity_type, entity_uuid, status)"
                )

        if current_version < SCHEMA_VERSION:
            cursor.execute(
                "INSERT OR IGNORE INTO sync_schema_migrations (version, name) VALUES (?, ?)",
                (SCHEMA_VERSION, "stage3_milestone2_sync_foundation_v3"),
            )

        conn.commit()
