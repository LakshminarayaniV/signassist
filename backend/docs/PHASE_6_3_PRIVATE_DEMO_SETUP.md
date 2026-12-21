# SignAssist — Phase 6.3 Part A: Private Demo Setup Guide (₹0 Free Tier)

> **Status**: Part A Preparation Only. No accounts created, no resources provisioned, no deployment executed, ₹0 spent.
> **Scope**: Private Demonstration only (not for general public production traffic).

---

## 1. Neon Free PostgreSQL Setup
1. Go to `https://neon.tech` and click **Sign Up** (use GitHub or email — **no credit card required**).
2. **Watch for paid prompts**: During onboarding, if prompted to choose a plan or add a payment method, select **Free Plan** (`0.5 GB` storage, `100` CU-hours/month) and skip any payment/upgrade screens.
3. Create a project:
   - **Project Name**: `signassist-demo`
   - **Postgres Version**: `16` or `17`
   - **Region**: Choose the region closest to your Render region (e.g. `AWS US East` or `Singapore`).
4. In the **Connection Details** panel:
   - **CRITICAL**: Toggle **Connection pooling** to **OFF** (select **Direct connection**, NOT `-pooler`).
   - Copy the individual values (not the full URL) for Render:
     - `DB_HOST` (e.g. `ep-xxxx.us-east-1.aws.neon.tech`)
     - `DB_PORT` (`5432`)
     - `DB_NAME` (`neondb`)
     - `DB_USER` (`neondb_owner`)
     - `DB_PASSWORD` (your Neon password)
     - `DB_SSLMODE` = `require`

---

## 2. Brevo Free HTTPS API Setup
1. Go to `https://www.brevo.com` and click **Sign up free** (**no credit card required**).
2. **Watch for paid prompts**: Select the **Free** plan (`300` emails/day). Skip any paid upgrade offers.
3. Verify a sender identity:
   - Go to **Senders, Domains & Dedicated IPs** -> **Senders** -> **Add a sender**.
   - Add your email address and verify it via the confirmation email.
   - Use this exact email for `DEFAULT_FROM_EMAIL` (e.g. `SignAssist <your-verified-email@example.com>`).
4. Generate an API key:
   - Go to **SMTP & API** -> **API Keys** -> **Generate a new API key**.
   - Copy the `xkeysib-...` key once and store it as `BREVO_API_KEY`.

---

## 3. Secure Secret Generation (Run Locally)
Generate `SECRET_KEY` and `DEVICE_MASTER_KEY` locally using Python (never commit them):
```powershell
python -c "import secrets; print('SECRET_KEY=' + secrets.token_urlsafe(48))"
python -c "import secrets; print('DEVICE_MASTER_KEY=' + secrets.token_urlsafe(36))"
```

---

## 4. Render Free Web Service Setup
1. Go to `https://render.com` and sign in with GitHub (**no credit card required** for Free Web Services).
2. Click **New +** -> **Web Service** -> connect your SignAssist GitHub repository.
3. **Watch for paid prompts**: Under **Instance Type**, explicitly select **Free** (`$0/month`, `512 MB` RAM, `0.1` CPU). Do **not** select Starter or any paid tier.
4. Configure the service:
   - **Name**: `signassist-demo-api` (gives `https://signassist-demo-api.onrender.com`)
   - **Root Directory**: `backend`
   - **Runtime**: `Python 3`
   - **Build Command**:
     ```bash
     pip install -r requirements.txt && python manage.py collectstatic --noinput
     ```
   - **Start Command**:
     ```bash
     gunicorn config.wsgi:application --bind 0.0.0.0:$PORT -c ../deploy/gunicorn.conf.py
     ```
   - **Health Check Path**: `/api/v1/health/live/`
5. Add **Environment Variables** in Render (use your actual Neon, Brevo, and generated secret values):
   - `DEBUG` = `False`
   - `SECRET_KEY` = `<generated-64-char-secret>`
   - `DEVICE_MASTER_KEY` = `<generated-48-char-secret>`
   - `DEVICE_MASTER_KEY_VERSION` = `v1`
   - `ALLOWED_HOSTS` = `<your-service>.onrender.com`
   - `DB_HOST` = `<neon-direct-host>`
   - `DB_PORT` = `5432`
   - `DB_NAME` = `<neon-db-name>`
   - `DB_USER` = `<neon-db-user>`
   - `DB_PASSWORD` = `<neon-db-password>`
   - `DB_SSLMODE` = `require`
   - `DB_CONN_MAX_AGE` = `60`
   - `GUNICORN_WORKERS` = `1`
   - `GUNICORN_THREADS` = `2`
   - `MEDIA_STORAGE_MODE` = `db`
   - `CACHE_BACKEND` = `db`
   - `DB_CACHE_TABLE` = `signassist_cache`
   - `EMAIL_BACKEND` = `accounts.email_backends.BrevoAPIEmailBackend`
   - `BREVO_API_KEY` = `<brevo-v3-api-key>`
   - `DEFAULT_FROM_EMAIL` = `SignAssist <your-verified-sender@example.com>`
   - `FRONTEND_BASE_URL` = `https://<your-pages-app>.pages.dev` *(update in Phase 6.4)*
   - `CORS_ALLOWED_ORIGINS` = `https://<your-pages-app>.pages.dev`
   - `CSRF_TRUSTED_ORIGINS` = `https://<your-pages-app>.pages.dev,https://<your-service>.onrender.com`
   - `SECURE_SSL_REDIRECT` = `True`
   - `USE_X_FORWARDED_PROTO` = `True`

---

## 5. Private Demo Limitations
- **Render Free**: Spins down after 15 minutes of inactivity (30–60s+ cold start), 512 MB RAM, `GUNICORN_WORKERS=1`.
- **Neon Free**: Compute suspends after 5 minutes of inactivity; 0.5 GB storage cap.
- **Phase 1**: Local `signassist.db`, `model.pkl`, `labels.pkl`, and local datasets are **never** uploaded.
