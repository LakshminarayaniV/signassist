# SignAssist Developer Guide

## 1. System Architecture
SignAssist consists of three cooperating components sharing an offline-first cloud contract:
1. **Windows Desktop Application (`signassist/`)**: CustomTkinter GUI + MediaPipe/OpenCV hand tracking + Scikit-Learn KNN (`127D` float32 feature vectors) + local SQLite (`signassist/database/signassist.db`) + background `SyncCoordinator` / `SyncWorker`.
2. **Django REST Backend (`backend/`)**: Django 5.2 + DRF + SimpleJWT + PostgreSQL (`default_transaction_isolation=serializable`), device HMAC-SHA256 authentication (`devices`), transactional idempotency & outbox (`idempotency`), gestures/samples/mappings (`gestures`), model artifact validation & storage (`model_artifacts`), and pull/push engine (`sync`).
3. **React Companion Frontend (`frontend/`)**: Vite + React 18 SPA talking exclusively over HTTPS/REST to Django using ephemeral in-memory JWT storage (`src/services/tokenStore.js`) and a single-flight refresh lock (`src/services/apiClient.js`).

---

## 2. Environment Variables
Keep secrets strictly in `.env` files (never commit credentials or tokens).

### Backend (`backend/.env`)
| Variable | Purpose | Notes |
| :--- | :--- | :--- |
| `SECRET_KEY` | Django & JWT signing key | Must be `>= 32` chars and non-default when `DEBUG=False` |
| `DEVICE_MASTER_KEY` | HKDF master secret for device HMAC keys | **Required** (`>= 32` chars, non-default) whenever `DEBUG=False` |
| `DEBUG` | `True` for local dev, `False` for prod | Startup fails closed if prod secrets are missing when `False` |
| `ALLOWED_HOSTS` | Comma-separated hostnames | Cannot contain `*` or be empty when `DEBUG=False` |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | PostgreSQL connection parameters | PostgreSQL required; backend never falls back to SQLite |
| `CORS_ALLOWED_ORIGINS` | Allowed browser origins | Default includes `http://localhost:5173,http://127.0.0.1:5173` |
| `CSRF_TRUSTED_ORIGINS` | Trusted HTTPS origins | Set for production domain(s) |
| `JWT_ACCESS_TOKEN_LIFETIME_MINUTES` | Access token TTL | Default `60` |
| `JWT_REFRESH_TOKEN_LIFETIME_DAYS` | Refresh token TTL | Default `30` (`ROTATE_REFRESH_TOKENS=True`) |
| `SYNC_TOMBSTONE_RETENTION_DAYS` | Tombstone retention horizon | Default `30` days |
| `SYNC_CURSOR_MAX_AGE_DAYS` | Max device pull cursor age | Defaults to `SYNC_TOMBSTONE_RETENTION_DAYS` |

### Frontend (`frontend/.env`)
| Variable | Purpose |
| :--- | :--- |
| `VITE_API_BASE_URL` | Backend base URL without trailing slash (e.g., `http://127.0.0.1:8000` in dev, `https://api.example.com` in prod) |

---

## 3. Setup & Local Development

### PostgreSQL Configuration
1. Install PostgreSQL 16–18 and create your application database and superuser/role.
2. Backend configures `"options": "-c default_transaction_isolation=serializable"` on `DATABASES['default']`.

### Django Backend Setup (`backend/`)
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
# Configure backend\.env
python manage.py check
python manage.py migrate
python manage.py runserver 127.0.0.1:8000
```

### Windows Desktop Setup (`signassist/`)
- Canonical entrypoint: `python signassist/main.py`.
- Uses per-thread SQLite connections with `PRAGMA foreign_keys = ON` and WAL journaling, closed cleanly on shutdown (`db_manager.shutdown()`).
- Local credentials use salted `PBKDF2-HMAC-SHA256` (`DatabaseManager.PBKDF2_ITERATIONS = 310000`) with login-time upgrade from legacy SHA-256 hashes.
- Device HMAC secrets and refresh tokens are stored in Windows Credential Manager (`keyring`) with DPAPI vault fallback (`signassist/sync/keystore.py`), never inside SQLite.

### React Frontend Setup (`frontend/`)
```powershell
cd frontend
copy .env.example .env
npm install
npm run dev
```

---

## 4. Database Migrations & Data Preservation Rules
- **Backend (PostgreSQL)**: Generate and apply via standard Django `makemigrations` / `migrate`. Verify consistency with `python manage.py makemigrations --check --dry-run`.
- **Desktop (SQLite)**: Schema extensions live in `signassist/sync/migrations.py` (`apply_stage3_migrations`) and run additively. Historical Phase 1 samples (`capture_width IS NULL`) and orphan records (`200` samples, `4` mappings) are never repaired, reassigned, or auto-pushed.

---

## 5. Model Artifact Workflow (No Pickle Over Network)
1. **Desktop Training**: `KNNModelManager.train()` saves local artifacts under `models/user_<id>/` (`model.npz` + `artifact_meta.json` + local cache) and records a pending entry in `local_model_artifacts`.
2. **Upload & Server Validation**: `ModelSyncService` uploads raw `.npz` bytes (`X` `float32 (N, 127)`, `y` `int32 (N,)`) with deterministic `X-Idempotency-Key` to `POST /api/v1/model-artifacts/upload/`. `ModelValidationService.validate_artifact()` validates archive safety (`allow_pickle=False`), dimensions, checksums, and label map bijections.
3. **Activation & Secure Download**: Authorized activation (`POST /api/v1/model-artifacts/{id}/activate/`) updates `is_active` atomically. Other linked desktops download `GET /api/v1/model-artifacts/{id}/download/`, verify `X-Weights-Checksum` & `X-Metadata-Checksum`, load with `allow_pickle=False`, reconstruct `KNeighborsClassifier` via trusted local code, and swap files atomically. Web API serializers never expose `weights_path`.

---

## 6. Sync Architecture & Reliability
- **Device HMAC Signing**: All `/api/v1/sync/*` and rotation calls verify `X-Device-Id`, `X-Device-Timestamp` (±300s clock skew), `X-Device-Nonce` (replay-checked in PostgreSQL `DeviceNonce`), and `X-Device-Signature` using HKDF-SHA256-derived keys.
- **Push Before Pull**: `SyncEngine.sync_once()` recovers stale `IN_FLIGHT` outbox rows, pushes batched mutations (`sync_outbox`) idempotently (`batch_id` / `X-Idempotency-Key`), handles server gesture `ALIASED` responses, then pulls paginated changes (`(updated_at, id)` composite cursors) committing data and cursor atomically per page.
- **Tombstones & Safe Full Resync**: `OutboxMessage` deletion events (`gesture.deleted`, `mapping.deleted`, `sample.deleted`) feed `/api/v1/sync/pull/`. Outbox acknowledgment (`process_outbox`) preserves tombstones; dedicated `manage.py compact_tombstones` purges expired `SENT` tombstones older than `SYNC_TOMBSTONE_RETENTION_DAYS` and updates `TombstoneCompactionCheckpoint`. Returning devices with older/invalidated cursors receive `HTTP 410 CURSOR_STALE` and perform a safe full resync that reconciles deleted `CLEAN` entities without deleting unsent `PENDING` items, historical samples, or orphans.
- **Sample Sync v2**: Parity-gated (`SampleSyncService.verify_mathematical_and_knn_parity()`) lossless transfer (`coordinate_space="pixel_int_z_float"` + `capture_width` & `capture_height`), preserving `0.0` float32 feature drift while keeping `capture_width IS NULL` historical samples local-only and isolating foreign `normalized_unit` REST samples from Phase 1 KNN training.

---

## 7. Testing Instructions
- **Desktop Suite**:
  ```powershell
  python -m unittest discover -s signassist/tests -p "test_*.py" -v
  ```
- **Backend Suite** (uses disposable PostgreSQL test DB created/destroyed by Django):
  ```powershell
  cd backend
  python manage.py check
  python manage.py makemigrations --check --dry-run
  python manage.py test tests accounts --noinput --verbosity=1
  ```
- **Frontend Suite & Production Build**:
  ```powershell
  cd frontend
  npm test
  npm run build
  ```
