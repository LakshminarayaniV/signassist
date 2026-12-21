# SignAssist User Guide

## 1. What SignAssist Does
SignAssist is an assistive and productivity hand-gesture automation suite built around an offline-first Windows desktop application and a SignAssist Cloud web companion dashboard:
- **Windows Desktop App**: Extracts real-time hand landmarks locally from your webcam, trains a personal K-Nearest Neighbors (KNN) classifier, and executes mapped OS actions (mouse clicks, pointer movement, keyboard shortcuts, media/volume controls, browser navigation, and app launches) with zero cloud latency during recognition.
- **Cloud Sync & Companion Web Dashboard**: Keeps your registered gestures, compatible training samples, gesture-to-action mappings, linked devices, and validated KNN models synchronized across multiple Windows devices.

---

## 2. Installing & Launching the Windows Application
1. Ensure **Python 3.11** (64-bit) is installed with dependencies (`customtkinter`, `opencv-python`, `mediapipe`, `scikit-learn`, `numpy`, `pillow`, `pyautogui`, `requests`, `keyring`).
2. From the repository root, launch the canonical application entrypoint:
   ```powershell
   python signassist\main.py
   ```
   *(Note: `signassist\app.py` is deprecated and forwards automatically to `main.py`.)*

---

## 3. Creating & Using Your Account
### Local Desktop Account
- On the desktop **Login** screen, select **Register** to create a local desktop profile, then sign in on the **Login** tab.
- Local desktop passwords are stored with salted `PBKDF2-HMAC-SHA256`; legacy Phase 1 accounts upgrade transparently upon valid sign-in.

### Cloud Account (Current Provisioning & Future Public Signup)
- Cloud accounts are currently provisioned administratively by your SignAssist environment administrator.
- **When public cloud registration opens in a future release**, you will be able to select **Sign Up** / **Create Cloud Account** on the web portal, verify your email address, and link that same email inside the desktop app.

---

## 4. Registering Gestures & Capturing Samples
1. Sign in to the desktop application and open **Register Gesture** from the sidebar.
2. Enter a clear **Gesture Name** (for example, `Open Palm` or `Pinch`), select **Single** or **Double** hand tracking, and choose the **Target Samples** count with the slider.
3. Click **Start Capture**, hold the gesture steadily in view of your webcam until capture completes, and save. Capture frame dimensions are recorded automatically for lossless synchronization.

---

## 5. Training Your Gesture Model
1. Open **KNN Training** from the sidebar.
2. Choose your **K-Neighbors** value (`3`, `5`, `7`, or `9`; ensure at least `5` total samples across `2` or more gestures exist).
3. Click **Train KNN Model Now**.
4. Review the reported **Accuracy**, **Training Time**, and **Confusion Matrix**. Once trained, your user-isolated model activates immediately for live recognition and is queued for cloud upload if cloud sync is linked.

---

## 6. Configuring Gesture-to-Action Mappings
You can configure mappings either in the desktop app or the React web companion:
- **Desktop (`Action Mapping`)**: Choose a registered gesture, pick a category (`Mouse`, `Keyboard`, `Browser`, `Applications`, `System`, `Media`, or `Cursor`), select an action, and click **Save Mapping**.
- **Web Dashboard (`Gestures & Mappings`)**: Select a gesture, choose the supported backend action type and parameter (e.g., `keyboard_shortcut` with `ctrl+c`, or `volume_control` with `volume_up`), and set **Active**. Only one active mapping is allowed per gesture at a time.

---

## 7. Synchronizing Desktop & Web Accounts
1. Open **Settings → Cloud Sync & Device Security** in the desktop app.
2. Enter your backend URL (`https://...`), cloud email, password, and an optional device name, then click **Connect Cloud**.
3. Use **Sync Now** anytime (or allow automatic background sync) to push/pull gestures, mappings, compatible v2 samples, and validated model artifacts.
4. Sign in to the **SignAssist Cloud Web Dashboard** with the same cloud email and password to:
   - Update your display name on **Overview**.
   - Create, edit, inspect sample metadata, or delete gestures and mappings on **Gestures & Mappings**.
   - Monitor connected devices, rename them, or confirm **Revoke** on **Devices** if a computer is lost or retired.
   - Click **Validate** and **Activate** on **Models** to promote a trained model across your linked devices.

> **Security Note**: Web dashboard tokens stay only in browser memory and clear when you sign out or close the tab. Desktop device secrets are protected by Windows Credential Manager / DPAPI.

---

## 8. Troubleshooting Common Problems
- **Webcam does not open**: Verify another app (Zoom, Teams, Camera) is not locking the camera and check the selected Camera ID in **Settings**.
- **Gestures predict as `Unknown`**: Re-capture samples under consistent lighting, retrain the KNN model, or tune confidence/distance thresholds in **Settings**.
- **Cloud status shows `Offline`**: Desktop recognition continues working offline; changes queue in your local outbox and sync automatically when internet connectivity returns.
- **Cloud status shows `Sign-in expired` or `Device revoked`**: Open **Settings → Cloud Sync**, reconnect with your cloud password (or **Unlink** and re-link) to register a fresh device key.
- **Action mapping conflict when saving on the web**: Deactivate the existing active mapping for that gesture first before activating a replacement.
