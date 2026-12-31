from __future__ import annotations

import argparse
import copy
import json
import os
import socket
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import uvicorn
from uvicorn.config import LOGGING_CONFIG

from backend.app import create_app
from backend.config import (
    APP_VERSION,
    DEFAULT_HOST,
    DEFAULT_PORT,
    get_server_pid_file,
)
from backend.db.schema import DatabaseTooNewError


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


def format_ready_line(*, port: int, pid: int, version: str = APP_VERSION) -> str:
    payload = json.dumps({"port": port, "pid": pid, "version": version})
    return f"MYTUBE_READY {payload}"


def format_fatal_line(*, code: str, message: str) -> str:
    payload = json.dumps({"code": code, "message": message})
    return f"MYTUBE_FATAL {payload}"


class MyTubeUvicornServer(uvicorn.Server):
    """Uvicorn server subclass that reports its actual OS-assigned port on startup."""

    def __init__(
        self,
        config: uvicorn.Config,
        *,
        on_ready: Callable[[int], None] | None = None,
    ) -> None:
        super().__init__(config)
        self._on_ready = on_ready
        self.bound_port: int | None = None

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        if not self.started:
            return
        port = self._resolve_bound_port(sockets)
        self.bound_port = port
        if self._on_ready is not None:
            self._on_ready(port)

    def _resolve_bound_port(
        self, sockets: list[socket.socket] | None = None
    ) -> int:
        for srv in self.servers:
            for sock in getattr(srv, "sockets", None) or ():
                try:
                    return int(sock.getsockname()[1])
                except OSError:
                    continue
        for sock in sockets or ():
            try:
                return int(sock.getsockname()[1])
            except OSError:
                continue
        return int(self.config.port)


def _default_port_from_env() -> int:
    raw = os.environ.get("MYTUBE_PORT", "").strip()
    if raw:
        try:
            return int(raw)
        except ValueError:
            pass
    return DEFAULT_PORT


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the MyTube backend server.")
    parser.add_argument(
        "--host",
        default=os.environ.get("MYTUBE_HOST", "").strip() or DEFAULT_HOST,
    )
    parser.add_argument("--port", type=int, default=_default_port_from_env())
    parser.add_argument("--auth-token", default=None)
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--app-dir", default=None)
    args = parser.parse_args(argv)

    _ensure_std_streams()

    data_dir: Path | None = None
    if args.data_dir:
        data_dir = Path(args.data_dir)
        os.environ["MYTUBE_DATA_DIR"] = str(data_dir)

    app_dir: Path | None = None
    if args.app_dir:
        app_dir = Path(args.app_dir)
        os.environ["MYTUBE_APP_DIR"] = str(app_dir)

    auth_token: str | None = args.auth_token
    if auth_token is not None:
        os.environ["MYTUBE_AUTH_TOKEN"] = auth_token

    pid = os.getpid()
    pid_file = get_server_pid_file(data_dir)
    server_holder: list[MyTubeUvicornServer] = []

    def request_shutdown() -> None:
        if server_holder:
            server_holder[0].should_exit = True

    def request_restart() -> None:
        from scripts.launcher import spawn_detached_restart

        active_port = (
            server_holder[0].bound_port
            if server_holder and server_holder[0].bound_port is not None
            else args.port
        )
        spawn_detached_restart(
            args.host,
            active_port,
            old_pid=pid,
            no_browser=True,
        )

    def emit_ready(bound_port: int) -> None:
        print(
            format_ready_line(port=bound_port, pid=pid, version=APP_VERSION),
            flush=True,
        )

    _write_pid_file(pid_file, pid)
    try:
        try:
            app = create_app(
                app_dir=app_dir,
                data_dir=data_dir,
                auth_token=auth_token,
                shutdown_callback=request_shutdown,
                restart_callback=request_restart,
            )
        except DatabaseTooNewError as exc:
            print(
                format_fatal_line(code="database_too_new", message=str(exc)),
                flush=True,
            )
            return 2

        config = uvicorn.Config(
            app,
            host=args.host,
            port=args.port,
            log_level="info",
            use_colors=False,
            log_config=build_log_config(),
            timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_TIMEOUT_SECONDS,
        )
        server = MyTubeUvicornServer(config, on_ready=emit_ready)
        server_holder.append(server)
        server.run()
    finally:
        _remove_pid_file(pid_file, pid)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
