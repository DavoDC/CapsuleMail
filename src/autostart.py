"""Keep CapsuleMail running: start at logon, and a 5 minute check that restarts it (Windows)."""

import subprocess
import sys
from pathlib import Path

NAME = "CapsuleMail"
TASK = "CapsuleMail-watchdog"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def command(flag: str) -> str:
    python = Path(sys.executable).with_name("pythonw.exe")
    return f'"{python}" "{Path(__file__).with_name("web.py")}" {flag}'


def _key(access):
    import winreg
    return winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, access)


def enabled() -> bool:
    try:
        import winreg
        with _key(winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, NAME)
        return True
    except (ImportError, OSError):
        return False


def enable() -> None:
    import winreg
    with _key(winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, command("--launch --no-browser"))
    subprocess.run(["schtasks", "/create", "/f", "/tn", TASK, "/sc", "minute", "/mo", "5",  # window-ok
                    "/tr", command("--ensure")], check=True, capture_output=True, creationflags=NO_WINDOW)


def disable() -> None:
    import winreg
    if enabled():
        with _key(winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, NAME)
    subprocess.run(["schtasks", "/delete", "/f", "/tn", TASK],  # window-ok
                   capture_output=True, creationflags=NO_WINDOW)
