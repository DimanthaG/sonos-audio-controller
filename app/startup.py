"""Windows Registry helpers for run-at-startup."""

import logging
import pathlib
import sys
import winreg

logger = logging.getLogger(__name__)

APP_NAME = "SonosStream"
_STARTUP_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _build_command() -> str:
    """
    Prefer launching via SonosStream.vbs (no console, self-contained).
    Falls back to pythonw.exe + script path when the VBS isn't present
    (e.g. running from source without running install.bat first).
    """
    app_dir = pathlib.Path(sys.argv[0]).resolve().parent
    vbs = app_dir / "SonosStream.vbs"
    if vbs.exists():
        return f'wscript.exe "{vbs}"'

    # Fallback: use pythonw.exe (no console window)
    exe = pathlib.Path(sys.executable)
    if exe.name.lower() == "python.exe":
        exe = exe.with_name("pythonw.exe")
    script = pathlib.Path(sys.argv[0]).resolve()
    return f'"{exe}" "{script}"'


def add_to_startup() -> bool:
    """Register the app in HKCU Run so it launches on Windows login."""
    try:
        value = _build_command()
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            _STARTUP_KEY,
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, value)
        logger.info("Added to startup: %s", value)
        return True
    except OSError as exc:
        logger.error("add_to_startup failed: %s", exc)
        return False


def remove_from_startup() -> bool:
    """Remove the app from HKCU Run."""
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            _STARTUP_KEY,
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            winreg.DeleteValue(key, APP_NAME)
        logger.info("Removed from startup.")
        return True
    except FileNotFoundError:
        return True  # already absent – that's fine
    except OSError as exc:
        logger.error("remove_from_startup failed: %s", exc)
        return False


def is_in_startup() -> bool:
    """Return True if the app is currently registered in HKCU Run."""
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            _STARTUP_KEY,
            0,
            winreg.KEY_READ,
        ) as key:
            winreg.QueryValueEx(key, APP_NAME)
            return True
    except FileNotFoundError:
        return False
    except OSError:
        return False
