# SignAssist Production Deployment & Operations Checklist

> **Security Reminder**: Never store actual passwords, JWT signing keys, or `DEVICE_MASTER_KEY` values in documentation, Git commits, or client bundles.

---

## 1. Environment & Infrastructure Requirements
- **Application Runtime**: Python 3.11+ running Django behind Gunicorn / Uvicorn + HTTPS reverse proxy (Nginx / Caddy / Cloud Load Balancer).
- **Database**: Managed or dedicated PostgreSQL 16+ with regular automated snapshots and `SERIALIZABLE` isolation support (`default_transaction_isolation=serializable`).
- **Frontend Hosting**: Static bundle built via `npm run build` (`frontend/dist/`) served over HTTPS with strict `Content-Security-Policy` headers.
- **Media Storage**: Persistent, non-public volume for `MEDIA_ROOT` (`artifacts/user_<id>/<uuid>.npz`); never expose `MEDIA_ROOT` directly as a public static directory.

---

## 2. Required Production Environment Variables
Startup enforces `validate_production_secrets(...)` and Django system check `devices.E001` when `DEBUG=False`:

- `DEBUG=False`
- `SECRET_KEY`: Random `>= 32`-character cryptographic secret (must not start with `django-insecure-`).
- `DEVICE_MASTER_KEY`: Random `>= 32`-character secret (never use the development fallback string; startup fails with `ImproperlyConfigured` if missing, weak, or dev fallback).
- `ALLOWED_HOSTS`: Comma-separated production API hostnames (no `*` wildcard permitted when `DEBUG=False`).
- `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`: Dedicated least-privilege PostgreSQL credentials.
- `CORS_ALLOWED_ORIGINS`: Exact HTTPS frontend origin(s), e.g., `https://app.example.com`.
- `CSRF_TRUSTED_ORIGINS`: Exact HTTPS origin(s), e.g., `https://app.example.com,https://api.example.com`.
- `VITE_API_BASE_URL` (compile-time frontend env): Exact HTTPS API base URL, e.g., `https://api.example.com`.

---

## 3. HTTPS, Proxy & Security Headers
When `DEBUG=False`, Django automatically enables:
- `SECURE_SSL_REDIRECT = True`
- `SECURE_HSTS_SECONDS = 31536000` (`SECURE_HSTS_INCLUDE_SUBDOMAINS = True`, `SECURE_HSTS_PRELOAD = True`)
- `SESSION_COOKIE_SECURE = True`, `CSRF_COOKIE_SECURE = True`, `HttpOnly` enabled
- `SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")` (ensure your reverse proxy strips spoofed `X-Forwarded-Proto` headers from external clients)
- `SECURE_CONTENT_TYPE_NOSNIFF = True`, `X_FRAME_OPTIONS = "DENY"`, `CORS_ALLOW_ALL_ORIGINS = False`

---

## 4. Database Backup & Restore Procedure

### PostgreSQL (Backend)
- **Logical Backup** (before any migration or release):
  ```bash
  pg_dump -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -Fc -f "signassist_pg_$(date +%Y%m%d_%H%M%S).dump" "$DB_NAME"
  ```
- **Restore**:
  ```bash
  pg_restore -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" --clean --if-exists signassist_pg_YYYYMMDD_HHMMSS.dump
  ```

### Desktop SQLite (Local User Data)
- Use SQLite's Online Backup API (`sqlite3.Connection.backup`), never raw file copy while WAL is open:
  ```python
  import sqlite3
  src = sqlite3.connect("file:signassist/database/signassist.db?mode=ro", uri=True)
  dst = sqlite3.connect("signassist/database/signassist_backup.db")
  src.backup(dst)
  dst.close()
  src.close()
  ```
- Verify backup integrity: `PRAGMA integrity_check;` must return `ok`.

---

## 5. Pre-Deployment Checklist
- [ ] All production env vars verified (`SECRET_KEY`, `DEVICE_MASTER_KEY`, `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, `CSRF_TRUSTED_ORIGINS`, PostgreSQL credentials).
- [ ] `python manage.py check --deploy` passes with zero errors (`devices.E001` clean).
- [ ] Database backup taken and verified before applying migrations.
- [ ] `python manage.py migrate --noinput` applied cleanly (`makemigrations --check --dry-run` shows `No changes detected`).
- [ ] Outbox worker scheduled/supervised cleanly (`python manage.py process_outbox`).
- [ ] Periodic tombstone compaction scheduled cleanly within retention window (`python manage.py compact_tombstones --retention-days 30`).
- [ ] Full backend (`tests accounts`), desktop (`signassist/tests`), and frontend (`npm test && npm run build`) suites pass prior to artifact release.
- [ ] Smoke test `/api/v1/auth/token/` and `/api/v1/accounts/me/` over HTTPS from deployed frontend origin.
