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
    APP_PROFILE_DIR,
    DEFAULT_APP_WINDOW_HEIGHT,
    DEFAULT_APP_WINDOW_WIDTH,
    DEFAULT_HOST,
    DEFAULT_PORT,
    MAX_APP_WINDOW_HEIGHT,
    MAX_APP_WINDOW_WIDTH,
    MIN_APP_WINDOW_HEIGHT,
    MIN_APP_WINDOW_WIDTH,
    SERVER_PID_FILE,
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


def read_pid_file(pid_file: Path = SERVER_PID_FILE) -> int | None:
    try:
        raw = pid_file.read_text(encoding="utf-8").strip()
        pid = int(raw)
        return pid if pid > 0 else None
    except (OSError, ValueError):
        return None


def _is_pid_running(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes

            process_query_limited = 0x1000
            still_active = 259
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(process_query_limited, False, int(pid))
            if not handle:
                return False
            try:
                exit_code = ctypes.c_ulong(0)
                if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return False
                return int(exit_code.value) == still_active
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _get_process_image_path(pid: int) -> str | None:
    if pid <= 0 or os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        process_query_limited = 0x1000
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(process_query_limited, False, int(pid))
        if not handle:
            return None
        try:
            buf_size = wintypes.DWORD(1024)
            buf = ctypes.create_unicode_buffer(buf_size.value)
            ok = kernel32.QueryFullProcessImageNameW(
                handle,
                0,
                buf,
                ctypes.byref(buf_size),
            )
            if not ok:
                return None
            return buf.value
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return None


def _is_mytube_server_pid(pid: int, root_dir: Path = ROOT_DIR) -> bool:
    """Return True if *pid* is an active Python process likely belonging to MyTube."""
    if not _is_pid_running(pid):
        return False
    if os.name != "nt":
        return True
    image_path = _get_process_image_path(pid)
    if not image_path:
        return False
    exe_name = Path(image_path).name.lower()
    if exe_name not in {"python.exe", "pythonw.exe"}:
        return False
    try:
        venv_python = resolve_venv_python(root_dir).resolve()
        if Path(image_path).resolve() == venv_python:
            return True
    except (FileNotFoundError, OSError):
        pass
    # Virtualenv python.exe on Windows may spawn/redirect through base Python;
    # any active user-accessible python.exe recorded in our PID file qualifies.
    return True


def _terminate_pid(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes

            process_terminate = 0x0001
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(process_terminate, False, int(pid))
            if not handle:
                return False
            try:
                return bool(kernel32.TerminateProcess(handle, 1))
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return False
    try:
        import signal

        os.kill(pid, signal.SIGTERM)
        return True
    except OSError:
        return False


def _sync_chromium_window_placement(
    user_data_dir: Path,
    width: int,
    height: int,
    *,
    screen_bounds: tuple[int, int] | None = None,
) -> None:
    """Persist desired bounds into the dedicated Chromium profile so it honors --window-size."""
    default_dir = user_data_dir / "Default"
    prefs_path = default_dir / "Preferences"
    try:
        default_dir.mkdir(parents=True, exist_ok=True)
        prefs: dict[str, Any] = {}
        if prefs_path.is_file():
            try:
                loaded = json.loads(prefs_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    prefs = loaded
            except (OSError, json.JSONDecodeError):
                prefs = {}

        browser_cfg = prefs.setdefault("browser", {})
        if not isinstance(browser_cfg, dict):
            browser_cfg = {}
            prefs["browser"] = browser_cfg

        existing = browser_cfg.get("window_placement")
        left = 40
        top = 40
        if isinstance(existing, dict):
            raw_left = existing.get("left")
            raw_top = existing.get("top")
            if isinstance(raw_left, (int, float)) and not isinstance(raw_left, bool):
                left = max(0, int(round(raw_left)))
            if isinstance(raw_top, (int, float)) and not isinstance(raw_top, bool):
                top = max(0, int(round(raw_top)))

        placement: dict[str, Any] = existing if isinstance(existing, dict) else {}
        if screen_bounds is not None:
            sw, sh = screen_bounds
            if left + width > sw:
                left = max(0, sw - width)
            if top + height > sh:
                top = max(0, sh - height)
            placement["work_area_left"] = 0
            placement["work_area_top"] = 0
            placement["work_area_right"] = int(sw)
            placement["work_area_bottom"] = int(sh)

        placement.update(
            {
                "left": left,
                "top": top,
                "right": left + int(width),
                "bottom": top + int(height),
                "maximized": False,
            }
        )
        browser_cfg["window_placement"] = placement

        tmp_path = prefs_path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(prefs), encoding="utf-8")
        os.replace(tmp_path, prefs_path)
    except OSError:
        pass


def check_health(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    timeout: float = 1.5,
) -> tuple[str, dict[str, Any] | None]:
    """Return ('ok', payload), ('port_conflict', payload_or_None), ('starting', None), or ('down', None)."""
    url = f"{server_url(host, port)}/api/health"
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return ("port_conflict", None)
            try:
                data = json.loads(resp.read().decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return ("port_conflict", None)
            if (
                isinstance(data, dict)
                and data.get("status") == "ok"
                and data.get("app_name") == APP_NAME
            ):
                return ("ok", data)
            return ("port_conflict", data if isinstance(data, dict) else None)
    except urllib.error.HTTPError:
        return ("port_conflict", None)
    except (urllib.error.URLError, TimeoutError, OSError):
        if _is_port_open(host, port, timeout=min(timeout, 0.5)):
            return ("starting", None)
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
    user_data_dir: Path | None = None,
    popen_fn: Callable[..., Any] | None = None,
    webbrowser_open: Callable[[str], Any] | None = None,
    resolve_browser: Callable[[], str | None] | None = None,
) -> str:
    finder = resolve_browser if resolve_browser is not None else find_app_browser
    chosen = browser_path if browser_path is not None else finder()
    if chosen:
        cmd = [chosen, f"--app={url}"]
        if user_data_dir is not None:
            user_data_dir.mkdir(parents=True, exist_ok=True)
            cmd.extend(
                [
                    f"--user-data-dir={user_data_dir}",
                    "--no-first-run",
                    "--no-default-browser-check",
                ]
            )
        if window_size is not None:
            clamped_w, clamped_h = clamp_window_size(
                window_size[0],
                window_size[1],
                screen_bounds=screen_bounds,
            )
            if user_data_dir is not None:
                _sync_chromium_window_placement(
                    user_data_dir,
                    clamped_w,
                    clamped_h,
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
    timeout: float = 30.0,
    poll_interval: float = 0.25,
    process: Any | None = None,
    booting_pid: int | None = None,
    health_fn: Callable[[str, int], tuple[str, dict[str, Any] | None]] = check_health,
    is_pid_running_fn: Callable[[int], bool] = _is_pid_running,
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
        if state == "starting":
            if process is not None:
                if process.poll() is not None:
                    raise RuntimeError(
                        f"{APP_NAME} backend exited unexpectedly (code {process.returncode}). "
                        "Check mytube-server.log for details."
                    )
            elif booting_pid is not None:
                if not is_pid_running_fn(booting_pid):
                    final_state, _ = health_fn(host, port)
                    if final_state == "ok":
                        return True
                    if final_state == "down":
                        return False
                    raise RuntimeError(
                        f"Another application is already listening on {host}:{port}."
                    )
            else:
                raise RuntimeError(
                    f"Another application is already listening on {host}:{port}."
                )
        else:
            if process is not None and process.poll() is not None:
                raise RuntimeError(
                    f"{APP_NAME} backend exited unexpectedly (code {process.returncode}). "
                    "Check mytube-server.log for details."
                )
            if (
                process is None
                and booting_pid is not None
                and not is_pid_running_fn(booting_pid)
            ):
                return False
        sleep_fn(poll_interval)
    return False


def stop_server(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    *,
    timeout: float = 10.0,
    old_pid: int | None = None,
    force_on_timeout: bool = False,
    pid_file: Path = SERVER_PID_FILE,
    health_fn: Callable[[str, int], tuple[str, dict[str, Any] | None]] = check_health,
    port_open_fn: Callable[[str, int], bool] = _is_port_open,
    is_pid_running_fn: Callable[[int], bool] = _is_pid_running,
    terminate_pid_fn: Callable[[int], bool] = _terminate_pid,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> bool:
    state, payload = health_fn(host, port)
    target_pid: int | None = old_pid
    if isinstance(payload, dict) and isinstance(payload.get("pid"), int):
        target_pid = int(payload["pid"])
    if target_pid is None:
        target_pid = read_pid_file(pid_file)

    if state == "down":
        if target_pid is not None and is_pid_running_fn(target_pid):
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if not is_pid_running_fn(target_pid) and not port_open_fn(host, port):
                    return True
                sleep_fn(0.2)
            if force_on_timeout and is_pid_running_fn(target_pid):
                terminate_pid_fn(target_pid)
                sleep_fn(0.3)
            return not port_open_fn(host, port)
        return False
    if state == "starting":
        if target_pid is not None and is_pid_running_fn(target_pid):
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                cur_state, _ = health_fn(host, port)
                if cur_state == "ok":
                    state = "ok"
                    break
                if not is_pid_running_fn(target_pid) and not port_open_fn(host, port):
                    return True
                sleep_fn(0.2)
            if state != "ok":
                if force_on_timeout and is_pid_running_fn(target_pid):
                    terminate_pid_fn(target_pid)
                    sleep_fn(0.3)
                return not port_open_fn(host, port)
        else:
            raise RuntimeError(
                f"Port {host}:{port} is occupied by a non-{APP_NAME} service; refusing to stop it."
            )
    if state == "port_conflict":
        raise RuntimeError(
            f"Port {host}:{port} is occupied by a non-{APP_NAME} service; refusing to stop it."
        )

    url = f"{server_url(host, port)}/api/shutdown"
    req = urllib.request.Request(url, data=b"{}", method="POST")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            if resp.status >= 400:
                raise RuntimeError(f"Shutdown request failed with HTTP {resp.status}.")
    except (urllib.error.URLError, TimeoutError, OSError):
        # Server may already be exiting; verify below before failing.
        cur_state, _ = health_fn(host, port)
        if cur_state != "down":
            raise

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        cur_state, _ = health_fn(host, port)
        port_busy = port_open_fn(host, port) if cur_state == "down" else True
        pid_alive = is_pid_running_fn(target_pid) if target_pid is not None else False
        if cur_state == "down" and not port_busy and not pid_alive:
            return True
        sleep_fn(0.2)

    if force_on_timeout and target_pid is not None and is_pid_running_fn(target_pid):
        terminate_pid_fn(target_pid)
        force_deadline = time.monotonic() + 3.0
        while time.monotonic() < force_deadline:
            cur_state, _ = health_fn(host, port)
            if cur_state == "down" and not port_open_fn(host, port):
                return True
            sleep_fn(0.2)
    return False


def spawn_detached_restart(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    *,
    old_pid: int | None = None,
    no_browser: bool = True,
    root_dir: Path = ROOT_DIR,
    popen_fn: Callable[..., Any] = subprocess.Popen,
) -> Any:
    """Spawn `scripts/launcher.py --restart` detached from the exiting server process."""
    python_exe = resolve_venv_python(root_dir)
    launcher_script = root_dir / "scripts" / "launcher.py"
    log_path = root_dir / "mytube-server.log"
    cmd = [
        str(python_exe),
        str(launcher_script),
        "--restart",
        "--host",
        host,
        "--port",
        str(port),
    ]
    if old_pid is not None:
        cmd.extend(["--old-pid", str(old_pid)])
    if no_browser:
        cmd.append("--no-browser")
    creationflags = (
        CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    )
    with open(log_path, "ab") as log_file:
        return popen_fn(
            cmd,
            cwd=str(root_dir),
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
            close_fds=True,
        )


def _wait_for_port_release(
    host: str,
    port: int,
    *,
    timeout: float = 10.0,
    health_fn: Callable[[str, int], tuple[str, dict[str, Any] | None]] = check_health,
    port_open_fn: Callable[[str, int], bool] = _is_port_open,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state, _ = health_fn(host, port)
        if state == "down" and not port_open_fn(host, port):
            return True
        sleep_fn(0.2)
    return False


def launch(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    *,
    no_browser: bool = False,
    root_dir: Path = ROOT_DIR,
    profile_dir: Path = APP_PROFILE_DIR,
    pid_file: Path | None = None,
    health_fn: Callable[[str, int], tuple[str, dict[str, Any] | None]] = check_health,
    start_fn: Callable[..., Any] = start_backend,
    wait_fn: Callable[..., bool] = wait_for_health,
    open_fn: Callable[..., str] = open_ui,
    window_size_fn: Callable[[str, int], tuple[int, int] | None] = fetch_app_window_size,
    screen_bounds_fn: Callable[[], tuple[int, int] | None] = get_screen_work_area,
    is_mytube_pid_fn: Callable[[int, Path], bool] = _is_mytube_server_pid,
) -> str:
    url = server_url(host, port)
    resolved_pid_file = (
        pid_file
        if pid_file is not None
        else root_dir / ".cache" / "mytube-server.pid"
    )

    def _wait_for_booting_pid(booting_pid: int) -> bool:
        if wait_fn is wait_for_health:
            return wait_fn(
                host,
                port,
                booting_pid=booting_pid,
                health_fn=health_fn,
                is_pid_running_fn=lambda p: is_mytube_pid_fn(p, root_dir),
            )
        return wait_fn(host, port, process=None, health_fn=health_fn)

    state, _ = health_fn(host, port)
    if state == "port_conflict":
        raise RuntimeError(
            f"Cannot start {APP_NAME}: port {host}:{port} is already in use by another app."
        )

    result: str | None = None
    if state == "ok":
        result = "reused"
    elif state == "starting":
        booting_pid = read_pid_file(resolved_pid_file)
        if booting_pid is not None and is_mytube_pid_fn(booting_pid, root_dir):
            ready = _wait_for_booting_pid(booting_pid)
            if not ready:
                raise RuntimeError(
                    f"{APP_NAME} backend did not become ready at {url} in time. "
                    "Check mytube-server.log for details."
                )
            result = "reused"
        else:
            raise RuntimeError(
                f"Cannot start {APP_NAME}: port {host}:{port} is already in use by another app."
            )
    else:
        booting_pid = read_pid_file(resolved_pid_file)
        if booting_pid is not None and is_mytube_pid_fn(booting_pid, root_dir):
            ready = _wait_for_booting_pid(booting_pid)
            if ready:
                result = "reused"
            else:
                recheck_state, _ = health_fn(host, port)
                if recheck_state == "ok":
                    result = "reused"
                elif recheck_state == "port_conflict":
                    raise RuntimeError(
                        f"Cannot start {APP_NAME}: port {host}:{port} is already in use by another app."
                    )

        if result is None:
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
            open_fn(
                url,
                window_size=desired_size,
                screen_bounds=screen_bounds,
                user_data_dir=profile_dir,
            )
        else:
            open_fn(url)
    return result


def restart(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    *,
    old_pid: int | None = None,
    no_browser: bool = False,
    root_dir: Path = ROOT_DIR,
    profile_dir: Path = APP_PROFILE_DIR,
    stop_fn: Callable[..., bool] = stop_server,
    health_fn: Callable[[str, int], tuple[str, dict[str, Any] | None]] = check_health,
    port_open_fn: Callable[[str, int], bool] = _is_port_open,
    start_fn: Callable[..., Any] = start_backend,
    wait_fn: Callable[..., bool] = wait_for_health,
    open_fn: Callable[..., str] = open_ui,
    window_size_fn: Callable[[str, int], tuple[int, int] | None] = fetch_app_window_size,
    screen_bounds_fn: Callable[[], tuple[int, int] | None] = get_screen_work_area,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> str:
    url = server_url(host, port)
    stop_fn(
        host,
        port,
        old_pid=old_pid,
        force_on_timeout=True,
        health_fn=health_fn,
        port_open_fn=port_open_fn,
        sleep_fn=sleep_fn,
    )
    released = _wait_for_port_release(
        host,
        port,
        timeout=10.0,
        health_fn=health_fn,
        port_open_fn=port_open_fn,
        sleep_fn=sleep_fn,
    )
    if not released:
        raise RuntimeError(
            f"Cannot restart {APP_NAME}: port {host}:{port} did not release in time."
        )

    proc = start_fn(host, port, root_dir=root_dir)
    ready = wait_fn(host, port, process=proc, health_fn=health_fn)
    if not ready:
        raise RuntimeError(
            f"{APP_NAME} backend did not become ready at {url} after restart. "
            "Check mytube-server.log for details."
        )

    if not no_browser:
        bust_url = f"{url}/?r={int(time.time() * 1000)}"
        if open_fn is open_ui:
            desired_size = window_size_fn(host, port)
            screen_bounds = screen_bounds_fn() if desired_size is not None else None
            open_fn(
                bust_url,
                window_size=desired_size,
                screen_bounds=screen_bounds,
                user_data_dir=profile_dir,
            )
        else:
            open_fn(bust_url)
    return "restarted"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=f"Launch or control {APP_NAME}.")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--restart", action="store_true")
    parser.add_argument("--old-pid", type=int, default=None)
    parser.add_argument("--status", action="store_true")
    args = parser.parse_args(argv)

    if args.status:
        state, _ = check_health(args.host, args.port)
        print(f"{APP_NAME} ({args.host}:{args.port}): {state}")
        return 0 if state == "ok" else 1

    if args.stop:
        stopped = stop_server(args.host, args.port, old_pid=args.old_pid)
        if stopped:
            print(f"{APP_NAME} stopped cleanly.")
            return 0
        print(f"{APP_NAME} is not running.")
        return 0

    if args.restart:
        result = restart(
            args.host,
            args.port,
            old_pid=args.old_pid,
            no_browser=args.no_browser,
        )
        print(f"{APP_NAME} {result} at {server_url(args.host, args.port)}")
        return 0

    result = launch(args.host, args.port, no_browser=args.no_browser)
    print(f"{APP_NAME} {result} at {server_url(args.host, args.port)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
