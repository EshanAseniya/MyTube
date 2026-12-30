from __future__ import annotations

import ctypes
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.config import APP_NAME  # noqa: E402
from scripts.launcher import launch  # noqa: E402


def _show_error(message: str) -> None:
    try:
        ctypes.windll.user32.MessageBoxW(0, message, f"{APP_NAME} Launcher", 0x10)
    except Exception:
        pass


def main() -> int:
    try:
        launch()
        return 0
    except Exception as exc:
        _show_error(str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
