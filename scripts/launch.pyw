from __future__ import annotations

import argparse
import ctypes
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.config import APP_NAME, DEFAULT_HOST, DEFAULT_PORT  # noqa: E402
from scripts.launcher import launch  # noqa: E402


def _show_error(message: str) -> None:
    try:
        ctypes.windll.user32.MessageBoxW(0, message, f"{APP_NAME} Launcher", 0x10)
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-browser", action="store_true")
    args, _ = parser.parse_known_args(argv)
    try:
        launch(args.host, args.port, no_browser=args.no_browser)
        return 0
    except Exception as exc:
        if not args.no_browser:
            _show_error(str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
