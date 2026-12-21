class UnsupportedMappingError(ValueError):
    """Raised when a desktop or backend action mapping cannot be losslessly translated."""


# Complete canonical table matching signassist/modules/gesture_mapper.py ACTIONS_CONFIG
# and backend/gestures/serializers.py GestureMappingSerializer.ACTION_TYPE_CHOICES.
_DESKTOP_TO_BACKEND_TYPE = {
    # Mouse
    ("Mouse", "Left Click"): "mouse_click",
    ("Mouse", "Right Click"): "mouse_click",
    ("Mouse", "Double Click"): "mouse_click",
    ("Mouse", "Drag"): "mouse_click",
    ("Mouse", "Scroll Up"): "mouse_click",
    ("Mouse", "Scroll Down"): "mouse_click",
    # Keyboard
    ("Keyboard", "Copy"): "keyboard_shortcut",
    ("Keyboard", "Paste"): "keyboard_shortcut",
    ("Keyboard", "Undo"): "keyboard_shortcut",
    ("Keyboard", "Redo"): "keyboard_shortcut",
    ("Keyboard", "Select All"): "keyboard_shortcut",
    ("Keyboard", "Alt Tab"): "keyboard_shortcut",
    # Browser
    ("Browser", "New Tab"): "keyboard_shortcut",
    ("Browser", "Close Tab"): "keyboard_shortcut",
    ("Browser", "Refresh"): "keyboard_shortcut",
    ("Browser", "Back"): "keyboard_shortcut",
    ("Browser", "Forward"): "keyboard_shortcut",
    # Applications
    ("Applications", "Chrome"): "launch_app",
    ("Applications", "VS Code"): "launch_app",
    ("Applications", "Calculator"): "launch_app",
    ("Applications", "Explorer"): "launch_app",
    ("Applications", "Spotify"): "launch_app",
    ("Applications", "Zoom"): "launch_app",
    ("Applications", "Teams"): "launch_app",
    ("Applications", "Discord"): "launch_app",
    ("Applications", "Custom EXE"): "launch_app",
    # System
    ("System", "Volume Up"): "volume_control",
    ("System", "Volume Down"): "volume_control",
    ("System", "Mute"): "volume_control",
    ("System", "Brightness Up"): "keyboard_shortcut",
    ("System", "Brightness Down"): "keyboard_shortcut",
    ("System", "Screenshot"): "keyboard_shortcut",
    ("System", "Lock Screen"): "keyboard_shortcut",
    ("System", "Sleep"): "keyboard_shortcut",
    # Media
    ("Media", "Play Pause"): "keyboard_shortcut",
    ("Media", "Next"): "keyboard_shortcut",
    ("Media", "Previous"): "keyboard_shortcut",
    # Cursor
    ("Cursor", "Toggle Pointer Mode"): "cursor_move",
}

_BACKEND_KEY_TO_DESKTOP = {
    (backend_type, f"{category}:{action_name}"): (category, action_name)
    for (category, action_name), backend_type in _DESKTOP_TO_BACKEND_TYPE.items()
}

MAX_BACKEND_PARAM_LEN = 500


def to_backend(category: str, action_name: str, action_param: str = "") -> dict:
    """
    Losslessly encodes a supported Phase 1 desktop mapping into the backend
    GestureMapping payload (action_type, action_param).
    Raises UnsupportedMappingError on unknown actions or oversized parameters.
    """
    cat = (category or "").strip()
    act = (action_name or "").strip()
    param = "" if action_param is None else str(action_param)

    key = (cat, act)
    if key not in _DESKTOP_TO_BACKEND_TYPE:
        raise UnsupportedMappingError(
            f"Unsupported desktop gesture mapping: category='{cat}', action_name='{act}'."
        )

    action_type = _DESKTOP_TO_BACKEND_TYPE[key]
    canonical_prefix = f"{cat}:{act}"
    if param:
        if "\n" in param or "\r" in param:
            raise UnsupportedMappingError("Mapping action_param must not contain newlines.")
        encoded_param = f"{canonical_prefix}|{param}"
    else:
        encoded_param = canonical_prefix

    if len(encoded_param) > MAX_BACKEND_PARAM_LEN:
        raise UnsupportedMappingError(
            f"Encoded action_param exceeds backend {MAX_BACKEND_PARAM_LEN}-char limit."
        )

    return {
        "action_type": action_type,
        "action_param": encoded_param,
    }


def to_desktop(action_type: str, action_param: str = "") -> tuple:
    """
    Losslessly decodes a backend GestureMapping (action_type, action_param) back
    to desktop (category, action_name, action_param).
    Raises UnsupportedMappingError for unsupported backend action types/params.
    """
    atype = (action_type or "").strip()
    raw_param = "" if action_param is None else str(action_param)

    if atype == "none" or not atype:
        raise UnsupportedMappingError(f"Unsupported backend action_type: '{atype}'.")

    if "|" in raw_param:
        canonical_prefix, user_param = raw_param.split("|", 1)
    else:
        canonical_prefix, user_param = raw_param, ""

    desktop_pair = _BACKEND_KEY_TO_DESKTOP.get((atype, canonical_prefix))
    if desktop_pair is None:
        raise UnsupportedMappingError(
            f"Unsupported backend mapping payload: action_type='{atype}', action_param='{raw_param}'."
        )

    category, action_name = desktop_pair
    return category, action_name, user_param
