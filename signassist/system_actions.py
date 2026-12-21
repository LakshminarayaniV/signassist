"""
system_actions.py

This file was imported by app.py (`from system_actions import SystemActionExecutor`)
but was missing from the uploaded project, so none of the mapped actions
(mouse clicks, keyboard shortcuts, app launches, system controls, media keys)
could have actually worked. This is a complete implementation.
"""

import os
import time
import platform
import subprocess
from datetime import datetime

import pyautogui

if __package__:
    from .app_paths import get_screenshots_dir
else:
    from app_paths import get_screenshots_dir

pyautogui.PAUSE = 0.05  # small delay between discrete pyautogui calls for reliability


class SystemActionExecutor:
    """
    Executes mapped gesture actions against the OS: mouse, keyboard, browser
    shortcuts, application launching, system controls, and media keys.
    A cooldown prevents the same action firing on every frame; the primary
    multi-frame debounce logic lives in RealTimeGesturePredictor, this is a
    secondary safety net.
    """

    def __init__(self, screenshot_dir=None):
        self.cooldown = 1.0
        self.last_exec_time = 0.0
        self.os_name = platform.system()  # 'Windows', 'Darwin', 'Linux'
        self.screenshot_dir = screenshot_dir if screenshot_dir is not None else get_screenshots_dir()
        os.makedirs(self.screenshot_dir, exist_ok=True)

        # Best-effort application launch commands per OS
        self._app_commands = {
            "Windows": {
                "Chrome": "start chrome",
                "VS Code": "code",
                "Calculator": "calc",
                "Explorer": "explorer",
                "Spotify": "start spotify",
                "Zoom": "start zoom",
                "Teams": "start teams",
                "Discord": "start discord",
            },
            "Darwin": {
                "Chrome": "open -a \"Google Chrome\"",
                "VS Code": "open -a \"Visual Studio Code\"",
                "Calculator": "open -a Calculator",
                "Explorer": "open .",
                "Spotify": "open -a Spotify",
                "Zoom": "open -a zoom.us",
                "Teams": "open -a \"Microsoft Teams\"",
                "Discord": "open -a Discord",
            },
            "Linux": {
                "Chrome": "google-chrome",
                "VS Code": "code",
                "Calculator": "gnome-calculator",
                "Explorer": "xdg-open .",
                "Spotify": "spotify",
                "Zoom": "zoom",
                "Teams": "teams",
                "Discord": "discord",
            },
        }

    # --- Public API ---
    def set_cooldown(self, seconds):
        self.cooldown = max(0.0, float(seconds))

    def execute(self, category, action_name, param=""):
        """Returns True if an action was actually executed."""
        now = time.time()
        if now - self.last_exec_time < self.cooldown:
            return False

        try:
            handled = self._dispatch(category, action_name, param)
        except Exception as e:
            print(f"[SystemActionExecutor] Error executing {category} -> {action_name}: {e}")
            handled = False

        if handled:
            self.last_exec_time = now
        return handled

    # --- Dispatch ---
    def _dispatch(self, category, action_name, param):
        if category == "Mouse":
            return self._mouse_action(action_name)
        elif category == "Keyboard":
            return self._keyboard_action(action_name)
        elif category == "Browser":
            return self._browser_action(action_name)
        elif category == "Applications":
            return self._launch_app(action_name, param)
        elif category == "System":
            return self._system_action(action_name)
        elif category == "Media":
            return self._media_action(action_name)
        elif category == "Cursor":
            # Pointer mode toggling is handled directly by RealTimeGesturePredictor;
            # nothing to execute here, but we report "handled" so it isn't logged
            # as a failed action.
            return True
        return False

    # --- Mouse ---
    def _mouse_action(self, action_name):
        actions = {
            "Left Click": lambda: pyautogui.click(),
            "Right Click": lambda: pyautogui.click(button="right"),
            "Double Click": lambda: pyautogui.doubleClick(),
            "Drag": self._drag,
            "Scroll Up": lambda: pyautogui.scroll(300),
            "Scroll Down": lambda: pyautogui.scroll(-300),
        }
        fn = actions.get(action_name)
        if fn is None:
            return False
        fn()
        return True

    def _drag(self):
        x, y = pyautogui.position()
        pyautogui.dragTo(x + 60, y, duration=0.3)

    # --- Keyboard ---
    def _keyboard_action(self, action_name):
        actions = {
            "Copy": lambda: pyautogui.hotkey("ctrl", "c"),
            "Paste": lambda: pyautogui.hotkey("ctrl", "v"),
            "Undo": lambda: pyautogui.hotkey("ctrl", "z"),
            "Redo": lambda: pyautogui.hotkey("ctrl", "y"),
            "Select All": lambda: pyautogui.hotkey("ctrl", "a"),
            "Alt Tab": lambda: pyautogui.hotkey("alt", "tab"),
        }
        fn = actions.get(action_name)
        if fn is None:
            return False
        fn()
        return True

    # --- Browser (assumes browser window is focused) ---
    def _browser_action(self, action_name):
        actions = {
            "New Tab": lambda: pyautogui.hotkey("ctrl", "t"),
            "Close Tab": lambda: pyautogui.hotkey("ctrl", "w"),
            "Refresh": lambda: pyautogui.hotkey("ctrl", "r"),
            "Back": lambda: pyautogui.hotkey("alt", "left"),
            "Forward": lambda: pyautogui.hotkey("alt", "right"),
        }
        fn = actions.get(action_name)
        if fn is None:
            return False
        fn()
        return True

    # --- Applications ---
    def _launch_app(self, action_name, param):
        if action_name == "Custom EXE":
            if param and os.path.exists(param):
                subprocess.Popen([param])
                return True
            print("[SystemActionExecutor] Custom EXE path missing or invalid.")
            return False

        cmd = self._app_commands.get(self.os_name, {}).get(action_name)
        if not cmd:
            print(f"[SystemActionExecutor] No launch command known for '{action_name}' on {self.os_name}.")
            return False
        try:
            if self.os_name == "Windows":
                os.system(cmd)
            else:
                subprocess.Popen(cmd, shell=True)
            return True
        except Exception as e:
            print(f"[SystemActionExecutor] Failed to launch {action_name}: {e}")
            return False

    # --- System controls ---
    def _system_action(self, action_name):
        if action_name == "Volume Up":
            pyautogui.press("volumeup")
            return True
        if action_name == "Volume Down":
            pyautogui.press("volumedown")
            return True
        if action_name == "Mute":
            pyautogui.press("volumemute")
            return True
        if action_name == "Brightness Up":
            return self._change_brightness(10)
        if action_name == "Brightness Down":
            return self._change_brightness(-10)
        if action_name == "Screenshot":
            return self._take_screenshot()
        if action_name == "Lock Screen":
            return self._lock_screen()
        if action_name == "Sleep":
            return self._sleep_system()
        return False

    def _change_brightness(self, delta):
        try:
            import screen_brightness_control as sbc
            current = sbc.get_brightness(display=0)[0]
            sbc.set_brightness(max(0, min(100, current + delta)))
            return True
        except Exception:
            print("[SystemActionExecutor] Brightness control requires the "
                  "'screen-brightness-control' package (pip install screen-brightness-control).")
            return False

    def _take_screenshot(self):
        filename = os.path.join(
            self.screenshot_dir, f"screenshot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        )
        img = pyautogui.screenshot()
        img.save(filename)
        return True

    def _lock_screen(self):
        try:
            if self.os_name == "Windows":
                import ctypes
                ctypes.windll.user32.LockWorkStation()
            elif self.os_name == "Darwin":
                subprocess.Popen(["osascript", "-e",
                                   'tell application "System Events" to keystroke "q" using {control down, command down}'])
            else:
                subprocess.Popen(["xdg-screensaver", "lock"])
            return True
        except Exception as e:
            print(f"[SystemActionExecutor] Lock screen failed: {e}")
            return False

    def _sleep_system(self):
        try:
            if self.os_name == "Windows":
                import ctypes
                ctypes.windll.powrprof.SetSuspendState(0, 1, 0)
            elif self.os_name == "Darwin":
                subprocess.Popen(["pmset", "sleepnow"])
            else:
                subprocess.Popen(["systemctl", "suspend"])
            return True
        except Exception as e:
            print(f"[SystemActionExecutor] Sleep failed: {e}")
            return False

    # --- Media keys ---
    def _media_action(self, action_name):
        keys = {
            "Play Pause": "playpause",
            "Next": "nexttrack",
            "Previous": "prevtrack",
        }
        key = keys.get(action_name)
        if key is None:
            return False
        pyautogui.press(key)
        return True
