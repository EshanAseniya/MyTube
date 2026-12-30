from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

_PICKER_LOCK = threading.Lock()

_TK_PICKER_SCRIPT = r"""
import sys
import tkinter as tk
from tkinter import filedialog

try:
    import ctypes
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

title = sys.argv[1] if len(sys.argv) > 1 else "Select Library Folder"
initial_dir = sys.argv[2] if len(sys.argv) > 2 else ""

root = tk.Tk()
root.withdraw()
try:
    root.attributes("-topmost", True)
except Exception:
    pass
root.lift()
root.focus_force()

kwargs = {"parent": root, "title": title, "mustexist": True}
if initial_dir:
    kwargs["initialdir"] = initial_dir

chosen = filedialog.askdirectory(**kwargs)
root.destroy()

if chosen:
    sys.stdout.buffer.write(chosen.encode("utf-8"))
"""

_PS_PICKER_SCRIPT = r"""
param([string]$Title, [string]$InitialDir)
Add-Type -AssemblyName System.Windows.Forms
$dlg = New-Object System.Windows.Forms.FolderBrowserDialog
$dlg.Description = $Title
$dlg.ShowNewFolderButton = $false
if ($InitialDir -and (Test-Path -LiteralPath $InitialDir -PathType Container)) {
    $dlg.SelectedPath = $InitialDir
}
$top = New-Object System.Windows.Forms.Form
$top.TopMost = $true
$top.StartPosition = 'CenterScreen'
$top.Width = 0
$top.Height = 0
$top.ShowInTaskbar = $false
$result = $dlg.ShowDialog($top)
$top.Dispose()
if ($result -eq [System.Windows.Forms.DialogResult]::OK -and $dlg.SelectedPath) {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    [Console]::Write($dlg.SelectedPath)
}
"""


class FolderPickerError(RuntimeError):
    """Raised when the native OS folder picker dialog cannot be launched."""


def _creation_flags() -> int:
    if sys.platform == "win32":
        return subprocess.CREATE_NO_WINDOW
    return 0


def _try_tkinter_picker(title: str, valid_initial_dir: str) -> str | None:
    proc = subprocess.run(
        [sys.executable, "-c", _TK_PICKER_SCRIPT, title, valid_initial_dir],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=_creation_flags(),
        timeout=300,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise FolderPickerError(err or f"tkinter exited with code {proc.returncode}")
    chosen = proc.stdout.decode("utf-8", errors="replace").strip()
    return os.path.normpath(chosen) if chosen else None


def _try_powershell_picker(title: str, valid_initial_dir: str) -> str | None:
    if sys.platform != "win32":
        raise FolderPickerError("PowerShell fallback is only available on Windows.")
    proc = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-STA",
            "-Command",
            _PS_PICKER_SCRIPT,
            title,
            valid_initial_dir,
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=_creation_flags(),
        timeout=300,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise FolderPickerError(err or f"PowerShell exited with code {proc.returncode}")
    chosen = proc.stdout.decode("utf-8", errors="replace").strip()
    return os.path.normpath(chosen) if chosen else None


def pick_folder_dialog(
    initial_dir: str | None = None,
    title: str = "Select Library Folder",
) -> str | None:
    valid_initial_dir = ""
    if initial_dir:
        cleaned = initial_dir.strip().strip('"')
        if cleaned and Path(cleaned).is_dir():
            valid_initial_dir = cleaned

    with _PICKER_LOCK:
        try:
            return _try_tkinter_picker(title, valid_initial_dir)
        except subprocess.TimeoutExpired as exc:
            raise FolderPickerError("Folder picker dialog timed out.") from exc
        except (OSError, FolderPickerError) as tk_exc:
            if sys.platform != "win32":
                raise FolderPickerError(
                    f"Unable to open native folder picker: {tk_exc}"
                ) from tk_exc
            try:
                return _try_powershell_picker(title, valid_initial_dir)
            except subprocess.TimeoutExpired as exc:
                raise FolderPickerError("Folder picker dialog timed out.") from exc
            except (OSError, FolderPickerError) as ps_exc:
                raise FolderPickerError(
                    f"Unable to open native folder picker: {tk_exc}; fallback failed: {ps_exc}"
                ) from ps_exc
