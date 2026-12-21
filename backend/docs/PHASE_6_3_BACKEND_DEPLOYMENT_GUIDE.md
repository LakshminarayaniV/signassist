# SignAssist — Phase 6.3 Production Backend Deployment Guide (₹0 Free Tier)

> **Status**: Preparation & Pre-Deployment Audit Complete. No cloud resources created, no deployment executed, ₹0 spent.

## 1. Free-Tier Architecture
- **Backend**: Render Free Web Service (`512 MB` RAM, `0.1` CPU, ephemeral filesystem, free `*.onrender.com` subdomain).
- **Database**: Neon Free PostgreSQL (**Direct Connection** endpoint initially, `0.5 GB` storage, `SERIALIZABLE` isolation).
- **Email**: Brevo Free HTTPS API v3 (`accounts.email_backends.BrevoAPIEmailBackend`, port `443`, `300` emails/day).
- **Model Storage**: PostgreSQL `BinaryField` (`MEDIA_STORAGE_MODE=db`).
- **Shared Cache**: Django `DatabaseCache` (`CACHE_BACKEND=db`, `DB_CACHE_TABLE=signassist_cache`).

---

## 2. Render Web Service Configuration
- **Root Directory**: `backend`
- **Build Command**:
  ```bash
  pip install -r requirements.txt && python manage.py collectstatic --noinput
  ```
- **Start Command**:
  ```bash
  gunicorn config.wsgi:application -c ../deploy/gunicorn.conf.py --bind 0.0.0.0:$PORT
  ```
  *(Note: `deploy/gunicorn.conf.py` defaults `bind` to `127.0.0.1:8000`, so `--bind 0.0.0.0:$PORT` is required on Render.)*
- **Health Check Path**: `/api/v1/health/live/`

---

## 3. Production Environment Variables Checklist (Render)
Never commit real secrets to Git. Set these in the Render Dashboard:

| Variable | Value / Placeholder | Notes |
|---|---|---|
| `DEBUG` | `False` | Enforces `validate_production_secrets()` |
| `SECRET_KEY` | `<64-char-random-secret>` | Required `>= 32` chars, not `django-insecure-*` |
| `DEVICE_MASTER_KEY` | `<48-char-random-secret>` | Required `>= 32` chars, not dev fallback |
| `DEVICE_MASTER_KEY_VERSION` | `v1` | Key ring version |
| `ALLOWED_HOSTS` | `<your-service>.onrender.com` | Explicit host, no `*` |
| `DB_HOST` | `<neon-direct-host>.neon.tech` | Use Neon **Direct** endpoint (not `-pooler`) |
| `DB_PORT` | `5432` | PostgreSQL port |
| `DB_NAME` | `<neon-db-name>` | `settings.py` reads `DB_*`, not `DATABASE_URL` |
| `DB_USER` | `<neon-db-user>` | Neon role |
| `DB_PASSWORD` | `<neon-db-password>` | Neon password |
| `DB_SSLMODE` | `require` | Required for Neon TLS |
| `DB_CONN_MAX_AGE` | `60` | Persistent connection age |
| `GUNICORN_WORKERS` | `1` | Safe for 512 MB Render Free RAM |
| `GUNICORN_THREADS` | `2` | Sync worker threads |
| `MEDIA_STORAGE_MODE` | `db` | Stores NPZ artifacts in PostgreSQL `weights_blob` |
| `CACHE_BACKEND` | `db` | Shared `DatabaseCache` |
| `DB_CACHE_TABLE` | `signassist_cache` | Created via `createcachetable` |
| `EMAIL_BACKEND` | `accounts.email_backends.BrevoAPIEmailBackend` | Overrides default SMTP backend |
| `BREVO_API_KEY` | `<brevo-v3-api-key>` | HTTPS API v3 key |
| `DEFAULT_FROM_EMAIL` | `SignAssist <noreply@yourdomain.example>` | Verified sender in Brevo |
| `FRONTEND_BASE_URL` | `https://<your-pages-app>.pages.dev` | Used in verification/reset links |
| `CORS_ALLOWED_ORIGINS` | `https://<your-pages-app>.pages.dev` | Explicit origin, no wildcard |
| `CSRF_TRUSTED_ORIGINS` | `https://<your-pages-app>.pages.dev,https://<your-service>.onrender.com` | Explicit HTTPS origins |
| `SECURE_SSL_REDIRECT` | `True` | Enforces HTTPS |
| `USE_X_FORWARDED_PROTO` | `True` | Behind Render's TLS proxy |

---

## 4. Initial Database & Verification Commands
Run once after Neon & Render are provisioned (via Render Shell or local env pointing to Neon):
```bash
python manage.py migrate --noinput
python manage.py createcachetable
python manage.py check --deploy
```
Verify endpoints:
- `GET https://<your-service>.onrender.com/api/v1/health/live/` -> `200 OK`
- `GET https://<your-service>.onrender.com/api/v1/health/ready/` -> `200 OK`

---

## 5. Rollback & Backup Policy
- **Application Rollback**: Re-deploy the previous known-good commit/image in Render. **Never** automatically restore an older database backup during an application rollback (prevents erasing new user registrations/data).
- **Backups**: Run `backup_coordinated.py` to create encrypted PostgreSQL + `weights_blob` backups and store them off-site / locally.

---

## 6. Resource & Reliability Notes (Render Free)
- **Measured Local `django.setup()` RSS**: `53.45 MB` on Windows (excludes Gunicorn master/worker overhead, `psycopg2` buffers, and peak NPZ validation allocations; live Render Linux RSS is **NOT VERIFIED** until deployed).
- **Cold Starts & Sleep**: Render Free Web Services spin down after 15 minutes of inactivity; the first request after sleep incurs a cold-start delay.
- **Neon Free**: `0.5 GB` storage limit; Direct connection preserves `SERIALIZABLE` isolation (`-c default_transaction_isolation=serializable`).

---

## 7. Free-Tier Verification Checklist (₹0 Budget)
| Service | Card Required? | Free-Tier Limits | Sleep / Pause / Billing Risk |
|---|---|---|---|
| **Render Free Web Service** | No | 512 MB RAM, 0.1 CPU, 750 free instance-hours/month, ephemeral disk | Spins down after 15 min inactivity; no auto-billing without card |
| **Neon Free PostgreSQL** | No | 0.5 GB storage, 100 CU-hours/month | Compute suspends after 5 min inactivity (wakes on connect); no auto-billing |
| **Brevo Free API** | No | 300 emails/day via HTTPS API v3 | Daily cap; no auto-billing |
| **Cloudflare Pages Free** | No | Unlimited bandwidth, 500 builds/month | No sleep; no auto-billing |

---

## 8. Final Deployment Decision (Phase 6.3)
- **Decision**: **Suitable only for a private demonstration** (or very low-traffic invite-only testing).
- **Rationale**:
  - **Cold Starts & Sleep**: Render Free spins down after 15 minutes of inactivity (30–60s+ cold-start delay), and Neon Free suspends compute after 5 minutes.
  - **512 MB RAM**: Live Gunicorn + `psycopg2` + NPZ validation peak RSS on Linux has not been measured yet; `GUNICORN_WORKERS=1` limits concurrency.
  - **Ephemeral Filesystem**: Solved for model artifacts via `MEDIA_STORAGE_MODE=db` (`weights_blob` in PostgreSQL), but Neon Free's 0.5 GB storage cap limits total user-uploaded models.
  - **No-Card ₹0 Alternatives**: No other genuinely ₹0, no-card-required PaaS offers persistent always-on Python/Django + PostgreSQL + HTTPS without sleep/RAM limits (e.g. Railway/Fly.io/Heroku/AWS/GCP require a payment card or have no permanent free tier).
