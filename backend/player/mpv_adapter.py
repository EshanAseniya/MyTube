from __future__ import annotations

import json
import math
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.config import resolve_binary
from backend.db.history_repo import compute_watch_progress_state
from backend.player.interfaces import (
    ExitCallback,
    LaunchRequest,
    PlaybackSessionInfo,
    PlayResult,
    ProgressCallback,
    WindowSizeCallback,
)

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _GENERIC_READ = 0x80000000
    _GENERIC_WRITE = 0x40000000
    _OPEN_EXISTING = 3
    _INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    _ERROR_FILE_NOT_FOUND = 2
    _ERROR_PIPE_BUSY = 231

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    _kernel32.CreateFileW.restype = wintypes.HANDLE

    _kernel32.WaitNamedPipeW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
    ]
    _kernel32.WaitNamedPipeW.restype = wintypes.BOOL

    _kernel32.PeekNamedPipe.argtypes = [
        wintypes.HANDLE,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    _kernel32.PeekNamedPipe.restype = wintypes.BOOL

    _kernel32.ReadFile.argtypes = [
        wintypes.HANDLE,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPVOID,
    ]
    _kernel32.ReadFile.restype = wintypes.BOOL

    _kernel32.WriteFile.argtypes = [
        wintypes.HANDLE,
        wintypes.LPCVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPVOID,
    ]
    _kernel32.WriteFile.restype = wintypes.BOOL

    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL


REQ_GET_DURATION = 101
REQ_GET_TIME_POS = 102
REQ_GET_OSD_WIDTH = 103
REQ_GET_OSD_HEIGHT = 104
REQ_GET_FULLSCREEN = 105
REQ_GET_MAXIMIZED = 106

_MIN_WINDOW_WIDTH = 320
_MAX_WINDOW_WIDTH = 7680
_MIN_WINDOW_HEIGHT = 180
_MAX_WINDOW_HEIGHT = 4320

CREATE_BREAKAWAY_FROM_JOB = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000)


def _spawn_mpv_process(cmd: list[str]) -> subprocess.Popen[Any]:
    base_flags = 0
    if sys.platform == "win32":
        base_flags = (
            subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        )
        try:
            return subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=base_flags | CREATE_BREAKAWAY_FROM_JOB,
                close_fds=True,
            )
        except PermissionError:
            # Outer Job Object may disallow breakaway (e.g., CI/sandbox); fall back cleanly.
            pass
        except OSError as exc:
            if getattr(exc, "winerror", None) != 5:
                raise
    return subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=base_flags,
        close_fds=True,
    )


@dataclass(frozen=True)
class MpvIpcUpdate:
    time_pos: float | None = None
    duration: float | None = None
    eof_reached: bool = False
    osd_width: int | None = None
    osd_height: int | None = None
    fullscreen: bool | None = None
    window_maximized: bool | None = None
    window_minimized: bool | None = None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _valid_float(value: Any, *, allow_zero: bool) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    f = float(value)
    if not math.isfinite(f):
        return None
    if allow_zero:
        return f if f >= 0.0 else None
    return f if f > 0.0 else None


def _valid_int_dim(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    f = float(value)
    if not math.isfinite(f) or f < 1.0:
        return None
    return int(round(f))


def parse_mpv_ipc_message(line: str) -> MpvIpcUpdate | None:
    text = line.strip()
    if not text:
        return None
    try:
        payload = json.loads(text)
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None

    event = payload.get("event")
    if event == "property-change":
        name = payload.get("name")
        data = payload.get("data")
        if name == "time-pos":
            pos = _valid_float(data, allow_zero=True)
            if pos is not None:
                return MpvIpcUpdate(time_pos=pos)
            return None
        if name == "duration":
            dur = _valid_float(data, allow_zero=False)
            if dur is not None:
                return MpvIpcUpdate(duration=dur)
            return None
        if name == "eof-reached":
            if data is True:
                return MpvIpcUpdate(eof_reached=True)
            return None
        if name == "osd-width":
            w = _valid_int_dim(data)
            return MpvIpcUpdate(osd_width=w) if w is not None else None
        if name == "osd-height":
            h = _valid_int_dim(data)
            return MpvIpcUpdate(osd_height=h) if h is not None else None
        if name == "fullscreen":
            return MpvIpcUpdate(fullscreen=data) if isinstance(data, bool) else None
        if name == "window-maximized":
            return MpvIpcUpdate(window_maximized=data) if isinstance(data, bool) else None
        if name == "window-minimized":
            return MpvIpcUpdate(window_minimized=data) if isinstance(data, bool) else None
        return None

    if event == "end-file":
        if payload.get("reason") == "eof":
            return MpvIpcUpdate(eof_reached=True)
        return None

    request_id = payload.get("request_id")
    if payload.get("error") == "success":
        if request_id == REQ_GET_DURATION:
            dur = _valid_float(payload.get("data"), allow_zero=False)
            if dur is not None:
                return MpvIpcUpdate(duration=dur)
            return None
        if request_id == REQ_GET_TIME_POS:
            pos = _valid_float(payload.get("data"), allow_zero=True)
            if pos is not None:
                return MpvIpcUpdate(time_pos=pos)
            return None
        if request_id == REQ_GET_OSD_WIDTH:
            w = _valid_int_dim(payload.get("data"))
            return MpvIpcUpdate(osd_width=w) if w is not None else None
        if request_id == REQ_GET_OSD_HEIGHT:
            h = _valid_int_dim(payload.get("data"))
            return MpvIpcUpdate(osd_height=h) if h is not None else None
        if request_id == REQ_GET_FULLSCREEN:
            data = payload.get("data")
            return MpvIpcUpdate(fullscreen=data) if isinstance(data, bool) else None
        if request_id == REQ_GET_MAXIMIZED:
            data = payload.get("data")
            return MpvIpcUpdate(window_maximized=data) if isinstance(data, bool) else None

    return None


def build_mpv_command(
    mpv_path: Path,
    file_path: Path,
    *,
    pipe_name: str,
    start_position: float = 0.0,
    title: str | None = None,
    window_geometry: str | None = None,
    autofit_larger: str | None = None,
    input_conf_path: Path | None = None,
    config_dir: Path | None = None,
    extra_args: tuple[str, ...] = (),
) -> list[str]:
    cmd = [
        str(mpv_path),
        f"--input-ipc-server={pipe_name}",
        "--no-terminal",
        "--resume-playback=no",
        "--save-position-on-quit=no",
    ]
    is_vo_null = any(arg.startswith("--vo=null") for arg in extra_args)
    if not is_vo_null:
        cmd.append("--force-window=immediate")
        if config_dir is not None:
            cmd.append(f"--config-dir={config_dir}")
        if window_geometry:
            cmd.append(f"--geometry={window_geometry}")
        if autofit_larger:
            cmd.append(f"--autofit-larger={autofit_larger}")
        if input_conf_path is not None:
            cmd.append(f"--input-conf={input_conf_path}")
    if title:
        cmd.append(f"--force-media-title={title}")
    if start_position > 0.0 and math.isfinite(start_position):
        cmd.append(f"--start={start_position:.2f}")
    cmd.extend(extra_args)
    cmd.append("--")
    cmd.append(str(file_path))
    return cmd


class Win32NamedPipeClient:
    def __init__(self) -> None:
        self._handle: int | None = None
        self._lock = threading.Lock()
        self._buffer = ""

    def connect(
        self,
        pipe_name: str,
        *,
        timeout_sec: float,
        stop_event: threading.Event,
        process_exited: Any,
    ) -> bool:
        if sys.platform != "win32":
            return False

        deadline = time.monotonic() + max(0.2, timeout_sec)
        while time.monotonic() < deadline:
            if stop_event.is_set() or process_exited():
                return False

            handle = _kernel32.CreateFileW(
                pipe_name,
                _GENERIC_READ | _GENERIC_WRITE,
                0,
                None,
                _OPEN_EXISTING,
                0,
                None,
            )
            if handle is not None and handle != _INVALID_HANDLE_VALUE:
                with self._lock:
                    self._handle = int(handle)
                return True

            err = ctypes.get_last_error()
            if err == _ERROR_PIPE_BUSY:
                remaining_ms = max(10, int((deadline - time.monotonic()) * 1000))
                _kernel32.WaitNamedPipeW(pipe_name, min(remaining_ms, 100))
            elif err == _ERROR_FILE_NOT_FOUND:
                stop_event.wait(0.05)
            else:
                stop_event.wait(0.05)
        return False

    def read_available_lines(self) -> tuple[list[str], bool]:
        if sys.platform != "win32":
            return ([], False)
        with self._lock:
            handle = self._handle
        if handle is None:
            return ([], False)

        bytes_avail = wintypes.DWORD(0)
        ok = _kernel32.PeekNamedPipe(
            handle,
            None,
            0,
            None,
            ctypes.byref(bytes_avail),
            None,
        )
        if not ok:
            return ([], False)
        if bytes_avail.value == 0:
            return ([], True)

        to_read = min(int(bytes_avail.value), 65536)
        buf = ctypes.create_string_buffer(to_read)
        bytes_read = wintypes.DWORD(0)
        read_ok = _kernel32.ReadFile(
            handle,
            buf,
            to_read,
            ctypes.byref(bytes_read),
            None,
        )
        if not read_ok:
            return ([], False)
        if bytes_read.value == 0:
            return ([], True)

        chunk = buf.raw[: bytes_read.value].decode("utf-8", errors="replace")
        self._buffer += chunk
        if "\n" not in self._buffer:
            return ([], True)

        parts = self._buffer.split("\n")
        self._buffer = parts.pop()
        return ([p for p in parts if p.strip()], True)

    def send_json(self, payload: dict[str, Any]) -> bool:
        if sys.platform != "win32":
            return False
        with self._lock:
            handle = self._handle
        if handle is None:
            return False

        raw = (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")
        offset = 0
        while offset < len(raw):
            chunk = raw[offset:]
            written = wintypes.DWORD(0)
            ok = _kernel32.WriteFile(
                handle,
                chunk,
                len(chunk),
                ctypes.byref(written),
                None,
            )
            if not ok or written.value == 0:
                return False
            offset += int(written.value)
        return True

    def close(self) -> None:
        if sys.platform != "win32":
            return
        with self._lock:
            handle = self._handle
            self._handle = None
        if handle is not None:
            _kernel32.CloseHandle(handle)


@dataclass
class _TrackedSession:
    info: PlaybackSessionInfo
    process: subprocess.Popen[Any]
    thread: threading.Thread | None = None


class MpvPlayerAdapter:
    def __init__(
        self,
        *,
        bin_dir: Path | None = None,
        extra_args: tuple[str, ...] = (),
        connect_timeout_sec: float = 5.0,
        persist_interval_sec: float = 3.0,
        poll_interval_sec: float = 1.0,
    ) -> None:
        self._bin_dir = bin_dir
        self._extra_args = extra_args
        self._connect_timeout_sec = connect_timeout_sec
        self._persist_interval_sec = persist_interval_sec
        self._poll_interval_sec = poll_interval_sec
        self._lock = threading.Lock()
        self._sessions: dict[str, _TrackedSession] = {}
        self._shutdown_event = threading.Event()

    def check_available(self) -> tuple[bool, str | None]:
        info = resolve_binary("mpv", self._bin_dir)
        if not info.available or not info.path:
            return (
                False,
                f"mpv binary not found. Place mpv.exe at {info.expected_path} "
                f"(from {info.download_hint}).",
            )
        return (True, None)

    def launch(
        self,
        request: LaunchRequest,
        *,
        on_progress: ProgressCallback,
        on_exit: ExitCallback,
        on_window_size: WindowSizeCallback | None = None,
    ) -> PlayResult:
        mpv_info = resolve_binary("mpv", self._bin_dir)
        if not mpv_info.available or not mpv_info.path:
            return PlayResult(
                ok=False,
                error_code="binary_missing",
                error_message=(
                    f"mpv binary not found. Place mpv.exe at {mpv_info.expected_path} "
                    f"(from {mpv_info.download_hint})."
                ),
            )

        self._shutdown_event.clear()
        cmd = build_mpv_command(
            Path(mpv_info.path),
            request.file_path,
            pipe_name=request.pipe_name,
            start_position=request.start_position,
            title=request.title,
            window_geometry=request.window_geometry,
            autofit_larger=request.autofit_larger,
            input_conf_path=request.input_conf_path,
            config_dir=request.mpv_config_dir,
            extra_args=self._extra_args,
        )

        try:
            proc = _spawn_mpv_process(cmd)
        except OSError as exc:
            return PlayResult(
                ok=False,
                error_code="launch_failed",
                error_message=f"Failed to launch mpv: {exc}",
            )

        session_info = PlaybackSessionInfo(
            session_id=request.session_id,
            library_id=request.library_id,
            video_id=request.video_id,
            history_id=request.history_id,
            pipe_name=request.pipe_name,
            pid=proc.pid,
            start_position=request.start_position,
            current_position=request.start_position,
            duration=request.duration,
            watch_status="in_progress",
            active=True,
            started_at=_now_iso(),
        )

        tracked = _TrackedSession(info=session_info, process=proc)
        thread = threading.Thread(
            target=self._track_session,
            args=(tracked, on_progress, on_exit, on_window_size),
            name=f"mpv-ipc-{request.session_id[:8]}",
            daemon=True,
        )
        tracked.thread = thread

        with self._lock:
            self._sessions[request.session_id] = tracked

        thread.start()
        return PlayResult(ok=True, session=session_info)

    def _update_session_info(
        self,
        session_id: str,
        *,
        current_position: float | None,
        duration: float | None,
        eof_reached: bool,
    ) -> None:
        with self._lock:
            tracked = self._sessions.get(session_id)
            if tracked is None:
                return
            info = tracked.info
            next_pos = current_position if current_position is not None else info.current_position
            next_dur = duration if duration is not None else info.duration
            clamped_pos, status = compute_watch_progress_state(
                next_pos,
                next_dur,
                eof_reached=eof_reached,
            )
            tracked.info = PlaybackSessionInfo(
                session_id=info.session_id,
                library_id=info.library_id,
                video_id=info.video_id,
                history_id=info.history_id,
                pipe_name=info.pipe_name,
                pid=info.pid,
                start_position=info.start_position,
                current_position=clamped_pos,
                duration=next_dur,
                watch_status=status,
                active=True,
                started_at=info.started_at,
            )

    def _track_session(
        self,
        tracked: _TrackedSession,
        on_progress: ProgressCallback,
        on_exit: ExitCallback,
        on_window_size: WindowSizeCallback | None = None,
    ) -> None:
        session_id = tracked.info.session_id
        pipe_name = tracked.info.pipe_name
        proc = tracked.process

        pipe = Win32NamedPipeClient()
        last_pos: float | None = None
        last_duration: float | None = tracked.info.duration
        eof_reached = False
        last_persisted_pos: float | None = None
        last_persisted_at = 0.0
        last_poll_at = 0.0

        cur_w: int | None = None
        cur_h: int | None = None
        is_fullscreen = False
        is_maximized = False
        is_minimized = False
        last_valid_window_size: tuple[int, int] | None = None
        last_saved_window_size: tuple[int, int] | None = None
        last_size_saved_at = 0.0

        def _update_valid_window_size() -> None:
            nonlocal last_valid_window_size
            if is_fullscreen or is_maximized or is_minimized:
                return
            if cur_w is None or cur_h is None:
                return
            if (
                _MIN_WINDOW_WIDTH <= cur_w <= _MAX_WINDOW_WIDTH
                and _MIN_WINDOW_HEIGHT <= cur_h <= _MAX_WINDOW_HEIGHT
            ):
                last_valid_window_size = (cur_w, cur_h)

        def _maybe_save_window_size(force: bool = False) -> None:
            nonlocal last_saved_window_size, last_size_saved_at
            if on_window_size is None or last_valid_window_size is None:
                return
            if last_valid_window_size == last_saved_window_size:
                return
            now = time.monotonic()
            if not force and (now - last_size_saved_at) < self._persist_interval_sec:
                return
            last_saved_window_size = last_valid_window_size
            last_size_saved_at = now
            try:
                on_window_size(last_valid_window_size[0], last_valid_window_size[1])
            except Exception:
                pass

        def _process_lines(lines: list[str]) -> bool:
            nonlocal last_pos, last_duration, eof_reached
            nonlocal cur_w, cur_h, is_fullscreen, is_maximized, is_minimized
            changed = False
            size_changed = False
            for line in lines:
                upd = parse_mpv_ipc_message(line)
                if upd is None:
                    continue
                if upd.duration is not None:
                    last_duration = upd.duration
                    changed = True
                if upd.time_pos is not None:
                    last_pos = upd.time_pos
                    changed = True
                if upd.eof_reached:
                    eof_reached = True
                    changed = True
                if upd.osd_width is not None:
                    cur_w = upd.osd_width
                    size_changed = True
                if upd.osd_height is not None:
                    cur_h = upd.osd_height
                    size_changed = True
                if upd.fullscreen is not None:
                    is_fullscreen = upd.fullscreen
                    size_changed = True
                if upd.window_maximized is not None:
                    is_maximized = upd.window_maximized
                    size_changed = True
                if upd.window_minimized is not None:
                    is_minimized = upd.window_minimized
                    size_changed = True
            if size_changed:
                _update_valid_window_size()
                _maybe_save_window_size(force=False)
            return changed

        def _maybe_persist(force: bool = False) -> None:
            nonlocal last_persisted_pos, last_persisted_at
            if last_pos is None and not eof_reached:
                return
            now = time.monotonic()
            pos_val = last_pos if last_pos is not None else 0.0
            first_write = last_persisted_pos is None
            delta = (
                abs(pos_val - last_persisted_pos)
                if last_persisted_pos is not None
                else pos_val
            )
            due = (now - last_persisted_at) >= self._persist_interval_sec
            if force or eof_reached or (first_write and pos_val >= 0.0) or (due and delta >= 0.5):
                last_persisted_pos = pos_val
                last_persisted_at = now
                self._update_session_info(
                    session_id,
                    current_position=pos_val,
                    duration=last_duration,
                    eof_reached=eof_reached,
                )
                try:
                    on_progress(pos_val, last_duration, eof_reached)
                except Exception:
                    pass

        try:
            connected = pipe.connect(
                pipe_name,
                timeout_sec=self._connect_timeout_sec,
                stop_event=self._shutdown_event,
                process_exited=lambda: proc.poll() is not None,
            )
            if connected:
                pipe.send_json({"command": ["observe_property", 1, "time-pos"]})
                pipe.send_json({"command": ["observe_property", 2, "duration"]})
                pipe.send_json({"command": ["observe_property", 3, "eof-reached"]})
                pipe.send_json({"command": ["observe_property", 4, "osd-width"]})
                pipe.send_json({"command": ["observe_property", 5, "osd-height"]})
                pipe.send_json({"command": ["observe_property", 6, "fullscreen"]})
                pipe.send_json({"command": ["observe_property", 7, "window-maximized"]})
                pipe.send_json({"command": ["observe_property", 8, "window-minimized"]})
                pipe.send_json(
                    {"command": ["get_property", "duration"], "request_id": REQ_GET_DURATION}
                )
                pipe.send_json(
                    {"command": ["get_property", "time-pos"], "request_id": REQ_GET_TIME_POS}
                )
                pipe.send_json(
                    {"command": ["get_property", "osd-width"], "request_id": REQ_GET_OSD_WIDTH}
                )
                pipe.send_json(
                    {"command": ["get_property", "osd-height"], "request_id": REQ_GET_OSD_HEIGHT}
                )
                pipe.send_json(
                    {"command": ["get_property", "fullscreen"], "request_id": REQ_GET_FULLSCREEN}
                )
                pipe.send_json(
                    {
                        "command": ["get_property", "window-maximized"],
                        "request_id": REQ_GET_MAXIMIZED,
                    }
                )
                last_poll_at = time.monotonic()

                while not self._shutdown_event.is_set():
                    lines, pipe_alive = pipe.read_available_lines()
                    if lines:
                        if _process_lines(lines):
                            _maybe_persist(force=False)
                    if not pipe_alive or proc.poll() is not None:
                        # Final non-blocking drain before exiting loop.
                        tail_lines, _ = pipe.read_available_lines()
                        if tail_lines:
                            _process_lines(tail_lines)
                        break

                    now = time.monotonic()
                    if (now - last_poll_at) >= self._poll_interval_sec:
                        last_poll_at = now
                        if not pipe.send_json(
                            {
                                "command": ["get_property", "time-pos"],
                                "request_id": REQ_GET_TIME_POS,
                            }
                        ):
                            break

                    self._shutdown_event.wait(0.05)
        finally:
            pipe.close()
            _maybe_save_window_size(force=True)
            try:
                on_exit(last_pos, last_duration, eof_reached)
            except Exception:
                pass
            with self._lock:
                self._sessions.pop(session_id, None)

    def list_active_sessions(
        self,
        library_id: int | None = None,
    ) -> list[PlaybackSessionInfo]:
        with self._lock:
            items = [tracked.info for tracked in self._sessions.values()]
        if library_id is not None:
            return [s for s in items if s.library_id == library_id]
        return items

    def shutdown(self, *, terminate_processes: bool = False) -> None:
        self._shutdown_event.set()
        with self._lock:
            tracked_list = list(self._sessions.values())

        if terminate_processes:
            for tracked in tracked_list:
                if tracked.process.poll() is None:
                    try:
                        tracked.process.terminate()
                    except OSError:
                        pass
            deadline = time.monotonic() + 2.0
            for tracked in tracked_list:
                remaining = max(0.05, deadline - time.monotonic())
                if tracked.process.poll() is None:
                    try:
                        tracked.process.wait(timeout=remaining)
                    except subprocess.TimeoutExpired:
                        try:
                            tracked.process.kill()
                        except OSError:
                            pass

        for tracked in tracked_list:
            if tracked.thread is not None and tracked.thread is not threading.current_thread():
                tracked.thread.join(timeout=2.0)
