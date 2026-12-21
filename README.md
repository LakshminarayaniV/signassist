# SignAssist

**SignAssist** is a free, offline-first hand-gesture recognition and desktop automation platform with optional cloud synchronization and a web dashboard.

## Architecture
- **Desktop Application (`signassist/`)**: Python 3.11, CustomTkinter, OpenCV, MediaPipe hand tracking, scikit-learn KNN classifier, and local SQLite storage. Works fully offline; supports optional cloud sync via JWT + HMAC device authentication and secure NPZ model transfer (`allow_pickle=False`).
- **Backend API (`backend/`)**: Django REST Framework, PostgreSQL (`SERIALIZABLE` transaction isolation), JWT (`SimpleJWT` with token rotation & blacklisting), HMAC device authentication, public registration with email verification & password reset (Brevo HTTPS API), and PostgreSQL `BinaryField` model storage (`MEDIA_STORAGE_MODE=db`).
- **Web Dashboard (`frontend/`)**: React 18 + Vite SPA for account management, gesture/mapping management, device revocation, and model artifact management.
- **Windows Installer (`signassist/packaging/`)**: PyInstaller + Inno Setup 6 (`SignAssist-Setup-1.0.0.exe`).

## Prerequisites
- **Desktop**: Python 3.11 (Windows 10/11), webcam for live gesture capture.
- **Backend**: Python 3.11+, PostgreSQL 16+.
- **Frontend**: Node.js 18+ and `npm`.

## Local Setup
1. **Desktop**:
   ```powershell
   cd signassist
   pip install -r requirements.txt
   python main.py
   ```
2. **Backend**:
   ```powershell
   cd backend
   cp .env.example .env   # configure DB_* and SECRET_KEY
   pip install -r requirements.txt
   python manage.py migrate
   python manage.py runserver
   ```
3. **Frontend**:
   ```powershell
   cd frontend
   npm install
   npm run dev
   ```

## Deployment Overview (₹0 Free-Tier Private Demo)
- **Backend**: Render Free Web Service (`GUNICORN_WORKERS=1`, `GUNICORN_THREADS=2`, `MEDIA_STORAGE_MODE=db`, `CACHE_BACKEND=db`).
- **Database**: Neon Free PostgreSQL (Direct Connection).
- **Email**: Brevo Free HTTPS API v3.
- **Frontend**: Cloudflare Pages.
- **Desktop Installer**: GitHub Releases.

See [PHASE_6_3_PRIVATE_DEMO_SETUP.md](backend/docs/PHASE_6_3_PRIVATE_DEMO_SETUP.md) for the full deployment checklist.
