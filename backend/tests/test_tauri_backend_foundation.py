from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import (
    APP_VERSION,
    BIN_DIR,
    CACHE_DIR,
    DB_PATH,
    ROOT_DIR,
    get_app_dir,
    get_backups_dir,
    get_bin_dir,
    get_cache_dir,
    get_data_dir,
    get_db_path,
    get_logs_dir,
    get_mpv_config_dir,
    resolve_binary,
)
from backend.db.libraries_repo import create_library
from backend.db.schema import (
    MAX_MIGRATION_BACKUPS,
    MIGRATIONS,
    SCHEMA_VERSION,
    DatabaseTooNewError,
    Migration,
    connect,
    create_pre_migration_backup,
    init_db,
)
from backend.db.videos_repo import insert_scanned_video
from backend.player.interfaces import (
    ExitCallback,
    LaunchRequest,
    PlaybackSessionInfo,
    PlayResult,
    ProgressCallback,
    WindowSizeCallback,
)
from backend.player.manager import DEFAULT_MPV_INPUT_CONF, PlaybackManager
from backend.player.mpv_adapter import (
    CREATE_BREAKAWAY_FROM_JOB,
    _spawn_mpv_process,
    build_mpv_command,
)
from backend.windows_startup import WindowsStartupError, build_startup_command


class _RecordingAdapter:
    def __init__(self) -> None:
        self.requests: list[LaunchRequest] = []

    def check_available(self) -> tuple[bool, str | None]:
        return (True, None)

    def launch(
        self,
        request: LaunchRequest,
        *,
        on_progress: ProgressCallback,
        on_exit: ExitCallback,
        on_window_size: WindowSizeCallback | None = None,
    ) -> PlayResult:
        self.requests.append(request)
        return PlayResult(
            ok=True,
            session=PlaybackSessionInfo(
                session_id=request.session_id,
                library_id=request.library_id,
                video_id=request.video_id,
                history_id=request.history_id,
                pipe_name=request.pipe_name,
                pid=9999,
                start_position=request.start_position,
                current_position=request.start_position,
                duration=request.duration,
                watch_status="in_progress",
                active=True,
                started_at="2027-01-01T00:00:00+00:00",
            ),
        )

    def list_active_sessions(
        self, library_id: int | None = None
    ) -> list[PlaybackSessionInfo]:
        return []

    def shutdown(self, *, terminate_processes: bool = False) -> None:
        return None


def test_path_separation_dev_vs_installed_and_shared_dll_bins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for var in ("MYTUBE_APP_DIR", "MYTUBE_DATA_DIR", "MYTUBE_BIN_DIR", "MYTUBE_DB_PATH"):
        monkeypatch.delenv(var, raising=False)

    # Dev mode defaults stay repo-relative.
    assert get_app_dir() == ROOT_DIR
    assert get_data_dir() == ROOT_DIR
    assert get_bin_dir() == BIN_DIR
    assert get_db_path() == DB_PATH
    assert get_cache_dir() == CACHE_DIR
    assert get_mpv_config_dir() == CACHE_DIR / "mpv"
    assert get_logs_dir() == CACHE_DIR / "logs"
    assert get_backups_dir() == CACHE_DIR / "backups"

    # Installed mode separates read-only app dir from writable data dir.
    app_dir = tmp_path / "install"
    data_dir = tmp_path / "appdata"
    monkeypatch.setenv("MYTUBE_APP_DIR", str(app_dir))
    monkeypatch.setenv("MYTUBE_DATA_DIR", str(data_dir))

    assert get_app_dir() == app_dir
    assert get_data_dir() == data_dir
    assert get_bin_dir() == app_dir / "bin"
    assert get_db_path() == data_dir / "mytube.db"
    assert get_cache_dir() == data_dir / "cache"
    assert get_mpv_config_dir() == data_dir / "mpv"
    assert get_logs_dir() == data_dir / "logs"
    assert get_backups_dir() == data_dir / "backups"

    # Shared-DLL ffmpeg/ffprobe layout under ./bin/ffmpeg/
    ffmpeg_sub = app_dir / "bin" / "ffmpeg"
    ffmpeg_sub.mkdir(parents=True)
    (ffmpeg_sub / "ffmpeg.exe").write_bytes(b"exe")
    (ffmpeg_sub / "ffprobe.exe").write_bytes(b"exe")
    (ffmpeg_sub / "avcodec-61.dll").write_bytes(b"dll")

    ff_info = resolve_binary("ffmpeg")
    fp_info = resolve_binary("ffprobe")
    assert ff_info.available is True
    assert ff_info.path == str(ffmpeg_sub / "ffmpeg.exe")
    assert fp_info.available is True
    assert fp_info.path == str(ffmpeg_sub / "ffprobe.exe")


def test_mpv_config_dir_flag_and_user_script_isolation(tmp_path: Path) -> None:
    data_dir = tmp_path / "appdata"
    db_path = data_dir / "mytube.db"
    cache_dir = data_dir / "cache"
    mpv_dir = data_dir / "mpv"
    init_db(db_path)

    # Pre-existing user OSC script and user input.conf must survive untouched.
    user_script = mpv_dir / "scripts" / "modernz.lua"
    user_script.parent.mkdir(parents=True, exist_ok=True)
    user_script.write_text("-- modernz", encoding="utf-8")
    user_input = mpv_dir / "input.conf"
    user_input.write_text("SPACE cycle pause\n", encoding="utf-8")

    lib = create_library(db_path, name="Shows", folders=[str(tmp_path / "v")])
    video_file = tmp_path / "v" / "ep1.mp4"
    video_file.parent.mkdir(parents=True, exist_ok=True)
    video_file.write_bytes(b"fake-video")
    vid = insert_scanned_video(
        db_path,
        library_id=lib.id,
        folder_id=None,
        file_path=str(video_file),
        filename=video_file.name,
        title="Ep 1",
        fingerprint="fp-ep1",
        file_size=10,
        mtime=1.0,
        duration=60.0,
        width=1280,
        height=720,
        video_codec="h264",
        audio_codec="aac",
    )

    adapter = _RecordingAdapter()
    manager = PlaybackManager(
        db_path=db_path,
        adapter=adapter,
        cache_dir=cache_dir,
        mpv_config_dir=mpv_dir,
    )
    res = manager.play_video(lib.id, vid)
    assert res.ok
    req = adapter.requests[0]
    assert req.mpv_config_dir == mpv_dir
    assert req.input_conf_path is not None
    assert req.input_conf_path.parent == mpv_dir
    assert req.input_conf_path.read_text(encoding="utf-8") == DEFAULT_MPV_INPUT_CONF
    # User files untouched
    assert user_script.read_text(encoding="utf-8") == "-- modernz"
    assert user_input.read_text(encoding="utf-8") == "SPACE cycle pause\n"

    cmd = build_mpv_command(
        Path("bin/mpv/mpv.exe"),
        video_file,
        pipe_name=req.pipe_name,
        input_conf_path=req.input_conf_path,
        config_dir=req.mpv_config_dir,
    )
    assert f"--config-dir={mpv_dir}" in cmd
    assert f"--input-conf={req.input_conf_path}" in cmd

    null_cmd = build_mpv_command(
        Path("bin/mpv/mpv.exe"),
        video_file,
        pipe_name=req.pipe_name,
        config_dir=req.mpv_config_dir,
        extra_args=("--vo=null",),
    )
    assert not any(a.startswith("--config-dir=") for a in null_cmd)


def test_windows_startup_command_uses_mytube_app_exe_when_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exe_path = tmp_path / "MyTube.exe"
    exe_path.write_bytes(b"MZ")
    monkeypatch.setenv("MYTUBE_APP_EXE", str(exe_path))

    cmd = build_startup_command(root_dir=tmp_path)
    assert cmd == f'"{exe_path}" --minimized'

    # Missing executable raises WindowsStartupError.
    monkeypatch.setenv("MYTUBE_APP_EXE", str(tmp_path / "Missing.exe"))
    with pytest.raises(WindowsStartupError):
        build_startup_command(root_dir=tmp_path)

    # Unset falls back to pythonw + launch.pyw.
    monkeypatch.delenv("MYTUBE_APP_EXE", raising=False)
    pyw = tmp_path / ".venv" / "Scripts" / "pythonw.exe"
    pyw.parent.mkdir(parents=True)
    pyw.write_bytes(b"MZ")
    launcher = tmp_path / "scripts" / "launch.pyw"
    launcher.parent.mkdir(parents=True)
    launcher.write_text("# stub", encoding="utf-8")

    fallback = build_startup_command(root_dir=tmp_path)
    assert fallback == f'"{pyw}" "{launcher}" --no-browser'


def _create_v7_db(db_path: Path) -> None:
    conn = connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE libraries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                view_mode TEXT NOT NULL DEFAULT 'flat',
                sort_order INTEGER,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            INSERT INTO libraries (name, view_mode, sort_order, created_at, updated_at)
            VALUES ('OriginalLib', 'flat', 0, '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00');
            PRAGMA user_version = 7;
            """
        )
        conn.commit()
    finally:
        conn.close()


def test_pre_migration_backup_creation_and_retention_limit(tmp_path: Path) -> None:
    db_path = tmp_path / "mytube.db"
    backups_dir = tmp_path / "backups"
    _create_v7_db(db_path)

    # Seed 6 older backups to verify retention prunes down to MAX_MIGRATION_BACKUPS (5).
    backups_dir.mkdir(parents=True)
    for i in range(6):
        f = backups_dir / f"mytube-v6-20260101T00000{i}_000000Z.db"
        f.write_bytes(b"old-backup")
        os.utime(f, (1700000000 + i, 1700000000 + i))

    init_db(db_path, backups_dir=backups_dir)

    remaining = sorted(backups_dir.glob("mytube-v*.db"))
    assert len(remaining) == MAX_MIGRATION_BACKUPS
    newest_v7 = [p for p in remaining if p.name.startswith("mytube-v7-")]
    assert len(newest_v7) == 1

    # Verify the backup is a valid SQLite DB with the pre-migration v7 schema and data.
    bconn = sqlite3.connect(str(newest_v7[0]))
    try:
        assert bconn.execute("PRAGMA user_version;").fetchone()[0] == 7
        rows = bconn.execute("SELECT name FROM libraries;").fetchall()
        assert [r[0] for r in rows] == ["OriginalLib"]
    finally:
        bconn.close()


def test_migration_failure_rolls_back_and_restores_backup(tmp_path: Path) -> None:
    db_path = tmp_path / "mytube.db"
    backups_dir = tmp_path / "backups"
    _create_v7_db(db_path)

    def _step_7_to_8(conn: sqlite3.Connection) -> None:
        conn.execute(
            "ALTER TABLE libraries ADD COLUMN auto_seed_channel INTEGER NOT NULL DEFAULT 0;"
        )
        conn.execute("UPDATE libraries SET name = 'MutatedDuringStep8';")

    def _step_8_to_9_boom(conn: sqlite3.Connection) -> None:
        conn.execute("ALTER TABLE libraries ADD COLUMN temp_col INTEGER;")
        raise RuntimeError("Simulated v9 migration failure")

    failing_migrations = (
        *MIGRATIONS[:-1],
        Migration(7, 8, "step_8", _step_7_to_8),
        Migration(8, 9, "step_9_fail", _step_8_to_9_boom),
    )

    with pytest.raises(RuntimeError, match="Simulated v9 migration failure"):
        init_db(
            db_path,
            backups_dir=backups_dir,
            migrations=failing_migrations,
            target_version=9,
        )

    # DB must be restored to exact pre-migration v7 state (including before step 7->8!).
    conn = connect(db_path)
    try:
        assert conn.execute("PRAGMA user_version;").fetchone()[0] == 7
        cols = {
            str(r["name"])
            for r in conn.execute("PRAGMA table_info(libraries);").fetchall()
        }
        assert "auto_seed_channel" not in cols
        assert "temp_col" not in cols
        names = [r["name"] for r in conn.execute("SELECT name FROM libraries;").fetchall()]
        assert names == ["OriginalLib"]
    finally:
        conn.close()


def test_database_too_new_guard_raises_without_mutating_db(tmp_path: Path) -> None:
    db_path = tmp_path / "future.db"
    backups_dir = tmp_path / "backups"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("CREATE TABLE sentinel (id INTEGER PRIMARY KEY);")
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 2};")
        conn.commit()
    finally:
        conn.close()

    before_bytes = db_path.read_bytes()

    with pytest.raises(DatabaseTooNewError) as exc_info:
        init_db(db_path, backups_dir=backups_dir)

    assert exc_info.value.db_version == SCHEMA_VERSION + 2
    assert exc_info.value.supported_version == SCHEMA_VERSION
    assert db_path.read_bytes() == before_bytes
    assert not backups_dir.exists()


def test_auth_token_middleware_cache_range_and_cors(tmp_path: Path) -> None:
    data_dir = tmp_path / "appdata"
    cache_dir = data_dir / "cache"
    cache_dir.mkdir(parents=True)
    sample_clip = cache_dir / "sample.mp4"
    sample_clip.write_bytes(b"0123456789abcdef")

    token = "secret-session-token-123"
    app = create_app(
        data_dir=data_dir,
        bin_dir=tmp_path / "bin",
        cache_dir=cache_dir,
        db_path=data_dir / "mytube.db",
        auth_token=token,
    )

    with TestClient(app) as client:
        # /api/* rejects missing or wrong token
        assert client.get("/api/health").status_code == 401
        assert (
            client.get("/api/health", headers={"X-MyTube-Token": "wrong"}).status_code
            == 401
        )

        # /api/health succeeds with valid token and exposes app_version + data_dir
        ok = client.get("/api/health", headers={"X-MyTube-Token": token})
        assert ok.status_code == 200
        body = ok.json()
        assert body["app_version"] == APP_VERSION
        assert body["data_dir"] == str(data_dir)

        # /cache/* rejects missing/wrong token, accepts header or ?token=, supports HTTP 206 Range
        assert client.get("/cache/sample.mp4").status_code == 401
        assert client.get("/cache/sample.mp4?token=bad").status_code == 401
        r_hdr = client.get("/cache/sample.mp4", headers={"X-MyTube-Token": token})
        assert r_hdr.status_code == 200
        assert r_hdr.content == b"0123456789abcdef"

        r_q = client.get(f"/cache/sample.mp4?token={token}")
        assert r_q.status_code == 200
        assert r_q.content == b"0123456789abcdef"

        r_range = client.get(
            f"/cache/sample.mp4?token={token}",
            headers={"Range": "bytes=0-3"},
        )
        assert r_range.status_code == 206
        assert r_range.content == b"0123"

        # CORS allows tauri.localhost, tauri://localhost, 127.0.0.1:*, localhost:* and blocks evil origin
        for allowed_origin in (
            "http://tauri.localhost",
            "tauri://localhost",
            "http://127.0.0.1:1420",
            "http://localhost:5173",
        ):
            pre = client.options(
                "/api/health",
                headers={
                    "Origin": allowed_origin,
                    "Access-Control-Request-Method": "GET",
                    "Access-Control-Request-Headers": "X-MyTube-Token",
                },
            )
            assert pre.status_code == 200
            assert pre.headers.get("access-control-allow-origin") == allowed_origin

        blocked = client.options(
            "/api/health",
            headers={
                "Origin": "http://evil.example",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert blocked.headers.get("access-control-allow-origin") is None


def test_close_to_tray_setting_crud_validation_and_reset(tmp_path: Path) -> None:
    app = create_app(
        bin_dir=tmp_path / "bin",
        cache_dir=tmp_path / "cache",
        db_path=tmp_path / "settings.db",
    )
    with TestClient(app) as client:
        r0 = client.get("/api/settings")
        assert r0.status_code == 200
        assert r0.json()["settings"]["app.close_to_tray"] is True
        assert r0.json()["defaults"]["app.close_to_tray"] is True

        r1 = client.patch(
            "/api/settings", json={"settings": {"app.close_to_tray": False}}
        )
        assert r1.status_code == 200
        assert r1.json()["settings"]["app.close_to_tray"] is False

        r_bad = client.patch(
            "/api/settings", json={"settings": {"app.close_to_tray": "yes"}}
        )
        assert r_bad.status_code == 422

        r_reset = client.post(
            "/api/settings/reset", json={"keys": ["app.close_to_tray"]}
        )
        assert r_reset.status_code == 200
        assert r_reset.json()["settings"]["app.close_to_tray"] is True


def test_sidecar_server_dynamic_port_ready_and_fatal_database_too_new(
    tmp_path: Path,
) -> None:
    # 1) DatabaseTooNewError emits MYTUBE_FATAL and exits with code 2.
    bad_data = tmp_path / "future-data"
    bad_data.mkdir(parents=True)
    future_db = bad_data / "mytube.db"
    conn = sqlite3.connect(str(future_db))
    try:
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 5};")
        conn.commit()
    finally:
        conn.close()

    fatal_proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "backend.server",
            "--port",
            "0",
            "--data-dir",
            str(bad_data),
        ],
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert fatal_proc.returncode == 2
    fatal_lines = [
        line for line in fatal_proc.stdout.splitlines() if line.startswith("MYTUBE_FATAL ")
    ]
    assert len(fatal_lines) == 1
    fatal_payload = json.loads(fatal_lines[0].split(" ", 1)[1])
    assert fatal_payload["code"] == "database_too_new"

    # 2) Dynamic --port 0 emits MYTUBE_READY with OS-assigned port and enforces auth token.
    ok_data = tmp_path / "sidecar-data"
    token = "sidecar-ephemeral-token"
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "backend.server",
            "--host",
            "127.0.0.1",
            "--port",
            "0",
            "--data-dir",
            str(ok_data),
            "--auth-token",
            token,
        ],
        cwd=str(ROOT_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        ready_payload: dict | None = None
        deadline = time.monotonic() + 15.0
        assert proc.stdout is not None
        while time.monotonic() < deadline:
            line = proc.stdout.readline()
            if not line:
                if proc.poll() is not None:
                    break
                continue
            if line.startswith("MYTUBE_READY "):
                ready_payload = json.loads(line.split(" ", 1)[1])
                break

        assert ready_payload is not None, "Did not receive MYTUBE_READY line"
        port = int(ready_payload["port"])
        assert port > 0
        assert isinstance(ready_payload["pid"], int) and ready_payload["pid"] > 0
        assert ready_payload["version"] == APP_VERSION

        # Unauthenticated request returns 401
        with pytest.raises(urllib.error.HTTPError) as http_err:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=5)
        assert http_err.value.code == 401

        # Authenticated request returns 200 with data_dir and matching server PID
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/health",
            headers={"X-MyTube-Token": token},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            assert resp.status == 200
            health = json.loads(resp.read().decode("utf-8"))
            assert health["app_version"] == APP_VERSION
            assert health["data_dir"] == str(ok_data)
            assert health["pid"] == ready_payload["pid"]

        # Shutdown cleanly via authenticated POST /api/shutdown
        shut_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/shutdown",
            method="POST",
            headers={"X-MyTube-Token": token},
        )
        with urllib.request.urlopen(shut_req, timeout=5) as resp:
            assert resp.status == 200

        proc.wait(timeout=10)
        assert proc.returncode == 0
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


def test_mpv_spawn_uses_breakaway_and_falls_back_on_access_denied(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if sys.platform != "win32":
        pytest.skip("Windows-specific creationflags test")

    calls: list[int] = []

    class _FakeProc:
        pid = 4242

    def _fake_popen(cmd, **kwargs):
        flags = int(kwargs.get("creationflags", 0))
        calls.append(flags)
        if flags & CREATE_BREAKAWAY_FROM_JOB:
            raise PermissionError(13, "Access is denied", None, 5)
        return _FakeProc()

    monkeypatch.setattr(subprocess, "Popen", _fake_popen)
    proc = _spawn_mpv_process(["mpv.exe", "--", "demo.mp4"])
    assert proc.pid == 4242
    assert len(calls) == 2
    assert calls[0] & CREATE_BREAKAWAY_FROM_JOB
    assert not (calls[1] & CREATE_BREAKAWAY_FROM_JOB)
    assert calls[1] & subprocess.DETACHED_PROCESS
    assert calls[1] & subprocess.CREATE_NEW_PROCESS_GROUP
