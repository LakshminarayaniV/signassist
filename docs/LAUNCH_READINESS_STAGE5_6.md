# SignAssist Stage 5.6 — Security, Backups, Monitoring & Launch Readiness

> **Preparation Scope**: No domain, hosting, Cloudflare resources, or live SMTP credentials have been provisioned yet. Replace all placeholders before public launch.

---

## 1. Security & Logging Controls

- **Structured Logging (`backend/config/logging_filters.py` + `backend/config/settings.py`)**:
  - `RedactingFilter` scrubs `Bearer` tokens, JWTs (`eyJ...`), `password`, `SECRET_KEY`, `DEVICE_MASTER_KEY`, `BACKUP_ENCRYPTION_KEY`, `refresh`/`access` tokens, `signature`, and query-string `?token=` values before emitting logs.
  - `django.security` and `signassist.security` loggers are configured alongside root logging without exposing credentials.

---

## 2. Automated Encrypted Backups & Retention

- `deploy/scripts/backup_coordinated.py --retain-days 14` acquires `MEDIA_ROOT/.backup_quiesce.lock`, captures `pg_dump -Fc` + `MEDIA_ROOT` archive (excluding `.env*`, `*.key`, `*.pem`, `*secret*`), verifies `ModelArtifact` SHA-256s, encrypts with OpenSSL `libcrypto` AES-256-GCM + PBKDF2-HMAC-SHA256, writes `<bundle>.tar.enc.sha256`, and prunes expired bundles older than `retain_days`.
- `deploy/systemd/signassist-backup.service` and `deploy/systemd/signassist-backup.timer` schedule daily automated backups.
- **Rollback Policy**: Default to **application-only rollback** (Cloudflare Pages rollback + VPS code checkout + service restart). Never auto-restore an older PostgreSQL backup during an application rollback.

---

## 3. Operational Monitoring & Pre-Launch Validation

- **Ops Health Check (`deploy/scripts/check_ops_health.py`)**:
  - Verifies disk usage `< 85%`, latest encrypted backup age `< 26h`, and optional `GET /api/v1/health/ready/` (`200`).
- **Pre-Launch Config Validator (`deploy/scripts/verify_launch_config.py`)**:
  - Fails if `yourdomain.example` or `[SUPPORT EMAIL TO BE ADDED BEFORE PUBLIC LAUNCH]` remain in production deployment files (`frontend/public/_headers`, `deploy/nginx/signassist.conf`, `frontend/src/pages/PrivacyPage.jsx`, `frontend/src/pages/TermsPage.jsx`).

---

## 4. Mandatory Public Launch Blockers

- [ ] Register custom domain and configure Cloudflare DNS (`app.` → Pages, `api.` → VPS, SPF/DKIM/DMARC).
- [ ] Provision Ubuntu 24.04 LTS VPS (2 vCPU, 4 GB RAM, 40–80 GB SSD), PostgreSQL (`SERIALIZABLE`), Nginx + Certbot TLS, and systemd services (`signassist-api`, `signassist-outbox`, `signassist-compact.timer`, `signassist-backup.timer`).
- [ ] Configure real transactional SMTP credentials and test live registration, email verification, and password reset.
- [ ] Replace `yourdomain.example` and `[SUPPORT EMAIL TO BE ADDED BEFORE PUBLIC LAUNCH]`, then run `deploy/scripts/verify_launch_config.py`.
- [ ] Build & test Windows `SignAssist.exe` + `SignAssist-Setup-<version>.exe` (with `pyinstaller` + Inno Setup 6) on a clean Windows machine, and publish `.sha256` checksum.
