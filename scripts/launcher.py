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

from backend.config import (  # noqa: E402
    APP_NAME,
    DEFAULT_APP_WINDOW_HEIGHT,
    DEFAULT_APP_WINDOW_WIDTH,
    DEFAULT_HOST,
    DEFAULT_PORT,
    MAX_APP_WINDOW_HEIGHT,
    MAX_APP_WINDOW_WIDTH,
    MIN_APP_WINDOW_HEIGHT,
    MIN_APP_WINDOW_WIDTH,
)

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


def get_screen_work_area() -> tuple[int, int] | None:
    """Return primary display work-area (width, height) in logical pixels, if available."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        rect = wintypes.RECT()
        spi_getworkarea = 0x0030
        ok = ctypes.windll.user32.SystemParametersInfoW(
            spi_getworkarea,
            0,
            ctypes.byref(rect),
            0,
        )
        if not ok:
            return None
        width = int(rect.right - rect.left)
        height = int(rect.bottom - rect.top)
        if width > 0 and height > 0:
            return (width, height)
    except Exception:
        return None
    return None


def clamp_window_size(
    width: int,
    height: int,
    *,
    min_width: int = MIN_APP_WINDOW_WIDTH,
    min_height: int = MIN_APP_WINDOW_HEIGHT,
    max_width: int = MAX_APP_WINDOW_WIDTH,
    max_height: int = MAX_APP_WINDOW_HEIGHT,
    screen_bounds: tuple[int, int] | None = None,
) -> tuple[int, int]:
    """Clamp desired app window dimensions to safe minimum, maximum, and screen bounds."""
    eff_min_w = min_width
    eff_min_h = min_height
    eff_max_w = max_width
    eff_max_h = max_height
    if screen_bounds is not None:
        sw, sh = screen_bounds
        if sw > 0:
            eff_min_w = min(min_width, sw)
            eff_max_w = min(max_width, sw)
        if sh > 0:
            eff_min_h = min(min_height, sh)
            eff_max_h = min(max_height, sh)
    clamped_w = max(eff_min_w, min(int(width), eff_max_w))
    clamped_h = max(eff_min_h, min(int(height), eff_max_h))
    return (clamped_w, clamped_h)


def fetch_app_window_size(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    *,
    timeout: float = 1.5,
) -> tuple[int, int] | None:
    """Fetch saved app window dimensions from /api/settings (None if disabled or unavailable)."""
    url = f"{server_url(host, port)}/api/settings"
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
        return (DEFAULT_APP_WINDOW_WIDTH, DEFAULT_APP_WINDOW_HEIGHT)

    if not isinstance(payload, dict):
        return (DEFAULT_APP_WINDOW_WIDTH, DEFAULT_APP_WINDOW_HEIGHT)
    settings = payload.get("settings")
    if not isinstance(settings, dict):
        return (DEFAULT_APP_WINDOW_WIDTH, DEFAULT_APP_WINDOW_HEIGHT)

    if settings.get("app.remember_window_size") is False:
        return None

    raw_w = settings.get("app.window_width", DEFAULT_APP_WINDOW_WIDTH)
    raw_h = settings.get("app.window_height", DEFAULT_APP_WINDOW_HEIGHT)
    if (
        isinstance(raw_w, bool)
        or not isinstance(raw_w, (int, float))
        or isinstance(raw_h, bool)
        or not isinstance(raw_h, (int, float))
    ):
        return (DEFAULT_APP_WINDOW_WIDTH, DEFAULT_APP_WINDOW_HEIGHT)
    return (int(round(raw_w)), int(round(raw_h)))


def open_ui(
    url: str,
    *,
    browser_path: str | None = None,
    window_size: tuple[int, int] | None = None,
    screen_bounds: tuple[int, int] | None = None,
    popen_fn: Callable[..., Any] | None = None,
    webbrowser_open: Callable[[str], Any] | None = None,
    resolve_browser: Callable[[], str | None] | None = None,
) -> str:
    finder = resolve_browser if resolve_browser is not None else find_app_browser
    chosen = browser_path if browser_path is not None else finder()
    if chosen:
        cmd = [chosen, f"--app={url}"]
        if window_size is not None:
            clamped_w, clamped_h = clamp_window_size(
                window_size[0],
                window_size[1],
                screen_bounds=screen_bounds,
            )
            cmd.append(f"--window-size={clamped_w},{clamped_h}")
        launcher_fn = popen_fn if popen_fn is not None else subprocess.Popen
        launcher_fn(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
        return "app"
    opener = webbrowser_open if webbrowser_open is not None else webbrowser.open
    opener(url)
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
    open_fn: Callable[..., str] = open_ui,
    window_size_fn: Callable[[str, int], tuple[int, int] | None] = fetch_app_window_size,
    screen_bounds_fn: Callable[[], tuple[int, int] | None] = get_screen_work_area,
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
        if open_fn is open_ui:
            desired_size = window_size_fn(host, port)
            screen_bounds = screen_bounds_fn() if desired_size is not None else None
            open_fn(url, window_size=desired_size, screen_bounds=screen_bounds)
        else:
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
