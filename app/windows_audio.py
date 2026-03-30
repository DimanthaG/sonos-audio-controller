"""
Windows Core Audio helpers.

find_cable_device()         → (loopback_device_name, win_device_id) for VB-Audio CABLE
get_default_render_id()     → Windows device ID of the current default audio output
set_default_render(dev_id)  → switch the Windows default audio output device

Uses:
• pycaw      – enumerate audio endpoints and get device IDs
• IPolicyConfig (comtypes) – SetDefaultEndpoint (undocumented but stable since Vista)
"""

import ctypes
import logging
from ctypes.wintypes import LPWSTR
from typing import Optional

import comtypes
from comtypes import GUID, HRESULT, IUnknown, COMMETHOD
from ctypes.wintypes import LPCWSTR

logger = logging.getLogger(__name__)

# ── IPolicyConfig ─────────────────────────────────────────────────────────────

_CLSID_PolicyConfig = GUID("{870AF99C-171D-4F9E-AF0D-E63DF40C2BC9}")


class _IPolicyConfig(IUnknown):
    _iid_ = GUID("{F8679F50-850A-41CF-9C72-430F290290C8}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetMixFormat",
                  (["in"],  LPCWSTR), (["out"], ctypes.POINTER(ctypes.c_void_p))),
        COMMETHOD([], HRESULT, "GetDeviceFormat",
                  (["in"],  LPCWSTR), (["in"],  ctypes.c_bool),
                  (["out"], ctypes.POINTER(ctypes.c_void_p))),
        COMMETHOD([], HRESULT, "ResetDeviceFormat",
                  (["in"],  LPCWSTR)),
        COMMETHOD([], HRESULT, "SetDeviceFormat",
                  (["in"],  LPCWSTR),
                  (["in"],  ctypes.c_void_p), (["in"], ctypes.c_void_p)),
        COMMETHOD([], HRESULT, "GetProcessingPeriod",
                  (["in"],  LPCWSTR), (["in"],  ctypes.c_bool),
                  (["out"], ctypes.POINTER(ctypes.c_longlong)),
                  (["out"], ctypes.POINTER(ctypes.c_longlong))),
        COMMETHOD([], HRESULT, "SetProcessingPeriod",
                  (["in"],  LPCWSTR),
                  (["in"],  ctypes.POINTER(ctypes.c_longlong))),
        COMMETHOD([], HRESULT, "GetShareMode",
                  (["in"],  LPCWSTR), (["out"], ctypes.POINTER(ctypes.c_int))),
        COMMETHOD([], HRESULT, "SetShareMode",
                  (["in"],  LPCWSTR), (["in"],  ctypes.c_int)),
        COMMETHOD([], HRESULT, "GetPropertyValue",
                  (["in"],  LPCWSTR), (["in"],  ctypes.c_bool),
                  (["in"],  ctypes.c_void_p),
                  (["out"], ctypes.POINTER(ctypes.c_void_p))),
        COMMETHOD([], HRESULT, "SetPropertyValue",
                  (["in"],  LPCWSTR), (["in"],  ctypes.c_bool),
                  (["in"],  ctypes.c_void_p), (["in"], ctypes.c_void_p)),
        COMMETHOD([], HRESULT, "SetDefaultEndpoint",
                  (["in"],  LPCWSTR,       "pwstrDeviceId"),
                  (["in"],  ctypes.c_uint, "eRole")),
        COMMETHOD([], HRESULT, "SetEndpointVisibility",
                  (["in"],  LPCWSTR), (["in"], ctypes.c_bool)),
    ]


# ── Public API ────────────────────────────────────────────────────────────────

def get_default_render_id() -> str:
    """Return the Windows device ID of the current default audio output."""
    try:
        import warnings
        from pycaw.pycaw import AudioUtilities
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            default_dev = AudioUtilities.GetSpeakers()
        # pycaw wraps the IMMDevice in an AudioDevice object with .id
        dev_id: str = getattr(default_dev, "id", "") or ""
        return dev_id
    except Exception as exc:
        logger.warning("get_default_render_id failed: %s", exc)
        return ""


def set_default_render(device_id: str) -> bool:
    """
    Change the Windows default audio output (all 3 roles).
    Returns True on success.
    """
    if not device_id:
        return False
    try:
        # comtypes 1.4+ signature: CoCreateInstance(clsid, interface, clsctx, punkouter)
        policy = comtypes.CoCreateInstance(
            _CLSID_PolicyConfig,
            _IPolicyConfig,
            comtypes.CLSCTX_ALL,
        )
        for role in (0, 1, 2):   # eConsole, eMultimedia, eCommunications
            policy.SetDefaultEndpoint(device_id, role)
        logger.info("Default audio output changed to ID: %.40s…", device_id)
        return True
    except Exception as exc:
        logger.error("set_default_render failed: %s", exc)
        return False


def find_cable_device() -> tuple[Optional[str], Optional[str]]:
    """
    Return (loopback_pyaudio_name, win_device_id) for VB-Audio CABLE Input,
    or (None, None) if not installed.

    loopback_pyaudio_name: the name used in AudioSourceScanThread
                           e.g. "CABLE Input (VB-Audio Virtual Cable)"
    win_device_id:         the Windows IMMDevice ID used by SetDefaultEndpoint
    """
    try:
        from pycaw.pycaw import AudioUtilities
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for d in AudioUtilities.GetAllDevices():
                name = d.FriendlyName
                if name and "CABLE" in name and "Input" in name and d.id:
                    # Pyaudio loopback name has "[Loopback]" suffix stripped by AudioSourceScanThread
                    loopback_name = f"{name} [Loopback]"
                    logger.info("Found CABLE: %s  id=%.40s…", name, d.id)
                    return loopback_name, d.id
    except Exception as exc:
        logger.warning("find_cable_device failed: %s", exc)
    return None, None
