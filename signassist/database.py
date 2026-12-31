import sqlite3
import hashlib
import hmac
import json
import os
import secrets
import threading
import uuid
import weakref

if __package__:
    from .app_paths import get_db_path, import_legacy_database_safely, is_frozen
    from .sync.migrations import apply_stage3_migrations
    from .sync.outbox import OutboxRepository
    from .sync.mapping_codec import UnsupportedMappingError, to_backend
    from .sync.sample_sync import (
        COORDINATE_SPACE_PIXEL_V2,
        validate_v2_sample_payload,
        verify_mathematical_and_knn_parity,
    )
else:
    from app_paths import get_db_path, import_legacy_database_safely, is_frozen
    from sync.migrations import apply_stage3_migrations
    from sync.outbox import OutboxRepository
    from sync.mapping_codec import UnsupportedMappingError, to_backend
    from sync.sample_sync import (
        COORDINATE_SPACE_PIXEL_V2,
        validate_v2_sample_payload,
        verify_mathematical_and_knn_parity,
    )


ALLOWED_SETTINGS_COLUMNS = frozenset({
    "camera_id",
    "detection_confidence",
    "tracking_confidence",
    "prediction_threshold",
    "cooldown_sec",
    "stability_frames",
    "pointer_smoothening",
    "pointer_click_threshold",
    "theme",
    "sound_enabled",
    "auto_start",
})


class _SignAssistConnection(sqlite3.Connection):
    """
    Thread-bound SQLite connection that commits/rolls back and closes
    deterministically on context-manager exit.
    """

    def __exit__(self, exc_type, exc_val, exc_tb):
        try:
            return super().__exit__(exc_type, exc_val, exc_tb)
        finally:
            self.close()


class DatabaseManager:
    """
    Database Access Object (DAO) managing SQLite connections, tables,
    user auth, gesture data, landmark samples, action mappings, logs, and metrics.
    """
    def __init__(self, db_path=None):
        if db_path is None:
            db_path = get_db_path()
            if is_frozen():
                from pathlib import Path
                import_legacy_database_safely(Path(db_path))
        self.db_path = db_path
        db_dir = os.path.dirname(self.db_path)
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)
        self._conn_lock = threading.Lock()
        self._thread_connections = {}
        self.init_db()

    def get_connection(self):
        conn = sqlite3.connect(
            self.db_path,
            timeout=5.0,
            check_same_thread=True,
            factory=_SignAssistConnection,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 5000;")
        tid = threading.get_ident()
        with self._conn_lock:
            conns = self._thread_connections.setdefault(tid, weakref.WeakSet())
            conns.add(conn)
        return conn

    def shutdown(self):
        """
        Safely closes any open connections owned by the calling thread and
        checkpoints the WAL journal back into the database file.
        """
        tid = threading.get_ident()
        with self._conn_lock:
            conns = list(self._thread_connections.pop(tid, ()))
        for conn in conns:
            try:
                conn.close()
            except Exception:
                pass
        if self.db_path != ":memory:":
            try:
                with self.get_connection() as conn:
                    conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            except Exception:
                pass

    def create_backup(self, backup_path, verify=True):
        """
        Creates a consistent point-in-time SQLite backup using SQLite's online
        backup API and optionally verifies PRAGMA integrity_check.
        """
        backup_dir = os.path.dirname(os.path.abspath(backup_path))
        if backup_dir:
            os.makedirs(backup_dir, exist_ok=True)
        tmp_path = f"{backup_path}.tmp"
        if os.path.exists(tmp_path):
            os.remove(tmp_path)

        dst_conn = None
        try:
            with self.get_connection() as src_conn:
                dst_conn = sqlite3.connect(tmp_path, timeout=5.0, check_same_thread=True)
                src_conn.backup(dst_conn)
                dst_conn.commit()
                integrity = "ok"
                if verify:
                    row = dst_conn.execute("PRAGMA integrity_check;").fetchone()
                    integrity = row[0] if row else "unknown"
                    if integrity != "ok":
                        raise sqlite3.DatabaseError(f"Backup integrity check failed: {integrity}")
            dst_conn.close()
            dst_conn = None
            os.replace(tmp_path, backup_path)
            return {
                "backup_path": backup_path,
                "integrity_check": integrity,
                "size_bytes": os.path.getsize(backup_path),
            }
        except Exception:
            if dst_conn is not None:
                try:
                    dst_conn.close()
                except Exception:
                    pass
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            raise

    def init_db(self):
        with self.get_connection() as conn:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA synchronous = NORMAL;")
            cursor = conn.cursor()

            # 1. Users Table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    profile_pic TEXT DEFAULT '',
                    remember_me INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # 2. Gestures Table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS gestures (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    hand_type TEXT CHECK(hand_type IN ('single', 'double')) DEFAULT 'single',
                    description TEXT DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                    UNIQUE(user_id, name)
                )
            """)

            # 3. Gesture Samples Table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS gesture_samples (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    gesture_id INTEGER NOT NULL,
                    landmarks_json TEXT NOT NULL,
                    image_path TEXT DEFAULT '',
                    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (gesture_id) REFERENCES gestures(id) ON DELETE CASCADE
                )
            """)

            # 4. Gesture Mapping Table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS gesture_mappings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    gesture_id INTEGER NOT NULL UNIQUE,
                    category TEXT NOT NULL,
                    action_name TEXT NOT NULL,
                    action_param TEXT DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                    FOREIGN KEY (gesture_id) REFERENCES gestures(id) ON DELETE CASCADE
                )
            """)

            # 5. Training History Table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS training_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    accuracy REAL NOT NULL,
                    sample_count INTEGER NOT NULL,
                    training_time_sec REAL NOT NULL,
                    trained_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                )
            """)

            # 6. Application Logs Table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS app_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    log_level TEXT NOT NULL,
                    message TEXT NOT NULL,
                    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # 7. User Settings Table
            # NOTE: stability_frames / action_cooldown / pointer_* columns are NEW,
            # added to support user-configurable multi-frame capture and the new
            # cursor-control feature.
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS user_settings (
                    user_id INTEGER PRIMARY KEY,
                    camera_id INTEGER DEFAULT 0,
                    detection_confidence REAL DEFAULT 0.7,
                    tracking_confidence REAL DEFAULT 0.7,
                    prediction_threshold REAL DEFAULT 0.8,
                    cooldown_sec REAL DEFAULT 1.0,
                    stability_frames INTEGER DEFAULT 5,
                    pointer_smoothening INTEGER DEFAULT 5,
                    pointer_click_threshold REAL DEFAULT 0.15,
                    theme TEXT DEFAULT 'Dark',
                    sound_enabled INTEGER DEFAULT 1,
                    auto_start INTEGER DEFAULT 0,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                )
            """)
            conn.commit()

            # --- Safe migration for DBs created by an earlier version of this
            # app that predates the stability_frames / pointer_* columns. ---
            self._ensure_column(cursor, "user_settings", "stability_frames", "INTEGER DEFAULT 5")
            self._ensure_column(cursor, "user_settings", "pointer_smoothening", "INTEGER DEFAULT 5")
            self._ensure_column(cursor, "user_settings", "pointer_click_threshold", "REAL DEFAULT 0.15")
            conn.commit()

        # Stage 3 Milestone 2 additive sync schema migrations (non-destructive)
        apply_stage3_migrations(self)

    @staticmethod
    def _ensure_column(cursor, table, column, coltype_default):
        cursor.execute(f"PRAGMA table_info({table})")
        existing = {row[1] for row in cursor.fetchall()}
        if column not in existing:
            cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {coltype_default}")

    # --- User Authentication ---
    PBKDF2_PREFIX = "pbkdf2_sha256"
    PBKDF2_ITERATIONS = 310000

    @staticmethod
    def legacy_sha256_hash(password: str) -> str:
        return hashlib.sha256(password.encode("utf-8")).hexdigest()

    @classmethod
    def hash_password(cls, password: str, iterations: int = None) -> str:
        iters = int(iterations or cls.PBKDF2_ITERATIONS)
        salt_hex = secrets.token_hex(16)
        digest = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(salt_hex),
            iters,
        ).hex()
        return f"{cls.PBKDF2_PREFIX}${iters}${salt_hex}${digest}"

    @classmethod
    def verify_password(cls, password: str, stored_hash: str) -> tuple:
        """
        Verifies `password` against `stored_hash`.
        Returns `(is_valid, needs_upgrade)`:
        - Supports salted `pbkdf2_sha256$iterations$salt$digest`
        - Preserves backward compatibility with legacy unsalted SHA-256 hashes
          and signals `needs_upgrade=True` on successful verification.
        """
        if not isinstance(password, str) or not isinstance(stored_hash, str) or not stored_hash:
            return False, False

        if stored_hash.startswith(f"{cls.PBKDF2_PREFIX}$"):
            parts = stored_hash.split("$")
            if len(parts) != 4:
                return False, False
            _, iter_str, salt_hex, expected_hex = parts
            try:
                iters = int(iter_str)
                if iters <= 0:
                    return False, False
                salt_bytes = bytes.fromhex(salt_hex)
                bytes.fromhex(expected_hex)
            except ValueError:
                return False, False
            actual_hex = hashlib.pbkdf2_hmac(
                "sha256",
                password.encode("utf-8"),
                salt_bytes,
                iters,
            ).hex()
            if hmac.compare_digest(actual_hex, expected_hex.lower()):
                return True, iters < cls.PBKDF2_ITERATIONS
            return False, False

        legacy_hex = cls.legacy_sha256_hash(password)
        if hmac.compare_digest(legacy_hex, stored_hash.strip().lower()):
            return True, True
        return False, False

    def register_user(self, username, password, profile_pic=""):
        pwd_hash = self.hash_password(password)
        with self.get_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    "INSERT INTO users (username, password_hash, profile_pic) VALUES (?, ?, ?)",
                    (username, pwd_hash, profile_pic)
                )
                user_id = cursor.lastrowid
                # Init default settings
                cursor.execute("INSERT INTO user_settings (user_id) VALUES (?)", (user_id,))
                conn.commit()
                return user_id, "User registered successfully."
            except sqlite3.IntegrityError:
                return None, "Username already exists."

    def authenticate_user(self, username, password):
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT * FROM users WHERE username = ?",
                (username,),
            )
            row = cursor.fetchone()
            if not row:
                return None

            is_valid, needs_upgrade = self.verify_password(password, row["password_hash"])
            if not is_valid:
                return None

            user_dict = dict(row)
            if needs_upgrade:
                upgraded_hash = self.hash_password(password)
                cursor.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (upgraded_hash, row["id"]),
                )
                conn.commit()
                user_dict["password_hash"] = upgraded_hash
            return user_dict

    def get_user_by_id(self, user_id):
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM users WHERE id = ?", (user_id,))
            row = cursor.fetchone()
            return dict(row) if row else None

    # --- Gesture & Samples ---
    def create_gesture(self, user_id, name, hand_type="single", description=""):
        if user_id is None:
            raise ValueError("user_id is required to create a gesture.")
        gesture_uuid = str(uuid.uuid4())
        with self.get_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    """
                    INSERT INTO gestures (user_id, name, hand_type, description, uuid, updated_at, is_deleted, sync_status)
                    VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP, 0, 'PENDING')
                    """,
                    (user_id, name, hand_type, description, gesture_uuid),
                )
                gid = cursor.lastrowid
                OutboxRepository.enqueue(
                    conn,
                    local_user_id=user_id,
                    entity_type="gesture",
                    entity_uuid=gesture_uuid,
                    operation="UPSERT",
                    payload={"name": name, "description": description or ""},
                    local_row_id=gid,
                )
                conn.commit()
                return gid, "Gesture created successfully."
            except sqlite3.IntegrityError:
                return None, "Gesture with this name already exists."

    def get_user_gestures(self, user_id):
        if user_id is None:
            raise ValueError("user_id is required to list user gestures.")
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT g.*, COUNT(s.id) as sample_count, m.category, m.action_name
                FROM gestures g
                LEFT JOIN gesture_samples s ON g.id = s.gesture_id AND s.is_deleted = 0
                LEFT JOIN gesture_mappings m
                    ON g.id = m.gesture_id AND m.user_id = g.user_id AND m.is_deleted = 0 AND m.is_active = 1
                WHERE g.user_id = ? AND g.is_deleted = 0
                GROUP BY g.id
            """, (user_id,))
            return [dict(r) for r in cursor.fetchall()]

    def add_gesture_sample(
        self,
        gesture_id,
        landmarks_list,
        image_path="",
        user_id=None,
        capture_width=None,
        capture_height=None,
        coordinate_space=None,
        enqueue_sync=True,
    ):
        if user_id is None:
            raise ValueError("user_id is required to add a gesture sample.")
        landmarks_str = json.dumps(landmarks_list)
        sample_uuid = str(uuid.uuid4())
        with self.get_connection() as conn:
            cursor = conn.cursor()
            owner = cursor.execute(
                "SELECT id, uuid FROM gestures WHERE id = ? AND user_id = ? AND is_deleted = 0",
                (gesture_id, user_id),
            ).fetchone()
            if owner is None:
                return None
            cursor.execute(
                """
                INSERT INTO gesture_samples (
                    gesture_id, landmarks_json, image_path, uuid,
                    capture_width, capture_height, coordinate_space, is_deleted, sync_status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, 'PENDING')
                """,
                (
                    gesture_id,
                    landmarks_str,
                    image_path,
                    sample_uuid,
                    capture_width,
                    capture_height,
                    coordinate_space,
                ),
            )
            sample_id = cursor.lastrowid
            if (
                enqueue_sync
                and owner["uuid"]
                and coordinate_space == COORDINATE_SPACE_PIXEL_V2
                and capture_width is not None
                and capture_height is not None
                and verify_mathematical_and_knn_parity()
            ):
                try:
                    validate_v2_sample_payload(
                        landmarks_list,
                        coordinate_space,
                        capture_width,
                        capture_height,
                    )
                    OutboxRepository.enqueue(
                        conn,
                        local_user_id=user_id,
                        entity_type="gesture_sample",
                        entity_uuid=sample_uuid,
                        operation="UPSERT",
                        payload={
                            "gesture_uuid": owner["uuid"],
                            "landmarks_json": landmarks_list,
                            "coordinate_space": COORDINATE_SPACE_PIXEL_V2,
                            "capture_width": int(capture_width),
                            "capture_height": int(capture_height),
                            "image_path": image_path or "",
                        },
                        local_row_id=sample_id,
                    )
                except ValueError:
                    pass
            conn.commit()
            return sample_id

    def add_gesture_samples_bulk(
        self,
        gesture_id,
        samples,
        user_id=None,
        capture_dims=None,
        coordinate_space=None,
        enqueue_sync=True,
    ):
        """
        Save multiple owned gesture landmark samples in one SQLite transaction.
        Preserves historical samples by leaving capture dimensions NULL unless explicitly captured.
        """
        if user_id is None:
            raise ValueError("user_id is required to add gesture samples.")

        if not samples:
            return 0

        cap_w = capture_dims[0] if capture_dims else None
        cap_h = capture_dims[1] if capture_dims else None

        rows = []
        parsed_samples = []
        for landmarks_list in samples:
            landmarks_str = json.dumps(landmarks_list)
            s_uuid = str(uuid.uuid4())
            rows.append(
                (
                    gesture_id,
                    landmarks_str,
                    "",
                    s_uuid,
                    cap_w,
                    cap_h,
                    coordinate_space,
                )
            )
            parsed_samples.append((s_uuid, landmarks_list))

        with self.get_connection() as conn:
            cursor = conn.cursor()
            owner = cursor.execute(
                "SELECT id, uuid FROM gestures WHERE id = ? AND user_id = ? AND is_deleted = 0",
                (gesture_id, user_id),
            ).fetchone()
            if owner is None:
                return 0

            can_enqueue = bool(
                enqueue_sync
                and owner["uuid"]
                and coordinate_space == COORDINATE_SPACE_PIXEL_V2
                and cap_w is not None
                and cap_h is not None
                and verify_mathematical_and_knn_parity()
            )

            for row_tuple, (s_uuid, lm) in zip(rows, parsed_samples):
                cursor.execute(
                    """
                    INSERT INTO gesture_samples
                    (
                        gesture_id,
                        landmarks_json,
                        image_path,
                        uuid,
                        capture_width,
                        capture_height,
                        coordinate_space,
                        is_deleted,
                        sync_status
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, 0, 'PENDING')
                    """,
                    row_tuple,
                )
                sample_id = cursor.lastrowid
                if can_enqueue:
                    try:
                        validate_v2_sample_payload(lm, coordinate_space, cap_w, cap_h)
                        OutboxRepository.enqueue(
                            conn,
                            local_user_id=user_id,
                            entity_type="gesture_sample",
                            entity_uuid=s_uuid,
                            operation="UPSERT",
                            payload={
                                "gesture_uuid": owner["uuid"],
                                "landmarks_json": lm,
                                "coordinate_space": COORDINATE_SPACE_PIXEL_V2,
                                "capture_width": int(cap_w),
                                "capture_height": int(cap_h),
                                "image_path": "",
                            },
                            local_row_id=sample_id,
                        )
                    except ValueError:
                        pass

            conn.commit()
            return len(rows)

    def get_gesture_samples(self, gesture_id, user_id=None, include_foreign_normalized=False):
        if user_id is None:
            raise ValueError("user_id is required to retrieve gesture samples.")
        coord_filter = (
            ""
            if include_foreign_normalized
            else "AND (s.coordinate_space IS NULL OR s.coordinate_space = 'pixel_int_z_float')"
        )
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(f"""
                SELECT s.*
                FROM gesture_samples s
                INNER JOIN gestures g ON s.gesture_id = g.id
                WHERE s.gesture_id = ? AND g.user_id = ? AND s.is_deleted = 0 AND g.is_deleted = 0
                  {coord_filter}
                ORDER BY s.id ASC
            """, (gesture_id, user_id))
            rows = cursor.fetchall()
            results = []
            for r in rows:
                item = dict(r)
                item['landmarks'] = json.loads(item['landmarks_json'])
                results.append(item)
            return results

    def delete_gesture(self, gesture_id, user_id=None):
        if user_id is None:
            raise ValueError("user_id is required to delete a gesture.")
        with self.get_connection() as conn:
            cursor = conn.cursor()
            row = cursor.execute(
                "SELECT id, uuid FROM gestures WHERE id = ? AND user_id = ? AND is_deleted = 0",
                (gesture_id, user_id),
            ).fetchone()
            if row is None:
                return False

            gesture_uuid = row["uuid"]
            mapping_rows = cursor.execute(
                "SELECT uuid FROM gesture_mappings WHERE gesture_id = ? AND user_id = ? AND uuid IS NOT NULL",
                (gesture_id, user_id),
            ).fetchall()

            cursor.execute(
                "DELETE FROM gestures WHERE id = ? AND user_id = ?",
                (gesture_id, user_id),
            )
            deleted = cursor.rowcount > 0
            if deleted:
                for mrow in mapping_rows:
                    OutboxRepository.enqueue(
                        conn,
                        local_user_id=user_id,
                        entity_type="gesture_mapping",
                        entity_uuid=mrow["uuid"],
                        operation="DELETE",
                        payload={"uuid": mrow["uuid"]},
                    )
                if gesture_uuid:
                    OutboxRepository.enqueue(
                        conn,
                        local_user_id=user_id,
                        entity_type="gesture",
                        entity_uuid=gesture_uuid,
                        operation="DELETE",
                        payload={"uuid": gesture_uuid},
                    )
            conn.commit()
            return deleted

    def rename_gesture(self, gesture_id, new_name, user_id=None):
        if user_id is None:
            raise ValueError("user_id is required to rename a gesture.")
        cleaned = (new_name or "").strip()
        if not cleaned:
            return False
        with self.get_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    """
                    UPDATE gestures
                    SET name = ?, updated_at = CURRENT_TIMESTAMP, sync_status = 'PENDING'
                    WHERE id = ? AND user_id = ? AND is_deleted = 0
                    """,
                    (cleaned, gesture_id, user_id),
                )
                if cursor.rowcount <= 0:
                    return False
                row = cursor.execute(
                    "SELECT uuid, name, description FROM gestures WHERE id = ? AND user_id = ?",
                    (gesture_id, user_id),
                ).fetchone()
                if row and row["uuid"]:
                    OutboxRepository.enqueue(
                        conn,
                        local_user_id=user_id,
                        entity_type="gesture",
                        entity_uuid=row["uuid"],
                        operation="UPSERT",
                        payload={"name": row["name"], "description": row["description"] or ""},
                        local_row_id=gesture_id,
                    )
                conn.commit()
                return True
            except sqlite3.IntegrityError:
                return False

    # --- Action Mappings ---
    def save_action_mapping(self, user_id, gesture_id, category, action_name, action_param=""):
        if user_id is None:
            raise ValueError("user_id is required to save an action mapping.")
        with self.get_connection() as conn:
            cursor = conn.cursor()
            gesture_row = cursor.execute(
                "SELECT id, uuid FROM gestures WHERE id = ? AND user_id = ? AND is_deleted = 0",
                (gesture_id, user_id),
            ).fetchone()
            if gesture_row is None:
                return False

            existing_map = cursor.execute(
                "SELECT id, uuid, user_id FROM gesture_mappings WHERE gesture_id = ?",
                (gesture_id,),
            ).fetchone()
            if existing_map and existing_map["user_id"] != user_id:
                return False

            mapping_uuid = (existing_map["uuid"] if existing_map and existing_map["uuid"] else str(uuid.uuid4()))
            cursor.execute("""
                INSERT INTO gesture_mappings (
                    user_id, gesture_id, category, action_name, action_param,
                    uuid, is_active, updated_at, is_deleted, sync_status
                )
                VALUES (?, ?, ?, ?, ?, ?, 1, CURRENT_TIMESTAMP, 0, 'PENDING')
                ON CONFLICT(gesture_id) DO UPDATE SET
                    category=excluded.category,
                    action_name=excluded.action_name,
                    action_param=excluded.action_param,
                    uuid=COALESCE(gesture_mappings.uuid, excluded.uuid),
                    is_active=1,
                    updated_at=CURRENT_TIMESTAMP,
                    is_deleted=0,
                    sync_status='PENDING'
                WHERE gesture_mappings.user_id = excluded.user_id
            """, (user_id, gesture_id, category, action_name, action_param, mapping_uuid))
            saved = cursor.rowcount > 0
            if saved and gesture_row["uuid"]:
                try:
                    encoded = to_backend(category, action_name, action_param)
                    OutboxRepository.enqueue(
                        conn,
                        local_user_id=user_id,
                        entity_type="gesture_mapping",
                        entity_uuid=mapping_uuid,
                        operation="UPSERT",
                        payload={
                            "gesture_uuid": gesture_row["uuid"],
                            "action_type": encoded["action_type"],
                            "action_param": encoded["action_param"],
                            "is_active": True,
                        },
                        local_row_id=existing_map["id"] if existing_map else cursor.lastrowid,
                    )
                except UnsupportedMappingError:
                    pass
            conn.commit()
            return saved

    def get_action_mappings(self, user_id):
        if user_id is None:
            raise ValueError("user_id is required to retrieve action mappings.")
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT m.*, g.name as gesture_name, g.hand_type
                FROM gesture_mappings m
                JOIN gestures g ON m.gesture_id = g.id
                WHERE m.user_id = ? AND g.user_id = ?
                  AND m.is_deleted = 0 AND m.is_active = 1 AND g.is_deleted = 0
            """, (user_id, user_id))
            return [dict(r) for r in cursor.fetchall()]

    # --- Settings, Training History & Logs ---
    def get_settings(self, user_id):
        if user_id is None:
            raise ValueError("user_id is required to read settings.")
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM user_settings WHERE user_id = ?", (user_id,))
            row = cursor.fetchone()
            return dict(row) if row else {}

    def update_settings(self, user_id, **kwargs):
        if user_id is None:
            raise ValueError("user_id is required to update settings.")
        if not kwargs:
            return False
        invalid_keys = [k for k in kwargs.keys() if k not in ALLOWED_SETTINGS_COLUMNS]
        if invalid_keys:
            raise ValueError(f"Unsupported user_settings column(s): {', '.join(invalid_keys)}")
        with self.get_connection() as conn:
            cursor = conn.cursor()
            fields = ", ".join([f"{k} = ?" for k in kwargs.keys()])
            values = list(kwargs.values()) + [user_id]
            cursor.execute(f"UPDATE user_settings SET {fields} WHERE user_id = ?", values)
            conn.commit()
            return cursor.rowcount > 0

    def record_training_history(self, user_id, accuracy, sample_count, training_time_sec):
        if user_id is None:
            raise ValueError("user_id is required to record training history.")
        with self.get_connection() as conn:
            cursor = conn.cursor()
            owner = cursor.execute("SELECT id FROM users WHERE id = ?", (user_id,)).fetchone()
            if owner is None:
                return None
            cursor.execute(
                """
                INSERT INTO training_history (user_id, accuracy, sample_count, training_time_sec)
                VALUES (?, ?, ?, ?)
                """,
                (user_id, float(accuracy), int(sample_count), float(training_time_sec)),
            )
            conn.commit()
            return cursor.lastrowid

    def get_training_history(self, user_id, limit=50):
        if user_id is None:
            raise ValueError("user_id is required to retrieve training history.")
        safe_limit = max(1, int(limit))
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT * FROM training_history WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                (user_id, safe_limit),
            )
            return [dict(r) for r in cursor.fetchall()]

    def log_event(self, user_id, level, message):
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO app_logs (user_id, log_level, message) VALUES (?, ?, ?)",
                (user_id, level, message)
            )
            if user_id is not None:
                from sync.outbox import OutboxRepository
                OutboxRepository.enqueue(
                    conn,
                    local_user_id=user_id,
                    entity_type="activity_event",
                    entity_uuid=str(uuid.uuid4()),
                    operation="UPSERT",
                    payload={
                        "activity_type": f"desktop_{str(level).lower()}",
                        "title": str(level),
                        "detail": str(message),
                    },
                )
            conn.commit()

    def get_user_settings(self, user_id):
        if user_id is None:
            raise ValueError("user_id is required to retrieve settings.")
        with self.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM user_settings WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            return dict(row) if row else {}

    def save_user_settings(self, user_id, settings_dict: dict, enqueue_sync: bool = True):
        if user_id is None:
            raise ValueError("user_id is required to save settings.")
        allowed = {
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
        clean = {}
        for k, caster in allowed.items():
            if k in (settings_dict or {}) and settings_dict[k] is not None:
                clean[k] = caster(settings_dict[k])

        with self.get_connection() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO user_settings (user_id) VALUES (?)",
                (user_id,),
            )
            if clean:
                set_clause = ", ".join(f"{k} = ?" for k in clean)
                conn.execute(
                    f"UPDATE user_settings SET {set_clause} WHERE user_id = ?",
                    [*clean.values(), user_id],
                )
            if enqueue_sync:
                from sync.outbox import OutboxRepository
                rec_payload = {k: v for k, v in clean.items() if k != "theme"}
                payload = {"recognition_settings": rec_payload}
                if "theme" in clean:
                    payload["theme"] = clean["theme"]
                OutboxRepository.enqueue(
                    conn,
                    local_user_id=user_id,
                    entity_type="user_settings",
                    entity_uuid=str(uuid.uuid5(uuid.NAMESPACE_DNS, f"signassist-settings-{user_id}")),
                    operation="UPSERT",
                    payload=payload,
                )
            conn.commit()

    def get_logs(self, user_id=None, limit=100):
        if user_id is None:
            raise ValueError("user_id is required to retrieve logs.")
        safe_limit = max(1, int(limit))
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT * FROM app_logs WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                (user_id, safe_limit),
            )
            return [dict(r) for r in cursor.fetchall()]

    def get_database_integrity_report(self):
        """
        Non-destructively inspect foreign key integrity and violations.
        Does not delete, modify, or repair any historical records.
        """
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("PRAGMA foreign_key_check;")
            violations = cursor.fetchall()
            return {
                "fk_violations_count": len(violations),
                "violations": [list(v) for v in violations]
            }

