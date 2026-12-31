from __future__ import annotations

import json
import os
import queue
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SIDECAR_EXE = REPO_ROOT / "build" / "sidecar" / "mytube-backend" / "mytube-backend.exe"
READY_PREFIX = "MYTUBE_READY "
FATAL_PREFIX = "MYTUBE_FATAL "
READY_TIMEOUT_SECONDS = 25.0
SHUTDOWN_TIMEOUT_SECONDS = 10.0


_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _http_json(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    payload: dict[str, Any] | None = None,
    timeout: float = 5.0,
) -> tuple[int, Any]:
    req_headers = dict(headers or {})
    data: bytes | None = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with _NO_PROXY_OPENER.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            body = raw
        return exc.code, body


def _start_stream_reader(
    stream: Any,
    label: str,
    out_queue: queue.Queue[tuple[str, str]],
    captured: list[str],
) -> threading.Thread:
    def _reader() -> None:
        try:
            for line in iter(stream.readline, ""):
                text = line.rstrip("\r\n")
                captured.append(f"[{label}] {text}")
                out_queue.put((label, text))
        finally:
            try:
                stream.close()
            except OSError:
                pass

    thread = threading.Thread(target=_reader, daemon=True)
    thread.start()
    return thread


def _wait_for_ready(
    proc: subprocess.Popen[str],
    out_queue: queue.Queue[tuple[str, str]],
    timeout: float,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        remaining = max(0.05, deadline - time.monotonic())
        try:
            label, line = out_queue.get(timeout=min(remaining, 0.25))
        except queue.Empty:
            if proc.poll() is not None:
                raise RuntimeError(
                    f"Sidecar exited early with code {proc.returncode} before MYTUBE_READY."
                )
            continue
        if label != "stdout":
            continue
        if line.startswith(FATAL_PREFIX):
            raise RuntimeError(f"Sidecar emitted fatal error: {line}")
        if line.startswith(READY_PREFIX):
            payload = json.loads(line[len(READY_PREFIX) :])
            if not isinstance(payload, dict):
                raise RuntimeError(f"MYTUBE_READY payload is not a JSON object: {payload!r}")
            return payload
    raise TimeoutError(f"Timed out after {timeout:.1f}s waiting for MYTUBE_READY.")


def _pid_is_alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes

        process_query_limited_information = 0x1000
        still_active = 259
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            return exit_code.value == still_active
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _build_clean_env(data_dir: Path, app_dir: Path, token: str) -> dict[str, str]:
    env = dict(os.environ)
    for key in list(env):
        if key.startswith("MYTUBE_") or key in {"VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME"}:
            del env[key]
    env["MYTUBE_DATA_DIR"] = str(data_dir)
    env["MYTUBE_APP_DIR"] = str(app_dir)
    env["MYTUBE_AUTH_TOKEN"] = token
    return env


def run_smoke_test() -> int:
    if not SIDECAR_EXE.is_file():
        print(f"ERROR: Frozen sidecar not found: {SIDECAR_EXE}", file=sys.stderr)
        return 1

    token = secrets.token_urlsafe(32)
    auth_headers = {"X-MyTube-Token": token}
    unrelated_cwd = Path(tempfile.gettempdir()).resolve()
    captured_logs: list[str] = []
    out_queue: queue.Queue[tuple[str, str]] = queue.Queue()
    proc: subprocess.Popen[str] | None = None

    with tempfile.TemporaryDirectory(prefix="mytube-sidecar-smoke-") as tmp_str:
        data_dir = Path(tmp_str).resolve()
        env = _build_clean_env(data_dir=data_dir, app_dir=REPO_ROOT, token=token)
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        print(f"[smoke] Launching: {SIDECAR_EXE}")
        print(f"[smoke] CWD      : {unrelated_cwd}")
        print(f"[smoke] DATA_DIR : {data_dir}")
        print(f"[smoke] APP_DIR  : {REPO_ROOT}")

        t0 = time.monotonic()
        proc = subprocess.Popen(
            [str(SIDECAR_EXE), "--host", "127.0.0.1", "--port", "0"],
            cwd=str(unrelated_cwd),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=creationflags,
        )
        assert proc.stdout is not None and proc.stderr is not None
        _start_stream_reader(proc.stdout, "stdout", out_queue, captured_logs)
        _start_stream_reader(proc.stderr, "stderr", out_queue, captured_logs)

        try:
            ready = _wait_for_ready(proc, out_queue, READY_TIMEOUT_SECONDS)
            startup_ms = int((time.monotonic() - t0) * 1000)
            port = ready.get("port")
            pid = ready.get("pid")
            version = ready.get("version")
            if not isinstance(port, int) or port <= 0:
                raise AssertionError(f"Invalid ready port: {ready!r}")
            if pid != proc.pid:
                raise AssertionError(f"Ready pid {pid!r} != process pid {proc.pid}")
            if not isinstance(version, str) or not version.strip():
                raise AssertionError(f"Invalid ready version: {ready!r}")
            print(f"[smoke] MYTUBE_READY ok in {startup_ms} ms (port={port}, pid={pid}, version={version})")

            base_url = f"http://127.0.0.1:{port}"

            # 1. /api/health without token -> 401
            code, body = _http_json("GET", f"{base_url}/api/health")
            if code != 401:
                raise AssertionError(f"Expected 401 without token, got {code}: {body!r}")
            print("[smoke] /api/health without token -> 401 ok")

            # 2. /api/health with X-MyTube-Token -> 200
            code, health = _http_json("GET", f"{base_url}/api/health", headers=auth_headers)
            if code != 200 or not isinstance(health, dict):
                raise AssertionError(f"Expected 200 with token, got {code}: {health!r}")
            if health.get("status") != "ok":
                raise AssertionError(f"Unexpected health status: {health!r}")
            if Path(health.get("data_dir", "")).resolve() != data_dir:
                raise AssertionError(f"Unexpected health data_dir: {health.get('data_dir')!r} != {data_dir}")
            binaries = health.get("binaries", {})
            bin_summary = {
                name: bool(binaries.get(name, {}).get("available"))
                for name in ("ffmpeg", "ffprobe", "mpv")
            }
            print(f"[smoke] /api/health with token -> 200 ok (binaries={bin_summary})")

            # 3. Verify SQLite database created in isolated MYTUBE_DATA_DIR
            db_path = data_dir / "mytube.db"
            if not db_path.is_file():
                raise AssertionError(f"Expected SQLite DB at {db_path}")
            conn = sqlite3.connect(str(db_path))
            try:
                fts_row = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='videos_fts'"
                ).fetchone()
                if fts_row is None:
                    raise AssertionError("videos_fts table missing from SQLite DB")
            finally:
                conn.close()
            print(f"[smoke] SQLite DB & videos_fts table ok ({db_path.stat().st_size} bytes)")

            # 4. Library creation & listing
            code, created_lib = _http_json(
                "POST",
                f"{base_url}/api/libraries",
                headers=auth_headers,
                payload={"name": "Smoke Test Library", "folders": []},
            )
            if code != 201 or not isinstance(created_lib, dict):
                raise AssertionError(f"POST /api/libraries failed: {code} {created_lib!r}")
            lib_id = created_lib["id"]

            code, libs = _http_json("GET", f"{base_url}/api/libraries", headers=auth_headers)
            if code != 200 or not isinstance(libs, list):
                raise AssertionError(f"GET /api/libraries failed: {code} {libs!r}")
            if not any(item.get("id") == lib_id for item in libs):
                raise AssertionError(f"Created library {lib_id} missing from list: {libs!r}")
            print(f"[smoke] Library create/list ok (id={lib_id})")

            # 5. Exercise FTS5 query via videos list endpoint
            code, videos = _http_json(
                "GET",
                f"{base_url}/api/libraries/{lib_id}/videos?q=smoke",
                headers=auth_headers,
            )
            if code != 200 or videos != []:
                raise AssertionError(f"FTS5 query failed: {code} {videos!r}")
            print("[smoke] FTS5 query (/videos?q=smoke) -> 200 [] ok")

            # 6. Settings GET / PATCH roundtrip
            code, settings_resp = _http_json("GET", f"{base_url}/api/settings", headers=auth_headers)
            if code != 200 or not isinstance(settings_resp, dict):
                raise AssertionError(f"GET /api/settings failed: {code} {settings_resp!r}")
            orig_close = settings_resp["settings"]["app.close_to_tray"]
            toggled_close = not bool(orig_close)

            code, patch_resp = _http_json(
                "PATCH",
                f"{base_url}/api/settings",
                headers=auth_headers,
                payload={"settings": {"app.close_to_tray": toggled_close}},
            )
            if code != 200 or patch_resp["settings"]["app.close_to_tray"] != toggled_close:
                raise AssertionError(f"PATCH /api/settings failed: {code} {patch_resp!r}")

            code, verify_resp = _http_json("GET", f"{base_url}/api/settings", headers=auth_headers)
            if code != 200 or verify_resp["settings"]["app.close_to_tray"] != toggled_close:
                raise AssertionError(f"Settings PATCH did not persist: {code} {verify_resp!r}")

            code, restore_resp = _http_json(
                "PATCH",
                f"{base_url}/api/settings",
                headers=auth_headers,
                payload={"settings": {"app.close_to_tray": orig_close}},
            )
            if code != 200 or restore_resp["settings"]["app.close_to_tray"] != orig_close:
                raise AssertionError(f"Settings restore failed: {code} {restore_resp!r}")
            print("[smoke] Settings GET/PATCH roundtrip ok")

            # 7. Clean POST /api/shutdown and exit code 0
            code, shutdown_resp = _http_json(
                "POST",
                f"{base_url}/api/shutdown",
                headers=auth_headers,
            )
            if code != 200 or shutdown_resp.get("status") != "shutting_down":
                raise AssertionError(f"POST /api/shutdown failed: {code} {shutdown_resp!r}")

            exit_code = proc.wait(timeout=SHUTDOWN_TIMEOUT_SECONDS)
            if exit_code != 0:
                raise AssertionError(f"Sidecar exited with non-zero code {exit_code}")

            time.sleep(0.15)
            if _pid_is_alive(proc.pid):
                raise AssertionError(f"Sidecar PID {proc.pid} is still alive after exit")
            print(f"[smoke] Clean shutdown ok (exit_code={exit_code}, no leftover PID)")

            return 0
        except Exception as exc:
            print(f"[smoke] FAILED: {exc}", file=sys.stderr)
            if captured_logs:
                print("[smoke] Captured sidecar logs (last 40 lines):", file=sys.stderr)
                for line in captured_logs[-40:]:
                    print(f"  {line}", file=sys.stderr)
            return 1
        finally:
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=3.0)
                except (OSError, subprocess.TimeoutExpired):
                    try:
                        proc.kill()
                        proc.wait(timeout=3.0)
                    except OSError:
                        pass


if __name__ == "__main__":
    raise SystemExit(run_smoke_test())
