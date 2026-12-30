from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any, Callable

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.config import APP_NAME, DEFAULT_HOST, DEFAULT_PORT  # noqa: E402

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)


def server_url(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> str:
    return f"http://{host}:{port}"


def resolve_venv_python(root_dir: Path = ROOT_DIR) -> Path:
    candidates = (
        root_dir / ".venv" / "Scripts" / "python.exe",
        root_dir / ".venv" / "bin" / "python",
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        f"Virtual environment Python not found under {root_dir / '.venv'}. "
        "Create .venv and install backend/requirements.txt first."
    )


def _is_port_open(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def check_health(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    timeout: float = 1.5,
) -> tuple[str, dict[str, Any] | None]:
    """Return ('ok', payload), ('port_conflict', payload_or_None), or ('down', None)."""
    url = f"{server_url(host, port)}/api/health"
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return ("port_conflict", None)
            data = json.loads(resp.read().decode("utf-8"))
            if (
                isinstance(data, dict)
                and data.get("status") == "ok"
                and data.get("app_name") == APP_NAME
            ):
                return ("ok", data)
            return ("port_conflict", data if isinstance(data, dict) else None)
    except urllib.error.HTTPError:
        return ("port_conflict", None)
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
        if _is_port_open(host, port, timeout=min(timeout, 0.5)):
            return ("port_conflict", None)
        return ("down", None)


def find_app_browser(
    which_fn: Callable[[str], str | None] = shutil.which,
    env: dict[str, str] | None = None,
) -> str | None:
    environ = os.environ if env is None else env
    for exe in ("msedge.exe", "msedge", "chrome.exe", "chrome"):
        found = which_fn(exe)
        if found:
            return found

    roots = [
        environ.get("PROGRAMFILES(X86)", ""),
        environ.get("PROGRAMFILES", ""),
        environ.get("LOCALAPPDATA", ""),
    ]
    rel_paths = (
        Path("Microsoft") / "Edge" / "Application" / "msedge.exe",
        Path("Google") / "Chrome" / "Application" / "chrome.exe",
    )
    for base in roots:
        if not base:
            continue
        base_path = Path(base)
        for rel in rel_paths:
            candidate = base_path / rel
            if candidate.is_file():
                return str(candidate)
    return None


def open_ui(
    url: str,
    *,
    browser_path: str | None = None,
    popen_fn: Callable[..., Any] = subprocess.Popen,
    webbrowser_open: Callable[[str], Any] = webbrowser.open,
    resolve_browser: Callable[[], str | None] = find_app_browser,
) -> str:
    chosen = browser_path if browser_path is not None else resolve_browser()
    if chosen:
        popen_fn(
            [chosen, f"--app={url}"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
        return "app"
    webbrowser_open(url)
    return "browser"


def start_backend(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    *,
    root_dir: Path = ROOT_DIR,
    popen_fn: Callable[..., Any] = subprocess.Popen,
) -> Any:
    python_exe = resolve_venv_python(root_dir)
    log_path = root_dir / "mytube-server.log"
    creationflags = (
        CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    )
    with open(log_path, "ab") as log_file:
        return popen_fn(
            [
                str(python_exe),
                "-m",
                "backend.server",
                "--host",
                host,
                "--port",
                str(port),
            ],
            cwd=str(root_dir),
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
            close_fds=True,
        )


def wait_for_health(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    *,
    timeout: float = 20.0,
    poll_interval: float = 0.25,
    process: Any | None = None,
    health_fn: Callable[[str, int], tuple[str, dict[str, Any] | None]] = check_health,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state, _ = health_fn(host, port)
        if state == "ok":
            return True
        if state == "port_conflict":
            raise RuntimeError(
                f"Another application is already listening on {host}:{port}."
            )
        if process is not None and process.poll() is not None:
            raise RuntimeError(
                f"{APP_NAME} backend exited unexpectedly (code {process.returncode}). "
                "Check mytube-server.log for details."
            )
        sleep_fn(poll_interval)
    return False


def stop_server(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    *,
    timeout: float = 10.0,
    health_fn: Callable[[str, int], tuple[str, dict[str, Any] | None]] = check_health,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> bool:
    state, _ = health_fn(host, port)
    if state == "down":
        return False
    if state == "port_conflict":
        raise RuntimeError(
            f"Port {host}:{port} is occupied by a non-{APP_NAME} service; refusing to stop it."
        )

    url = f"{server_url(host, port)}/api/shutdown"
    req = urllib.request.Request(url, data=b"{}", method="POST")
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=5.0) as resp:
        if resp.status >= 400:
            raise RuntimeError(f"Shutdown request failed with HTTP {resp.status}.")

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        cur_state, _ = health_fn(host, port)
        if cur_state == "down":
            return True
        sleep_fn(0.2)
    return False


def launch(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    *,
    no_browser: bool = False,
    root_dir: Path = ROOT_DIR,
    health_fn: Callable[[str, int], tuple[str, dict[str, Any] | None]] = check_health,
    start_fn: Callable[..., Any] = start_backend,
    wait_fn: Callable[..., bool] = wait_for_health,
    open_fn: Callable[[str], str] = open_ui,
) -> str:
    url = server_url(host, port)
    state, _ = health_fn(host, port)
    if state == "port_conflict":
        raise RuntimeError(
            f"Cannot start {APP_NAME}: port {host}:{port} is already in use by another app."
        )

    if state == "ok":
        result = "reused"
    else:
        proc = start_fn(host, port, root_dir=root_dir)
        ready = wait_fn(host, port, process=proc, health_fn=health_fn)
        if not ready:
            raise RuntimeError(
                f"{APP_NAME} backend did not become ready at {url} in time. "
                "Check mytube-server.log for details."
            )
        result = "started"

    if not no_browser:
        open_fn(url)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=f"Launch or control {APP_NAME}.")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--status", action="store_true")
    args = parser.parse_args(argv)

    if args.status:
        state, _ = check_health(args.host, args.port)
        print(f"{APP_NAME} ({args.host}:{args.port}): {state}")
        return 0 if state == "ok" else 1

    if args.stop:
        stopped = stop_server(args.host, args.port)
        if stopped:
            print(f"{APP_NAME} stopped cleanly.")
            return 0
        print(f"{APP_NAME} is not running.")
        return 0

    result = launch(args.host, args.port, no_browser=args.no_browser)
    print(f"{APP_NAME} {result} at {server_url(args.host, args.port)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
