# SignAssist Stage 5.5 — Windows Installer & Packaging Guide

> **Preparation Scope**: No installer has been built or published yet, and no external tools were installed automatically. Both `pyinstaller` and Inno Setup 6 (`ISCC.exe`) are currently absent on this build host.

---

## 1. Installed Environment Audit

- **Entry point**: `signassist/main.py` (`SignAssistApp(ctk.CTk)`).
- **Python**: `3.11.0`
- **Runtime packages installed**:
  - `mediapipe 0.10.9`
  - `opencv-python 4.8.1.78`
  - `customtkinter 5.2.1`
  - `scikit-learn 1.4.2`
  - `numpy 1.26.4`
  - `pyautogui 0.9.54`
  - `requests 2.32.5`
- **Not yet installed**:
  - `Pillow` (optional/recommended for CustomTkinter image rendering)
  - `pyinstaller` (required to freeze `SignAssist.exe`)
  - Inno Setup 6 (`ISCC.exe`, required to compile `SignAssist-Setup-<version>.exe`)
  - `keyring` (optional; `signassist/sync/keystore.py` uses Windows Credential Manager + DPAPI natively)

---

## 2. Path Safety & Legacy Database Import

`signassist/app_paths.py` separates development mode from packaged mode:
- **Dev/source mode** (`sys.frozen` is False): retains existing repo-relative paths (`database/signassist.db`, `models`, `screenshots`), preserving Phase 1 files untouched.
- **Packaged mode** (`sys.frozen` is True): stores all mutable user data under `%LOCALAPPDATA%\SignAssist\`:
  - `database\signassist.db`
  - `models\user_<id>\`
  - `screenshots\`
  - `logs\`
  - `keystore\` (DPAPI fallback store)

On first launch in packaged mode, `DatabaseManager` calls `import_legacy_database_safely(...)`:
1. Never overwrites an existing destination database.
2. Opens any legacy database **read-only** (`?mode=ro`) and leaves the original file untouched.
3. Creates a verified timestamped backup using SQLite's online `backup()` API.
4. Stages into a temp file, verifies `PRAGMA integrity_check == "ok"`, exact row counts across every table (including the 200 orphan samples and 4 orphan mappings), and SHA-256 hash match before atomic `os.replace()`.

---

## 3. Build Instructions (When Ready on Windows Build Machine)

1. Install build dependencies:
   ```powershell
   pip install -r signassist/packaging/requirements-build.txt
   ```
2. Install **Inno Setup 6** manually from the official distribution (`https://jrsoftware.org/isdl.php`).
3. Run the repeatable build script:
   ```powershell
   .\signassist\packaging\build_installer.ps1 -Version "1.0.0"
   ```
   This produces:
   - `signassist/dist/SignAssist/SignAssist.exe` (`--onedir`, `--noconsole`, no `.db`/`.pkl`/`.env` files)
   - `signassist/packaging/dist_installer/SignAssist-Setup-1.0.0.exe`
   - `signassist/packaging/dist_installer/SignAssist-Setup-1.0.0.exe.sha256`

---

## 4. Code Signing, SmartScreen & Release Strategy

- **Unsigned beta**: Triggers Windows SmartScreen ("Unknown publisher"). Always publish the `.sha256` checksum alongside the installer.
- **Signed release costs**:
  - OV Code Signing (cloud HSM): ~\$180–\$350/yr
  - EV Code Signing: ~\$350–\$550/yr
  - Azure Trusted Signing (if eligible): ~\$9.99/mo
- **Distribution**: Upload versioned releases to **GitHub Releases** or **Cloudflare R2**, then set `VITE_DESKTOP_DOWNLOAD_URL` on Cloudflare Pages to activate the download button on `/get-started`.

---

## 5. Frozen Executable Test Checklist (To Run After Building `.exe`)

- [ ] Clean Windows launch initializes `%LOCALAPPDATA%\SignAssist\database\signassist.db` with zero errors.
- [ ] MediaPipe hand-landmark `.tflite` and `.binarypb` graphs load cleanly.
- [ ] Graceful no-camera message when no webcam is attached; normal landmark capture when attached.
- [ ] CustomTkinter dark theme, fonts, and layouts render properly.
- [ ] Local KNN training, offline prediction, and Windows OS actions work offline.
- [ ] Legacy DB upgrade/import preserves all tables, 200 orphan samples, 4 orphan mappings, models, logs, settings, and training history.
- [ ] Cloud login and HTTPS sync work against production/staging API.
- [ ] Uninstall removes `%LOCALAPPDATA%\Programs\SignAssist\` while preserving `%LOCALAPPDATA%\SignAssist\`.
