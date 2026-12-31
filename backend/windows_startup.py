from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from pathlib import Path

from backend.config import APP_NAME, ROOT_DIR

STARTUP_RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_VALUE_NAME = APP_NAME


class WindowsStartupError(RuntimeError):
    """Raised when registering or removing the Windows startup entry fails."""


def resolve_pythonw(
    root_dir: Path = ROOT_DIR,
    which_fn: Callable[[str], str | None] = shutil.which,
) -> Path:
    venv_pythonw = root_dir / ".venv" / "Scripts" / "pythonw.exe"
    if venv_pythonw.is_file():
        return venv_pythonw

    pyw = which_fn("pyw.exe")
    if pyw:
        return Path(pyw)

    venv_python = root_dir / ".venv" / "Scripts" / "python.exe"
    if venv_python.is_file():
        return venv_python

    raise WindowsStartupError(
        f"Could not find pythonw.exe under {root_dir / '.venv'} or pyw.exe on PATH."
    )


def build_startup_command(
    root_dir: Path = ROOT_DIR,
    which_fn: Callable[[str], str | None] = shutil.which,
    app_exe: str | Path | None = None,
) -> str:
    resolved_app_exe = (
        str(app_exe).strip()
        if app_exe is not None
        else os.environ.get("MYTUBE_APP_EXE", "").strip()
    )
    if resolved_app_exe:
        exe_path = Path(resolved_app_exe)
        if not exe_path.is_file():
            raise WindowsStartupError(f"App executable not found: {exe_path}")
        return f'"{exe_path}" --minimized'

    pythonw = resolve_pythonw(root_dir, which_fn=which_fn)
    launcher_pyw = root_dir / "scripts" / "launch.pyw"
    if not launcher_pyw.is_file():
        raise WindowsStartupError(f"Launcher script not found: {launcher_pyw}")
    return f'"{pythonw}" "{launcher_pyw}" --no-browser'


def set_windows_startup_enabled(
    enabled: bool,
    *,
    root_dir: Path = ROOT_DIR,
    key_path: str = STARTUP_RUN_KEY_PATH,
    value_name: str = STARTUP_VALUE_NAME,
) -> None:
    """Register or remove the per-user Windows Startup (HKCU Run) entry for MyTube."""
    if os.name != "nt":
        if enabled:
            raise WindowsStartupError(
                "Windows startup registration is only supported on Windows."
            )
        return

    try:
        import winreg
    except ImportError as exc:
        if enabled:
            raise WindowsStartupError("Windows registry module is unavailable.") from exc
        return

    command = build_startup_command(root_dir) if enabled else None

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            key_path,
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            if enabled:
                assert command is not None
                winreg.SetValueEx(key, value_name, 0, winreg.REG_SZ, command)
            else:
                try:
                    winreg.DeleteValue(key, value_name)
                except FileNotFoundError:
                    pass
    except OSError as exc:
        raise WindowsStartupError(
            f"Failed to update Windows startup entry: {exc}"
        ) from exc
