# SignAssist - Fixed & Extended

## What was broken

1. **`system_actions.py` was missing entirely.** `app.py` imports
   `from system_actions import SystemActionExecutor`, but this file wasn't in
   your upload, so no mapped action (mouse, keyboard, browser, apps, system,
   media) could ever have actually run. It's now fully implemented with
   `pyautogui`/OS-level calls for every category in `gesture_mapper.py`.

2. **The "only single frame → action fires" bug.** `RealTimeGesturePredictor`
   had a 5-frame stability window to *confirm* a gesture, but once confirmed,
   it re-executed the mapped action on **every subsequent frame** the gesture
   stayed stable - e.g. holding a "click" gesture for one second would fire
   dozens of clicks. Fixed with a proper cooldown: an action only re-fires if
   the gesture changed, or the cooldown period has elapsed.

3. **Frame count was hardcoded.** The number of frames required to confirm a
   gesture was a fixed `5`, not adjustable. It's now a live setting
   (`Settings -> Gesture Stability Frames`, 3-15) wired through
   `predictor.set_window_size()`, and it's applied immediately on login (it
   used to only apply after visiting the Settings page).

## What's new

### Real OS cursor / mouse pointer control
- `cursor_controller.py` (new file) maps your index-fingertip position to the
  actual screen cursor, with smoothing so it doesn't jitter.
- **Pinch** (thumb + index finger) = left click / drag-and-drop.
- **Pinch** (thumb + middle finger) = right click.
- Toggle it on/off two ways:
  - The **"Enable Pointer Control" button** on the Dashboard.
  - A **trained gesture** mapped under the new **"Cursor" category ->
    "Toggle Pointer Mode"** in Action Mapping, so it's fully hands-free.
- While pointer mode is active, other discrete gesture actions (clicks,
  hotkeys, app launches) are paused so hand movement toward the "turn off"
  gesture can't accidentally fire something else.
- Tunable in Settings: pointer smoothing (1-10) and pinch-click sensitivity.
- Your existing `Emergency_Stop` / `Exit_App` gestures still work as a
  safety kill-switch even while pointer mode is on.

## Setup

```bash
pip install -r requirements.txt
python main.py
```

`screen-brightness-control` is optional and only needed for the
Brightness Up/Down system actions.

## Notes on remaining OS-specific behavior
- App launching (`Chrome`, `VS Code`, etc.) uses best-effort OS commands per
  platform (Windows/macOS/Linux). If an app isn't on your system PATH,
  install it or add its path via the "Custom EXE" action.
- Lock/Sleep/Brightness use OS-native calls where possible; some require
  elevated permissions or extra packages depending on your OS.
