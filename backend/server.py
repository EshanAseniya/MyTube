from __future__ import annotations

import argparse
import copy
import os
import sys
from typing import Any

import uvicorn
from uvicorn.config import LOGGING_CONFIG

from backend.app import create_app
from backend.config import DEFAULT_HOST, DEFAULT_PORT


def _ensure_std_streams() -> None:
    """Avoid uvicorn formatter crashes when started under pythonw.exe."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


LOG_DATEFMT = "%Y-%m-%d %H:%M:%S"


def build_log_config() -> dict[str, Any]:
    """Return a copy of Uvicorn's logging config with timestamps on all lines."""
    log_config = copy.deepcopy(LOGGING_CONFIG)
    log_config["formatters"]["default"].update(
        {
            "fmt": "%(asctime)s %(levelprefix)s %(message)s",
            "datefmt": LOG_DATEFMT,
            "use_colors": False,
        }
    )
    log_config["formatters"]["access"].update(
        {
            "fmt": '%(asctime)s %(levelprefix)s %(client_addr)s - "%(request_line)s" %(status_code)s',
            "datefmt": LOG_DATEFMT,
            "use_colors": False,
        }
    )
    return log_config


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the MyTube backend server.")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args(argv)

    _ensure_std_streams()

    server_holder: list[uvicorn.Server] = []

    def request_shutdown() -> None:
        if server_holder:
            server_holder[0].should_exit = True

    app = create_app(shutdown_callback=request_shutdown)
    config = uvicorn.Config(
        app,
        host=args.host,
        port=args.port,
        log_level="info",
        use_colors=False,
        log_config=build_log_config(),
    )
    server = uvicorn.Server(config)
    server_holder.append(server)
    server.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
