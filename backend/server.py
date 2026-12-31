from __future__ import annotations

import argparse
import copy
import os
import sys
from pathlib import Path
from typing import Any

import uvicorn
from uvicorn.config import LOGGING_CONFIG

from backend.app import create_app
from backend.config import DEFAULT_HOST, DEFAULT_PORT, SERVER_PID_FILE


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


GRACEFUL_SHUTDOWN_TIMEOUT_SECONDS = 2


def _write_pid_file(pid_file: Path, pid: int) -> None:
    try:
        pid_file.parent.mkdir(parents=True, exist_ok=True)
        pid_file.write_text(str(pid), encoding="utf-8")
    except OSError:
        pass


def _remove_pid_file(pid_file: Path, pid: int) -> None:
    try:
        if pid_file.is_file() and pid_file.read_text(encoding="utf-8").strip() == str(pid):
            pid_file.unlink(missing_ok=True)
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the MyTube backend server.")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args(argv)

    _ensure_std_streams()

    pid = os.getpid()
    server_holder: list[uvicorn.Server] = []

    def request_shutdown() -> None:
        if server_holder:
            server_holder[0].should_exit = True

    def request_restart() -> None:
        from scripts.launcher import spawn_detached_restart

        spawn_detached_restart(
            args.host,
            args.port,
            old_pid=pid,
            no_browser=True,
        )

    _write_pid_file(SERVER_PID_FILE, pid)
    try:
        app = create_app(
            shutdown_callback=request_shutdown,
            restart_callback=request_restart,
        )
        config = uvicorn.Config(
            app,
            host=args.host,
            port=args.port,
            log_level="info",
            use_colors=False,
            log_config=build_log_config(),
            timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_TIMEOUT_SECONDS,
        )
        server = uvicorn.Server(config)
        server_holder.append(server)
        server.run()
    finally:
        _remove_pid_file(SERVER_PID_FILE, pid)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
