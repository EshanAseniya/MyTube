from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.db.libraries_repo import create_library
from backend.db.schema import SCHEMA_VERSION, connect, init_db
from backend.db.settings_repo import (
    get_all_settings,
    get_default_settings,
    get_setting,
    update_settings,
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
    REQ_GET_FULLSCREEN,
    REQ_GET_MAXIMIZED,
    REQ_GET_OSD_HEIGHT,
    REQ_GET_OSD_WIDTH,
    build_mpv_command,
    parse_mpv_ipc_message,
)
from backend.system_dialogs import FolderPickerError


class RecordingPlayerAdapter:
    def __init__(self) -> None:
        self.requests: list[LaunchRequest] = []
        self.window_callbacks: list[WindowSizeCallback | None] = []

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
        self.window_callbacks.append(on_window_size)
        info = PlaybackSessionInfo(
            session_id=request.session_id,
            library_id=request.library_id,
            video_id=request.video_id,
            history_id=request.history_id,
            pipe_name=request.pipe_name,
            pid=4242,
            start_position=request.start_position,
            current_position=request.start_position,
            duration=request.duration,
            watch_status="in_progress",
            active=True,
            started_at="2026-12-30T00:00:00+00:00",
        )
        return PlayResult(ok=True, session=info)

    def list_active_sessions(
        self, library_id: int | None = None
    ) -> list[PlaybackSessionInfo]:
        return []

    def shutdown(self, *, terminate_processes: bool = False) -> None:
        return None


def _seed_video(db_path: Path, library_id: int, file_path: Path) -> int:
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_bytes(b"video-data")
    return insert_scanned_video(
        db_path,
        library_id=library_id,
        folder_id=None,
        file_path=str(file_path),
        filename=file_path.name,
        title=file_path.stem,
        fingerprint=f"fp-{file_path.name}",
        file_size=file_path.stat().st_size,
        mtime=file_path.stat().st_mtime,
        duration=120.0,
        width=1920,
        height=1080,
        video_codec="h264",
        audio_codec="aac",
    )


def test_folder_picker_endpoint_selected_cancelled_error_and_loopback(
    tmp_path: Path,
) -> None:
    app_ok = create_app(
        bin_dir=tmp_path / "bin",
        cache_dir=tmp_path / "cache",
        db_path=tmp_path / "ok.db",
        folder_picker=lambda initial: rf"D:\Selected\{initial or 'Root'}",
    )
    with TestClient(app_ok) as client:
        resp = client.post("/api/system/pick-folder", json={"initial_dir": "Movies"})
        assert resp.status_code == 200
        assert resp.json() == {"path": r"D:\Selected\Movies", "cancelled": False}

    app_cancel = create_app(
        bin_dir=tmp_path / "bin",
        cache_dir=tmp_path / "cache",
        db_path=tmp_path / "cancel.db",
        folder_picker=lambda _initial: None,
    )
    with TestClient(app_cancel) as client:
        resp = client.post("/api/system/pick-folder", json={})
        assert resp.status_code == 200
        assert resp.json() == {"path": None, "cancelled": True}

    def _boom(_initial: str | None) -> str | None:
        raise FolderPickerError("No display available")

    app_err = create_app(
        bin_dir=tmp_path / "bin",
        cache_dir=tmp_path / "cache",
        db_path=tmp_path / "err.db",
        folder_picker=_boom,
    )
    with TestClient(app_err) as client:
        resp = client.post("/api/system/pick-folder")
        assert resp.status_code == 503
        assert resp.json()["detail"]["code"] == "picker_unavailable"

    client_remote = TestClient(app_ok, client=("192.168.1.25", 50000))
    assert client_remote.post("/api/system/pick-folder").status_code == 403


def test_schema_migration_v3_to_v4_creates_app_settings(tmp_path: Path) -> None:
    db_path = tmp_path / "v3.db"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """
            CREATE TABLE libraries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                auto_seed_channel INTEGER NOT NULL DEFAULT 0,
                auto_seed_category INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE videos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                library_id INTEGER NOT NULL,
                file_path TEXT NOT NULL,
                filename TEXT NOT NULL,
                title TEXT NOT NULL,
                thumb_version INTEGER NOT NULL DEFAULT 1,
                preview_version INTEGER NOT NULL DEFAULT 1
            )
            """
        )
        conn.execute(
            "INSERT INTO libraries (name, created_at, updated_at) VALUES ('KeepMe', 't', 't')"
        )
        conn.execute("PRAGMA user_version = 3")
        conn.commit()
    finally:
        conn.close()

    init_db(db_path)

    conn = connect(db_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert "app_settings" in tables
        libs = conn.execute("SELECT name FROM libraries").fetchall()
        assert [row["name"] for row in libs] == ["KeepMe"]
    finally:
        conn.close()


def test_settings_api_defaults_persistence_validation_and_reset(tmp_path: Path) -> None:
    db_path = tmp_path / "settings.db"
    app = create_app(
        bin_dir=tmp_path / "bin",
        cache_dir=tmp_path / "cache",
        db_path=db_path,
    )
    expected_defaults = get_default_settings()

    with TestClient(app) as client:
        r_get = client.get("/api/settings")
        assert r_get.status_code == 200
        assert r_get.json()["settings"] == expected_defaults
        assert r_get.json()["defaults"] == expected_defaults
        assert r_get.json()["settings"]["appearance.font_scale"] == 100
        assert r_get.json()["settings"]["appearance.reduce_motion"] is False
        assert r_get.json()["settings"]["appearance.library_card_size"] == "md"
        assert r_get.json()["settings"]["app.remember_window_size"] is True
        assert r_get.json()["settings"]["app.window_width"] == 1280
        assert r_get.json()["settings"]["app.window_height"] == 800
        assert r_get.json()["settings"]["app.start_on_login"] is False
        assert r_get.json()["settings"]["media.previews_enabled"] is True
        assert r_get.json()["settings"]["media.hardware_accel"] == "auto"
        assert r_get.json()["settings"]["media.preview_quality"] == "high"

        r_enc = client.get("/api/settings/encoder")
        assert r_enc.status_code == 200
        assert "label" in r_enc.json()
        assert r_enc.json()["mode"] == "auto"

        r_patch = client.patch(
            "/api/settings",
            json={
                "settings": {
                    "appearance.theme": "light",
                    "appearance.font_scale": 115,
                    "appearance.grid_columns": 6,
                    "appearance.reduce_motion": True,
                    "appearance.library_card_size": "lg",
                    "app.window_width": 1440,
                    "app.window_height": 900,
                    "playback.default_click_action": "resume",
                    "player.window_width": 1280,
                    "player.window_height": 720,
                    "media.previews_enabled": False,
                    "media.hardware_accel": "cpu",
                    "media.preview_quality": "ultra",
                }
            },
        )
        assert r_patch.status_code == 200
        updated = r_patch.json()["settings"]
        assert updated["appearance.theme"] == "light"
        assert updated["appearance.font_scale"] == 115
        assert updated["appearance.grid_columns"] == 6
        assert updated["appearance.reduce_motion"] is True
        assert updated["appearance.library_card_size"] == "lg"
        assert updated["app.window_width"] == 1440
        assert updated["app.window_height"] == 900
        assert updated["playback.default_click_action"] == "resume"
        assert updated["player.window_width"] == 1280
        assert updated["player.window_height"] == 720
        assert updated["media.previews_enabled"] is False
        assert updated["media.hardware_accel"] == "cpu"
        assert updated["media.preview_quality"] == "ultra"

        # Invalid patches must fail atomically (422) with zero partial writes.
        invalid_cases = [
            {"unknown.key": True},
            {"media.previews_enabled": "yes"},
            {"media.previews_enabled": 0},
            {"media.hardware_accel": "nvenc"},
            {"media.hardware_accel": True},
            {"media.preview_quality": "4k"},
            {"media.preview_quality": 720},
            {"appearance.font_scale": True},
            {"appearance.font_scale": 80},
            {"appearance.font_scale": 135},
            {"appearance.font_scale": "110"},
            {"app.remember_window_size": "yes"},
            {"app.start_on_login": "yes"},
            {"app.start_on_login": 1},
            {"app.window_width": True},
            {"app.window_width": 500},
            {"app.window_width": 9000},
            {"app.window_height": 300},
            {"app.window_height": 9000},
            {"app.window_width": "1280"},
            {"appearance.grid_columns": True},
            {"appearance.grid_columns": 1},
            {"appearance.grid_columns": 9},
            {"appearance.sidebar_collapsed": "yes"},
            {"appearance.reduce_motion": "yes"},
            {"appearance.reduce_motion": 1},
            {"appearance.library_card_size": "xl"},
            {"appearance.library_card_size": "medium"},
            {"appearance.library_card_size": 2},
            {"appearance.library_card_size": True},
            {"playback.default_click_action": "autoplay"},
            {"player.window_width": 100},
            {"appearance.theme": "light", "player.window_height": 99999},
        ]
        for bad in invalid_cases:
            r_bad = client.patch("/api/settings", json={"settings": bad})
            assert r_bad.status_code == 422, f"Expected 422 for {bad}"

        assert get_setting(db_path, "player.window_height") == 720
        assert get_setting(db_path, "appearance.font_scale") == 115
        assert get_setting(db_path, "appearance.library_card_size") == "lg"
        assert get_setting(db_path, "app.window_width") == 1440
        assert get_setting(db_path, "app.window_height") == 900
        assert get_all_settings(db_path)["appearance.grid_columns"] == 6

        # POST /api/settings/window (sendBeacon target) saves, validates, and respects toggle.
        r_win = client.post(
            "/api/settings/window",
            json={"width": 1320, "height": 860},
        )
        assert r_win.status_code == 200
        assert r_win.json()["saved"] is True
        assert r_win.json()["settings"]["app.window_width"] == 1320
        assert r_win.json()["settings"]["app.window_height"] == 860

        r_win_bad = client.post(
            "/api/settings/window",
            json={"width": 400, "height": 300},
        )
        assert r_win_bad.status_code == 422

        client.patch(
            "/api/settings",
            json={"settings": {"app.remember_window_size": False}},
        )
        r_win_skip = client.post(
            "/api/settings/window",
            json={"width": 1500, "height": 920},
        )
        assert r_win_skip.status_code == 200
        assert r_win_skip.json()["saved"] is False
        assert get_setting(db_path, "app.window_width") == 1320
        assert get_setting(db_path, "app.window_height") == 860

        # Non-loopback client rejected.
        client_remote = TestClient(app, client=("192.168.1.40", 51234))
        assert (
            client_remote.post(
                "/api/settings/window",
                json={"width": 1200, "height": 780},
            ).status_code
            == 403
        )

        # Targeted reset restores only selected keys.
        r_reset_one = client.post(
            "/api/settings/reset",
            json={
                "keys": [
                    "appearance.grid_columns",
                    "appearance.font_scale",
                    "appearance.reduce_motion",
                    "appearance.library_card_size",
                    "app.window_width",
                    "app.window_height",
                    "media.previews_enabled",
                ]
            },
        )
        assert r_reset_one.status_code == 200
        assert r_reset_one.json()["settings"]["appearance.grid_columns"] == 4
        assert r_reset_one.json()["settings"]["appearance.font_scale"] == 100
        assert r_reset_one.json()["settings"]["appearance.reduce_motion"] is False
        assert r_reset_one.json()["settings"]["appearance.library_card_size"] == "md"
        assert r_reset_one.json()["settings"]["app.window_width"] == 1280
        assert r_reset_one.json()["settings"]["app.window_height"] == 800
        assert r_reset_one.json()["settings"]["media.previews_enabled"] is True
        assert r_reset_one.json()["settings"]["appearance.theme"] == "light"

        # Full reset restores all keys to defaults.
        r_reset_all = client.post("/api/settings/reset", json={})
        assert r_reset_all.status_code == 200
        assert r_reset_all.json()["settings"] == expected_defaults


def test_mpv_command_geometry_autofit_and_input_conf_flags() -> None:
    conf_path = Path("cache/mpv/input.conf")
    cmd = build_mpv_command(
        Path("bin/mpv/mpv.exe"),
        Path("videos/sample.mkv"),
        pipe_name=r"\\.\pipe\mytube-mpv-1",
        window_geometry="1280x720",
        autofit_larger="85%x85%",
        input_conf_path=conf_path,
    )
    assert "--geometry=1280x720" in cmd
    assert "--autofit-larger=85%x85%" in cmd
    assert f"--input-conf={conf_path}" in cmd

    null_cmd = build_mpv_command(
        Path("bin/mpv/mpv.exe"),
        Path("videos/sample.mkv"),
        pipe_name=r"\\.\pipe\mytube-mpv-2",
        window_geometry="1280x720",
        autofit_larger="85%x85%",
        input_conf_path=conf_path,
        extra_args=("--vo=null", "--ao=null"),
    )
    assert not any(a.startswith("--geometry=") for a in null_cmd)
    assert not any(a.startswith("--autofit-larger=") for a in null_cmd)
    assert not any(a.startswith("--input-conf=") for a in null_cmd)


def test_parse_mpv_ipc_window_size_and_state_properties() -> None:
    w_ev = parse_mpv_ipc_message(
        '{"event":"property-change","name":"osd-width","data":1280}'
    )
    assert w_ev is not None and w_ev.osd_width == 1280

    h_ev = parse_mpv_ipc_message(
        '{"event":"property-change","name":"osd-height","data":720.4}'
    )
    assert h_ev is not None and h_ev.osd_height == 720

    fs_ev = parse_mpv_ipc_message(
        '{"event":"property-change","name":"fullscreen","data":true}'
    )
    assert fs_ev is not None and fs_ev.fullscreen is True

    max_ev = parse_mpv_ipc_message(
        '{"event":"property-change","name":"window-maximized","data":true}'
    )
    assert max_ev is not None and max_ev.window_maximized is True

    min_ev = parse_mpv_ipc_message(
        '{"event":"property-change","name":"window-minimized","data":false}'
    )
    assert min_ev is not None and min_ev.window_minimized is False

    assert (
        parse_mpv_ipc_message(
            f'{{"request_id":{REQ_GET_OSD_WIDTH},"error":"success","data":960}}'
        ).osd_width
        == 960
    )
    assert (
        parse_mpv_ipc_message(
            f'{{"request_id":{REQ_GET_OSD_HEIGHT},"error":"success","data":540}}'
        ).osd_height
        == 540
    )
    assert (
        parse_mpv_ipc_message(
            f'{{"request_id":{REQ_GET_FULLSCREEN},"error":"success","data":false}}'
        ).fullscreen
        is False
    )
    assert (
        parse_mpv_ipc_message(
            f'{{"request_id":{REQ_GET_MAXIMIZED},"error":"success","data":true}}'
        ).window_maximized
        is True
    )

    assert parse_mpv_ipc_message('{"event":"property-change","name":"osd-width","data":0}') is None
    assert parse_mpv_ipc_message('{"event":"property-change","name":"osd-height","data":true}') is None
    assert parse_mpv_ipc_message('{"event":"property-change","name":"fullscreen","data":"yes"}') is None


def test_playback_manager_persists_global_window_size_and_input_conf(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "mgr.db"
    cache_dir = tmp_path / "cache"
    init_db(db_path)
    lib = create_library(db_path, name="TestLib", folders=[str(tmp_path / "v")])
    vid = _seed_video(db_path, lib.id, tmp_path / "v" / "movie.mp4")

    adapter = RecordingPlayerAdapter()
    manager = PlaybackManager(db_path=db_path, adapter=adapter, cache_dir=cache_dir)

    res = manager.play_video(lib.id, vid)
    assert res.ok
    req = adapter.requests[0]
    assert req.window_geometry == "960x540"
    assert req.autofit_larger == "85%x85%"
    assert req.input_conf_path is not None
    assert req.input_conf_path.is_file()
    conf_text = req.input_conf_path.read_text(encoding="utf-8")
    assert conf_text == DEFAULT_MPV_INPUT_CONF
    assert "MBTN_LEFT_DBL cycle pause" in conf_text

    # Firing on_window_size updates global settings when remember_window_size=True.
    cb = adapter.window_callbacks[0]
    assert cb is not None
    cb(1366, 768)
    assert get_setting(db_path, "player.window_width") == 1366
    assert get_setting(db_path, "player.window_height") == 768

    # Next launch uses updated global window size.
    res2 = manager.play_video(lib.id, vid)
    assert res2.ok
    assert adapter.requests[1].window_geometry == "1366x768"

    # Disabling remember_window_size prevents overwrites; disabling double_click_pause omits input.conf.
    update_settings(
        db_path,
        {
            "player.remember_window_size": False,
            "player.double_click_pause": False,
        },
    )
    res3 = manager.play_video(lib.id, vid)
    assert res3.ok
    assert adapter.requests[2].input_conf_path is None
    cb3 = adapter.window_callbacks[2]
    assert cb3 is not None
    cb3(1920, 1080)
    assert get_setting(db_path, "player.window_width") == 1366
    assert get_setting(db_path, "player.window_height") == 768


def test_windows_startup_setting_mocked_sync_error_and_reset(tmp_path: Path) -> None:
    from backend.windows_startup import WindowsStartupError

    sync_calls: list[bool] = []
    should_fail = False

    def _mock_sync(enabled: bool) -> None:
        if should_fail:
            raise WindowsStartupError("Simulated registry access error")
        sync_calls.append(enabled)

    db_path = tmp_path / "startup_settings.db"
    app = create_app(
        bin_dir=tmp_path / "bin",
        cache_dir=tmp_path / "cache",
        db_path=db_path,
        startup_sync_fn=_mock_sync,
    )

    with TestClient(app) as client:
        # Default is False, and resetting while False does not touch the OS.
        assert client.get("/api/settings").json()["settings"]["app.start_on_login"] is False
        assert client.post("/api/settings/reset", json={}).status_code == 200
        assert sync_calls == []

        # Invalid value fails validation (422) before calling OS sync.
        r_bad = client.patch("/api/settings", json={"settings": {"app.start_on_login": "true"}})
        assert r_bad.status_code == 422
        assert sync_calls == []

        # Enabling calls startup_sync_fn(True) and persists True.
        r_on = client.patch("/api/settings", json={"settings": {"app.start_on_login": True}})
        assert r_on.status_code == 200
        assert r_on.json()["settings"]["app.start_on_login"] is True
        assert sync_calls == [True]

        # OS failure returns 503 and does not overwrite persisted setting.
        should_fail = True
        r_fail = client.patch("/api/settings", json={"settings": {"app.start_on_login": False}})
        assert r_fail.status_code == 503
        assert get_setting(db_path, "app.start_on_login") is True
        should_fail = False

        # Resetting while enabled calls startup_sync_fn(False) and restores default False.
        r_reset = client.post("/api/settings/reset", json={"keys": ["app.start_on_login"]})
        assert r_reset.status_code == 200
        assert r_reset.json()["settings"]["app.start_on_login"] is False
        assert sync_calls == [True, False]


def test_windows_startup_helper_builds_command_and_uses_mocked_winreg(
    tmp_path: Path,
) -> None:
    import sys
    from types import SimpleNamespace
    from unittest.mock import patch

    from backend import windows_startup

    pyw = tmp_path / ".venv" / "Scripts" / "pythonw.exe"
    pyw.parent.mkdir(parents=True)
    pyw.write_bytes(b"stub")
    launcher_pyw = tmp_path / "scripts" / "launch.pyw"
    launcher_pyw.parent.mkdir(parents=True)
    launcher_pyw.write_text("# stub\n", encoding="utf-8")

    cmd = windows_startup.build_startup_command(tmp_path)
    assert cmd == f'"{pyw}" "{launcher_pyw}" --no-browser'

    store: dict[str, tuple[int, str]] = {}

    class _FakeKey:
        def __enter__(self) -> _FakeKey:
            return self

        def __exit__(self, *_a: object) -> None:
            return None

    def _open_key(root: object, path: str, reserved: int, access: int) -> _FakeKey:
        assert root == "HKCU"
        assert path == windows_startup.STARTUP_RUN_KEY_PATH
        assert reserved == 0
        assert access == 2
        return _FakeKey()

    def _set_value_ex(_key: object, name: str, _res: int, reg_type: int, value: str) -> None:
        store[name] = (reg_type, value)

    def _delete_value(_key: object, name: str) -> None:
        if name not in store:
            raise FileNotFoundError(name)
        del store[name]

    fake_winreg = SimpleNamespace(
        HKEY_CURRENT_USER="HKCU",
        KEY_SET_VALUE=2,
        REG_SZ=1,
        OpenKey=_open_key,
        SetValueEx=_set_value_ex,
        DeleteValue=_delete_value,
    )

    with (
        patch.object(windows_startup.os, "name", "nt"),
        patch.dict(sys.modules, {"winreg": fake_winreg}),
    ):
        windows_startup.set_windows_startup_enabled(True, root_dir=tmp_path)
        assert store[windows_startup.STARTUP_VALUE_NAME] == (1, cmd)

        windows_startup.set_windows_startup_enabled(False, root_dir=tmp_path)
        assert windows_startup.STARTUP_VALUE_NAME not in store

        # Idempotent disable when already absent.
        windows_startup.set_windows_startup_enabled(False, root_dir=tmp_path)


def test_orphaned_cache_scan_and_cleanup_preserves_referenced_runtime_and_active(
    tmp_path: Path, monkeypatch
) -> None:
    from backend.db.videos_repo import set_video_preview_ready, set_video_thumb_path

    db_path = tmp_path / "orphans.db"
    cache_dir = tmp_path / ".cache"
    init_db(db_path)

    video_root = tmp_path / "videos"
    lib_a = create_library(db_path, name="Alpha", folders=[str(video_root)])
    lib_b = create_library(db_path, name="BetaActive", folders=[str(video_root)])

    src_video = video_root / "clip.mp4"
    vid_a = _seed_video(db_path, lib_a.id, src_video)

    # Active referenced thumb (custom-picked layout) & preview
    ref_thumb_rel = f"{lib_a.id}/thumbs/{vid_a}.jpg"
    ref_prev_rel = f"{lib_a.id}/previews/{vid_a}.mp4"
    ref_thumb = cache_dir / ref_thumb_rel
    ref_prev = cache_dir / ref_prev_rel
    ref_thumb.parent.mkdir(parents=True, exist_ok=True)
    ref_prev.parent.mkdir(parents=True, exist_ok=True)
    ref_thumb.write_bytes(b"KEEP_THUMB")
    ref_prev.write_bytes(b"KEEP_PREVIEW")
    set_video_thumb_path(db_path, library_id=lib_a.id, video_id=vid_a, thumb_path=ref_thumb_rel)
    set_video_preview_ready(db_path, library_id=lib_a.id, video_id=vid_a, preview_path=ref_prev_rel)

    # Orphaned files inside active library Alpha
    orphan_files_a = [
        cache_dir / f"{lib_a.id}/thumbs/999.jpg",
        cache_dir / f"{lib_a.id}/thumbs/{vid_a}.tmp.jpg",
        cache_dir / f"{lib_a.id}/previews/{vid_a}.webm",
        cache_dir / f"{lib_a.id}/previews/999.mp4",
        cache_dir / f"{lib_a.id}/thumbs/candidates/{vid_a}/frame_0.jpg",
    ]
    for p in orphan_files_a:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"ORPHAN_A")

    # Orphaned deleted-library directory .cache/999/
    orphan_lib_dir = cache_dir / "999"
    orphan_lib_files = [
        orphan_lib_dir / "thumbs/1.jpg",
        orphan_lib_dir / "previews/1.mp4",
        orphan_lib_dir / "thumbs/candidates/1/frame_0.jpg",
    ]
    for p in orphan_lib_files:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"ORPHAN_LIB")

    # Unreferenced file inside BetaActive (must be skipped while active job runs)
    beta_stale = cache_dir / f"{lib_b.id}/thumbs/stale.jpg"
    beta_stale.parent.mkdir(parents=True, exist_ok=True)
    beta_stale.write_bytes(b"IN_FLIGHT")

    # Runtime entries that must never be scanned or deleted
    mpv_conf = cache_dir / "mpv/input.conf"
    browser_pref = cache_dir / "browser-profile/Preferences"
    pid_file = cache_dir / "mytube-server.pid"
    mpv_conf.parent.mkdir(parents=True, exist_ok=True)
    browser_pref.parent.mkdir(parents=True, exist_ok=True)
    mpv_conf.write_text("mpv", encoding="utf-8")
    browser_pref.write_text("{}", encoding="utf-8")
    pid_file.write_text("42", encoding="utf-8")

    expected_orphan_count = len(orphan_files_a) + len(orphan_lib_files)
    expected_bytes = sum(p.stat().st_size for p in orphan_files_a + orphan_lib_files)

    app = create_app(
        bin_dir=tmp_path / "bin",
        cache_dir=cache_dir,
        db_path=db_path,
    )
    monkeypatch.setattr(app.state.scan_manager, "active_library_ids", lambda: {lib_b.id})

    with TestClient(app) as client:
        stats = client.get("/api/settings/cache/orphans").json()
        assert stats["orphan_file_count"] == expected_orphan_count
        assert stats["orphan_library_dir_count"] == 1
        assert stats["reclaimable_bytes"] == expected_bytes
        assert stats["skipped_active_libraries"] == [lib_b.id]

        # Scan endpoint must be strictly read-only
        assert orphan_lib_dir.is_dir()
        assert all(p.is_file() for p in orphan_files_a)

        cleaned = client.post("/api/settings/cache/orphans/cleanup").json()
        assert cleaned["deleted_file_count"] == expected_orphan_count
        assert cleaned["deleted_dir_count"] >= 1
        assert cleaned["freed_bytes"] == expected_bytes
        assert cleaned["skipped_locked_count"] == 0
        assert cleaned["skipped_active_libraries"] == [lib_b.id]

        # Re-scan reports clean (aside from skipped active library)
        after = client.get("/api/settings/cache/orphans").json()
        assert after["orphan_file_count"] == 0
        assert after["orphan_library_dir_count"] == 0
        assert after["reclaimable_bytes"] == 0
        assert after["skipped_active_libraries"] == [lib_b.id]

    assert not orphan_lib_dir.exists()
    assert all(not p.exists() for p in orphan_files_a)
    assert not (cache_dir / f"{lib_a.id}/thumbs/candidates/{vid_a}").exists()
    assert ref_thumb.is_file()
    assert ref_prev.is_file()
    assert beta_stale.is_file()
    assert mpv_conf.is_file()
    assert browser_pref.is_file()
    assert pid_file.is_file()
    assert src_video.is_file()


def test_orphaned_cache_cleanup_skips_locked_files(
    tmp_path: Path, monkeypatch
) -> None:
    db_path = tmp_path / "locked.db"
    cache_dir = tmp_path / ".cache"
    init_db(db_path)

    locked_file = cache_dir / "777/thumbs/locked.jpg"
    free_file = cache_dir / "777/thumbs/free.jpg"
    locked_file.parent.mkdir(parents=True, exist_ok=True)
    locked_file.write_bytes(b"LOCKED")
    free_file.write_bytes(b"FREE")

    orig_unlink = Path.unlink

    def _mock_unlink(self: Path, *args, **kwargs):
        if self.name == "locked.jpg":
            raise PermissionError("File locked by another process")
        return orig_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", _mock_unlink)

    app = create_app(
        bin_dir=tmp_path / "bin",
        cache_dir=cache_dir,
        db_path=db_path,
    )
    with TestClient(app) as client:
        res = client.post("/api/settings/cache/orphans/cleanup")
        assert res.status_code == 200
        payload = res.json()
        assert payload["deleted_file_count"] == 1
        assert payload["freed_bytes"] == len(b"FREE")
        assert payload["skipped_locked_count"] == 1

    assert locked_file.is_file()
    assert not free_file.exists()
