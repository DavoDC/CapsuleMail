"""Fixed tray identity (Windows NIF_GUID).

Windows 11 keys a tray icon by its exe path, so every pythonw app would share one slot.
apply_guid gives this icon its own GUID. It logs and returns False on failure, never raises.
"""

import ctypes
import sys
import uuid

NIF_GUID = 0x00000020
TRAY_GUID = "3f0c9a52-6d1e-4b7a-9c43-1a8e5d2b7f60"


def apply_guid(icon, guid_text, log=print):
    try:
        if sys.platform != "win32":
            return False
        from pystray._util import win32
        raw = uuid.UUID(guid_text).bytes_le
        value = win32.NOTIFYICONDATAW.GUID(
            Data1=int.from_bytes(raw[0:4], "little"), Data2=int.from_bytes(raw[4:6], "little"),
            Data3=int.from_bytes(raw[6:8], "little"), Data4=(ctypes.c_ubyte * 8)(*raw[8:16]))
        original = icon._message

        def _message(code, flags, **kwargs):
            kwargs["guidItem"] = value
            return original(code, flags | NIF_GUID, **kwargs)

        icon._message = _message
        return True
    except Exception as error:  # noqa: BLE001 - identity is cosmetic
        log(f"tray identity not set: {error}")
        return False
