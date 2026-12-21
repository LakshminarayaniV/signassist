# SignAssist Stage 5.4 — Public Website Deployment Guide

> **Preparation Scope**: This document specifies the exact Cloudflare Pages, DNS, HTTPS, CSP, session-security, SMTP, desktop-sync, and rollback architecture for SignAssist. Replace `yourdomain.example` with your real custom domain at deployment time. Never store secrets in `VITE_*` variables or frontend files.

---

## 1. Architecture & Cloudflare Pages Build Settings

- **Frontend CDN**: **Cloudflare Pages** serving `frontend/dist/` over HTTPS at `https://app.yourdomain.example`.
  - **Root directory**: `frontend`
  - **Build command**: `npm run build`
  - **Build output directory**: `dist`
  - **Node.js compatibility**: Node 20+
- **Backend API**: Stage 5.3 Ubuntu VPS (`Nginx + Certbot + Gunicorn + PostgreSQL SERIALIZABLE + process_outbox`) at `https://api.yourdomain.example`.
- **Estimated Monthly Cost**: **\$0/mo** for Cloudflare Pages + Cloudflare DNS/Free Plan + **~\$6–\$13/mo** total including VPS & domain (see [PRODUCTION_DEPLOYMENT_STAGE5_3.md](./PRODUCTION_DEPLOYMENT_STAGE5_3.md)).

### Build-Time Environment Variables (Public Only)
Configure these in **Cloudflare Pages → Settings → Environment variables**:
- `VITE_API_BASE_URL=https://api.yourdomain.example` *(enforced HTTPS in production builds)*
- `VITE_DESKTOP_DOWNLOAD_URL=` *(optional; leave empty until an official Windows installer release exists)*

---

## 2. Custom Domain, DNS & TLS Auto-Renewal

1. **Cloudflare DNS Records**:
   - `app.yourdomain.example`: `CNAME` → `<project>.pages.dev` (**Proxied**)
   - `api.yourdomain.example`: `A` (and `AAAA` if available) → VPS public IP
   - Root `@`: Redirect Rule → `https://app.yourdomain.example`
   - Transactional email (`SPF`, `DKIM`, `DMARC`) configured for the verified sender domain (`DEFAULT_FROM_EMAIL`).
2. **SSL/TLS Mode & Certbot Auto-Renewal**:
   - Cloudflare SSL/TLS mode: **Full (strict)**.
   - Cloudflare Pages provisions & renews edge certificates automatically for `app.yourdomain.example`.
   - `deploy/nginx/signassist.conf` exposes `/.well-known/acme-challenge/` over port 80 before the `301` HTTPS redirect so Certbot (`certbot --nginx -d api.yourdomain.example` + `certbot.timer`) renews TLS certificates automatically without downtime.

---

## 3. CORS, CSRF & Content Security Policy (CSP)

- **Backend Production Env**:
  - `FRONTEND_BASE_URL=https://app.yourdomain.example`
  - `CORS_ALLOWED_ORIGINS=https://app.yourdomain.example` (`CORS_ALLOW_ALL_ORIGINS=False`)
  - `CSRF_TRUSTED_ORIGINS=https://app.yourdomain.example,https://api.yourdomain.example`
  - `ALLOWED_HOSTS=api.yourdomain.example`
- **SPA Routing (`frontend/public/_redirects`)**:
  - `/*  /index.html  200` ensures direct visits and browser refreshes (`F5`) on `/register`, `/verify-email?token=...`, `/forgot-password`, `/reset-password?token=...`, `/get-started`, `/gestures`, `/devices`, and `/models` return `index.html` cleanly instead of 404.
- **Security Headers & CSP (`frontend/public/_headers`)**:
  - `script-src 'self'` (strict — zero `'unsafe-inline'`, zero `'unsafe-eval'`)
  - `style-src 'self' 'unsafe-inline'` (permits React inline `style={{...}}` attributes while loading external bundled CSS from `'self'`)
  - `connect-src 'self' https://api.yourdomain.example` *(update `api.yourdomain.example` to your actual API domain before deploying)*
  - `object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'`
  - `Cache-Control: no-cache` on `/index.html` and `max-age=31536000, immutable` on hashed `/assets/*`.

---

## 4. JWT Session Restoration & Browser Refresh Behavior

### Security Evaluation: In-Memory JWT vs. HttpOnly Cookies
- **Current Stage 5.4 Behavior (Retained Intentionally)**:
  - `frontend/src/services/tokenStore.js` stores `access` and `refresh` JWTs **strictly in JavaScript memory**. Zero credentials are stored in `localStorage`, `sessionStorage`, or non-HttpOnly cookies, eliminating XSS token exfiltration from browser storage.
  - Because `app.yourdomain.example` and `api.yourdomain.example` operate cleanly via `Authorization: Bearer <access>` headers, there is **no cookie-based CSRF attack surface** across origins.
  - While the tab stays open, expired access tokens are silently rotated via `POST /api/v1/auth/token/refresh/` (`ROTATE_REFRESH_TOKENS=True`, `BLACKLIST_AFTER_ROTATION=True`).
  - **Important User Behavior**: **Refreshing the browser (`F5`) or closing the tab clears in-memory JWTs and requires signing in again.**
- **Cookie-Based Restoration Requirements (If Implemented Later)**:
  - Enabling persistent sessions across page reloads would require issuing `HttpOnly; Secure; SameSite=Lax` (or `SameSite=None` if cross-site) refresh cookies, adding a dedicated CSRF token endpoint + `X-CSRFToken` enforcement on `/api/v1/auth/token/refresh/` and logout, and `CORS_ALLOW_CREDENTIALS = True` with `fetch(..., { credentials: "include" })`. Keeping in-memory tokens for Stage 5.4 preserves simpler cross-origin security without altering desktop or backend JWT contracts.

---

## 5. Desktop Synchronization Against Production Backend

- Windows desktop users open **SignAssist → Settings → Cloud Sync** and set the backend URL to `https://api.yourdomain.example`.
- `signassist/sync/api_client.py` (`validate_base_url`) rejects plain `http://` URLs for non-localhost hosts (`InsecureTransportError`), ensuring JWT login, device HMAC registration/signing, NPZ artifact uploads/downloads, and sync push/pull always run over HTTPS.

---

## 6. Monitoring, Error Handling & Rollback Policy

- **Health & Logs**: Poll `GET /api/v1/health/live/` (liveness) and `GET /api/v1/health/ready/` (DB `SERIALIZABLE` + shared cache + media storage) from uptime monitoring; review Gunicorn/Nginx journald logs and Cloudflare Pages analytics (no secrets or JWTs logged).
- **Application-Only Rollback (Default First Response)**:
  1. **Frontend**: Use Cloudflare Pages **Rollbacks** to immediately reactivate the previous tested static deployment (`< 30s`, `/index.html` is `no-cache`).
  2. **Backend**: Switch the VPS symlink/checkout to the previous release tag and restart `signassist-api` and `signassist-outbox`.
- **Database Restoration Policy**:
  - **Do NOT automatically restore an older PostgreSQL backup during an application rollback.** Restoring an older snapshot overwrites and destroys user registrations, email verifications, linked devices, and synced gestures created after that snapshot.
  - Database restoration (`deploy/scripts/restore_coordinated.py`) is strictly a **separate disaster-recovery procedure** used only after an explicit data-loss assessment or irreversible schema corruption.
