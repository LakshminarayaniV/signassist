"""
DEPRECATED ENTRYPOINT (SignAssist Phase 1 legacy launcher).

Use `main.py` instead (`python signassist/main.py`).
This module is preserved only as a safe forwarding shim so older scripts or
shortcuts still launch the Stage 3/4 multi-user isolated `SignAssistApp` with
cloud synchronization (`SyncCoordinator`) instead of unisolated legacy code.
"""

import warnings

DEPRECATION_MESSAGE = (
    "signassist/app.py is deprecated and will be removed in a future release; "
    "use signassist/main.py instead. Forwarding to main.SignAssistApp."
)

warnings.warn(DEPRECATION_MESSAGE, DeprecationWarning, stacklevel=2)

if __package__:
    from .main import SignAssistApp as _CanonicalSignAssistApp
else:
    from main import SignAssistApp as _CanonicalSignAssistApp


class SignAssistApp(_CanonicalSignAssistApp):
    """Deprecated alias that emits DeprecationWarning and delegates to main.SignAssistApp."""

    def __init__(self, *args, **kwargs):
        warnings.warn(DEPRECATION_MESSAGE, DeprecationWarning, stacklevel=2)
        super().__init__(*args, **kwargs)


def run_deprecated_entrypoint():
    print(f"[DEPRECATION WARNING] {DEPRECATION_MESSAGE}")
    app = SignAssistApp()
    app.mainloop()


if __name__ == "__main__":
    run_deprecated_entrypoint()
