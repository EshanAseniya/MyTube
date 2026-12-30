from __future__ import annotations

import argparse
import os
import sys

import uvicorn

from backend.app import create_app
from backend.config import DEFAULT_HOST, DEFAULT_PORT


def _ensure_std_streams() -> None:
    """Avoid uvicorn formatter crashes when started under pythonw.exe."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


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
    )
    server = uvicorn.Server(config)
    server_holder.append(server)
    server.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
