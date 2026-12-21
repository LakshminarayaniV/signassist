# SignAssist Stage 5.3 — Production Deployment & Operations Guide

> **Notice**: This document covers Stage 5.3 production-readiness preparation and architecture specifications. Do not commit real credentials (`SECRET_KEY`, `DEVICE_MASTER_KEY`, SMTP passwords, DB passwords, or `BACKUP_ENCRYPTION_KEY`) to Git or expose them in `frontend/`.

---

## 1. Recommended Architecture

- **Web Frontend**: Static Vite/React bundle (`frontend/dist/`) served on **Cloudflare Pages** (global CDN, automatic HTTPS, zero server maintenance).
- **Backend API & Workers**: Single **Ubuntu 24.04 LTS VPS** running:
  - **Nginx** (TLS termination via Let's Encrypt, strips client `X-Forwarded-Proto`, blocks direct `/media/` access, serves `/static/`).
  - **Gunicorn** (`deploy/gunicorn.conf.py`, `config.wsgi:application`) supervised by `deploy/systemd/signassist-api.service`.
  - **Outbox Processor Worker** (`manage.py process_outbox`) supervised by `deploy/systemd/signassist-outbox.service`.
  - **Tombstone Compaction Timer** (`manage.py compact_tombstones --retention-days 30`) scheduled daily by `deploy/systemd/signassist-compact.timer`.
- **Database**: **PostgreSQL 16/18** configured with `default_transaction_isolation=serializable`, `CONN_MAX_AGE=60`, and `CONN_HEALTH_CHECKS=True`.
- **Shared Rate-Limit Cache**: Either Django `DatabaseCache` (`CACHE_BACKEND=db`, initialized via `manage.py createcachetable`) or local **Redis** (`REDIS_URL=redis://127.0.0.1:6379/1` if `redis` is installed) so multi-worker Gunicorn enforces `ScopedRateThrottle` consistently across workers.

---

## 2. Server Specifications, Realistic Memory Budget & Monthly Cost

### Why 4 GB RAM Is the Safer Initial Baseline
While 2 GB RAM can boot Django + PostgreSQL under light load, **4 GB RAM (+ 2 GB swap)** is the safer initial VPS configuration because:
- **PostgreSQL** (`shared_buffers`, worker connections under `SERIALIZABLE`): **~512 MB – 1 GB**
- **Gunicorn** (3–4 sync workers importing NumPy/Django for NPZ artifact validation up to 15 MB uploads): **~150–250 MB per worker (~800 MB – 1 GB total)**
- **`process_outbox` worker + Nginx + OS + Certbot**: **~300–500 MB**
- **`pg_dump` + OpenSSL encryption + `tar` burst during coordinated backups**: **~400–700 MB** peak headroom

### Storage Sizing (40–80 GB NVMe SSD)
- Ubuntu OS, Python venv, Nginx, PostgreSQL binaries & logs: **~6–8 GB**
- PostgreSQL data + WAL segments: **~1–5 GB** initially (scales with synced Sample v2 rows)
- Persistent `MEDIA_ROOT` (`/var/lib/signassist/media`, NPZ models at ~50–250 KB/model): **~0.25–2.5 GB** for 1,000–10,000 users
- Local temporary staging headroom before off-site backup upload: **~5 GB+**

### Realistic Monthly Cost Breakdown

| Component | Tier / Provider | Estimated Monthly Cost |
| --- | --- | --- |
| **VPS (2 vCPU, 4 GB RAM, 40–80 GB NVMe SSD)** | Hetzner CX22 / DigitalOcean Basic / equivalent | **\$5.00 – \$12.00 / mo** *(or \$24/mo on 4 GB DO droplet)* |
| **React Frontend Hosting** | Cloudflare Pages (Free Tier) | **\$0 / mo** |
| **Off-Site Encrypted Backups** | Cloudflare R2 (10 GB Free Tier, \$0.015/GB beyond) | **\$0 / mo** |
| **Transactional Email (SMTP)** | Brevo (300/day free) or Resend (3,000/mo free) | **\$0 / mo** |
| **Domain Registration** | Cloudflare Registrar / equivalent | **~\$0.90 – \$1.20 / mo** (amortized) |
| **Total Estimated Launch Cost** | — | **~\$6 – \$13 / mo** *(depending on VPS provider)* |

---

## 3. Secrets & Production Startup Guardrails

- Generate fresh production secrets directly on the host (`/etc/signassist/backend.env`, `chmod 600`, owned by `root:signassist`):
  - `SECRET_KEY` (`>= 32` chars, never `django-insecure-*`)
  - `DEVICE_MASTER_KEY` (`>= 32` chars, never `DEV_FALLBACK_DEVICE_MASTER_KEY`)
  - `BACKUP_ENCRYPTION_KEY` (`>= 16` chars, stored separately from `MEDIA_ROOT` and source control)
- When `DEBUG=False`, startup (`validate_production_secrets` + Django system check `devices.E001`) fails closed if:
  - `SECRET_KEY` or `DEVICE_MASTER_KEY` is missing, weak, or uses the dev fallback.
  - `ALLOWED_HOSTS` is empty or contains `*`.
  - `CACHES['default']` uses non-shared `LocMemCache` or `DummyCache`.

---

## 4. Health Endpoints (Liveness vs. Readiness)

- **`GET /api/v1/health/live/`**: Lightweight process check returning `200 {"status": "ok"}` (exempt from rate throttling; no DB/cache calls).
- **`GET /api/v1/health/ready/`**: Verifies PostgreSQL `SELECT 1` + `SHOW transaction_isolation == serializable`, shared cache round-trip, and `MEDIA_ROOT` availability, returning `200 {"status": "ready", "checks": ...}` or `503 {"status": "unavailable", "checks": ...}` without leaking hostnames, credentials, filesystem paths, or tracebacks.

---

## 5. Coordinated, Encrypted Backup & Verified Recovery

### Consistency & Security Mechanism
1. `deploy/scripts/backup_coordinated.py` acquires `MEDIA_ROOT/.backup_quiesce.lock`.
2. While held, `ModelArtifactUploadView`, `ModelArtifactViewSet.validate`, and `ModelArtifactViewSet.activate` return `503 Service Unavailable` (`Retry-After: 5`) instead of writing/changing artifacts mid-snapshot.
3. PostgreSQL is dumped via `pg_dump -Fc` (MVCC consistent snapshot), `MEDIA_ROOT` is archived excluding `.env*`, `*.key`, `*.pem`, `*secret*`, and lock files, and every `ModelArtifact.weights_path` + `weights_checksum` in DB is verified against the archived `.npz` files.
4. `db.dump`, `media.tar.gz`, and `manifest.json` are encrypted together via OpenSSL `libcrypto` (**AES-256-GCM AEAD + PBKDF2-HMAC-SHA256 `200,000` iterations**, `deploy/scripts/backup_crypto.py`) using `BACKUP_ENCRYPTION_KEY` (passed via environment, never CLI args) and accompanied by `<bundle>.tar.enc.sha256`. All temporary plaintext files are deleted immediately before return.

### Backup & Restore Commands
```bash
# Backup (before migrations or via daily cron/systemd timer)
python deploy/scripts/backup_coordinated.py \
  --db-name "$DB_NAME" --db-user "$DB_USER" --db-host "$DB_HOST" --db-port "$DB_PORT" \
  --media-root "$MEDIA_ROOT" --output-dir /var/backups/signassist

# Restore & verify checksums (into target DB and MEDIA_ROOT)
python deploy/scripts/restore_coordinated.py \
  --bundle /var/backups/signassist/signassist_backup_YYYYMMDDTHHMMSSZ.tar.enc \
  --db-name "$DB_NAME" --db-user "$DB_USER" --db-host "$DB_HOST" --db-port "$DB_PORT" \
  --target-media-root "$MEDIA_ROOT"
```

---

## 6. Deployment & Rollback Steps

1. Take a coordinated encrypted backup (`backup_coordinated.py`).
2. Run `python manage.py check --deploy`.
3. If using `CACHE_BACKEND=db`, run `python manage.py createcachetable signassist_cache`.
4. Apply migrations: `python manage.py migrate --noinput`.
5. Collect static files: `python manage.py collectstatic --noinput`.
6. Restart systemd services (`signassist-api.service`, `signassist-outbox.service`) and verify `GET /api/v1/health/live/` and `GET /api/v1/health/ready/` return HTTP `200`.
7. **Application-Only Rollback (Default)**: Stop `signassist-api` and `signassist-outbox`, check out the previous release tag, and restart services without touching the database (preserving new user registrations and synced changes).
8. **Disaster Recovery DB Restore (Separate Procedure Only)**: Only run `restore_coordinated.py` if database corruption or irreversible schema damage occurred and after an explicit data-loss assessment, because restoring an older snapshot discards writes created after that backup.

---

## 7. Phase 1 Preservation Guarantee
Production deployment uses PostgreSQL exclusively (`DATABASES["default"]`). Desktop clients continue operating offline-first against local SQLite (`signassist/database/signassist.db`) with `model.pkl`/`labels.pkl` and Phase 1 KNN pipelines completely untouched.
