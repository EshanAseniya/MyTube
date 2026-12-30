from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.db.history_repo import (
    compute_start_position,
    compute_watch_progress_state,
    list_view_history,
    update_playback_progress,
)
from backend.db.libraries_repo import create_library
from backend.db.schema import init_db
from backend.db.videos_repo import get_video, insert_scanned_video
from backend.player.interfaces import (
    ExitCallback,
    LaunchRequest,
    PlaybackSessionInfo,
    PlayResult,
    ProgressCallback,
    WindowSizeCallback,
)
from backend.player.manager import PlaybackManager
from backend.player.mpv_adapter import build_mpv_command, parse_mpv_ipc_message


@dataclass
class FakeSessionHandle:
    info: PlaybackSessionInfo
    request: LaunchRequest
    on_progress: ProgressCallback
    on_exit: ExitCallback
    thread: threading.Thread
    stop_event: threading.Event


class FakePlayerAdapter:
    def __init__(self, *, available: bool = True) -> None:
        self.available = available
        self.requests: list[LaunchRequest] = []
        self._lock = threading.Lock()
        self._sessions: dict[str, FakeSessionHandle] = {}
        self.shutdown_called = False
        self.threads_exited = True

    def check_available(self) -> tuple[bool, str | None]:
        if not self.available:
            return (False, "mpv binary not found in ./bin/mpv/mpv.exe")
        return (True, None)

    def launch(
        self,
        request: LaunchRequest,
        *,
        on_progress: ProgressCallback,
        on_exit: ExitCallback,
        on_window_size: WindowSizeCallback | None = None,
    ) -> PlayResult:
        if not self.available:
            return PlayResult(
                ok=False,
                error_code="binary_missing",
                error_message="mpv binary not found in ./bin/mpv/mpv.exe",
            )
        stop_event = threading.Event()
        info = PlaybackSessionInfo(
            session_id=request.session_id,
            library_id=request.library_id,
            video_id=request.video_id,
            history_id=request.history_id,
            pipe_name=request.pipe_name,
            pid=10000 + len(self.requests),
            start_position=request.start_position,
            current_position=request.start_position,
            duration=request.duration,
            watch_status="in_progress",
            active=True,
            started_at="2026-12-30T00:00:00+00:00",
        )

        def _worker() -> None:
            while not stop_event.is_set():
                stop_event.wait(0.02)
            with self._lock:
                handle = self._sessions.pop(request.session_id, None)
            final_pos = handle.info.current_position if handle else request.start_position
            on_exit(final_pos, request.duration, False)

        thread = threading.Thread(target=_worker, daemon=True)
        handle = FakeSessionHandle(
            info=info,
            request=request,
            on_progress=on_progress,
            on_exit=on_exit,
            thread=thread,
            stop_event=stop_event,
        )
        with self._lock:
            self.requests.append(request)
            self._sessions[request.session_id] = handle
        thread.start()
        return PlayResult(ok=True, session=info)

    def emit_progress(
        self,
        session_id: str,
        pos: float,
        duration: float | None = None,
        eof: bool = False,
    ) -> None:
        with self._lock:
            handle = self._sessions.get(session_id)
            assert handle is not None
            handle.info = PlaybackSessionInfo(
                session_id=handle.info.session_id,
                library_id=handle.info.library_id,
                video_id=handle.info.video_id,
                history_id=handle.info.history_id,
                pipe_name=handle.info.pipe_name,
                pid=handle.info.pid,
                start_position=handle.info.start_position,
                current_position=pos,
                duration=duration if duration is not None else handle.info.duration,
                watch_status="watched" if eof else "in_progress",
                active=True,
                started_at=handle.info.started_at,
            )
            cb = handle.on_progress
            dur = handle.info.duration
        cb(pos, dur, eof)

    def close_session(
        self,
        session_id: str,
        final_pos: float | None,
        duration: float | None = None,
        eof: bool = False,
    ) -> None:
        with self._lock:
            handle = self._sessions.pop(session_id, None)
        assert handle is not None
        handle.stop_event.set()
        handle.thread.join(timeout=1.0)
        handle.on_exit(final_pos, duration if duration is not None else handle.info.duration, eof)

    def list_active_sessions(
        self,
        library_id: int | None = None,
    ) -> list[PlaybackSessionInfo]:
        with self._lock:
            items = [h.info for h in self._sessions.values()]
        if library_id is not None:
            return [s for s in items if s.library_id == library_id]
        return items

    def shutdown(self, *, terminate_processes: bool = False) -> None:
        self.shutdown_called = True
        with self._lock:
            handles = list(self._sessions.values())
        for h in handles:
            h.stop_event.set()
        for h in handles:
            h.thread.join(timeout=1.0)
            if h.thread.is_alive():
                self.threads_exited = False


def _seed_video(
    db_path: Path,
    library_id: int,
    file_path: Path,
    *,
    title: str,
    duration: float | None = 120.0,
) -> int:
    if not file_path.exists():
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_bytes(b"fake-video-bytes")
    return insert_scanned_video(
        db_path,
        library_id=library_id,
        folder_id=None,
        file_path=str(file_path),
        filename=file_path.name,
        title=title,
        fingerprint=f"fp-{library_id}-{file_path.name}",
        file_size=file_path.stat().st_size,
        mtime=file_path.stat().st_mtime,
        duration=duration,
        width=1280,
        height=720,
        video_codec="h264",
        audio_codec="aac",
    )


def test_build_mpv_command_flags() -> None:
    cmd = build_mpv_command(
        Path("bin/mpv/mpv.exe"),
        Path("videos/movie.mkv"),
        pipe_name=r"\\.\pipe\mytube-mpv-abc",
        start_position=0.0,
        title="Test Movie",
    )
    assert "--input-ipc-server=\\\\.\\pipe\\mytube-mpv-abc" in cmd
    assert "--resume-playback=no" in cmd
    assert "--save-position-on-quit=no" in cmd
    assert "--force-window=immediate" in cmd
    assert "--force-media-title=Test Movie" in cmd
    assert not any(arg.startswith("--start=") for arg in cmd)
    assert cmd[-2:] == ["--", str(Path("videos/movie.mkv"))]

    resume_cmd = build_mpv_command(
        Path("bin/mpv/mpv.exe"),
        Path("videos/movie.mkv"),
        pipe_name=r"\\.\pipe\mytube-mpv-def",
        start_position=42.567,
        extra_args=("--vo=null", "--ao=null"),
    )
    assert "--start=42.57" in resume_cmd
    assert "--force-window=immediate" not in resume_cmd
    assert "--vo=null" in resume_cmd
    assert "--ao=null" in resume_cmd


def test_parse_mpv_ipc_message() -> None:
    upd = parse_mpv_ipc_message(
        '{"event":"property-change","id":1,"name":"time-pos","data":12.75}'
    )
    assert upd is not None and upd.time_pos == 12.75 and upd.duration is None

    upd_dur = parse_mpv_ipc_message(
        '{"event":"property-change","id":2,"name":"duration","data":95.2}'
    )
    assert upd_dur is not None and upd_dur.duration == 95.2

    upd_eof = parse_mpv_ipc_message(
        '{"event":"property-change","id":3,"name":"eof-reached","data":true}'
    )
    assert upd_eof is not None and upd_eof.eof_reached is True

    upd_end = parse_mpv_ipc_message('{"event":"end-file","reason":"eof"}')
    assert upd_end is not None and upd_end.eof_reached is True
    assert parse_mpv_ipc_message('{"event":"end-file","reason":"quit"}') is None

    upd_r101 = parse_mpv_ipc_message(
        '{"data":180.0,"request_id":101,"error":"success"}'
    )
    assert upd_r101 is not None and upd_r101.duration == 180.0

    upd_r102 = parse_mpv_ipc_message(
        '{"data":0.0,"request_id":102,"error":"success"}'
    )
    assert upd_r102 is not None and upd_r102.time_pos == 0.0

    assert parse_mpv_ipc_message("not-json") is None
    assert parse_mpv_ipc_message('{"event":"property-change","name":"time-pos","data":null}') is None
    assert parse_mpv_ipc_message('{"event":"property-change","name":"time-pos","data":true}') is None
    assert parse_mpv_ipc_message('{"event":"property-change","name":"time-pos","data":-5}') is None
    assert parse_mpv_ipc_message('{"event":"property-change","name":"duration","data":0}') is None
    assert parse_mpv_ipc_message('{"data":NaN,"request_id":102,"error":"success"}') is None


def test_watch_progress_thresholds_and_start_position() -> None:
    assert compute_watch_progress_state(50.0, 100.0) == (50.0, "in_progress")
    assert compute_watch_progress_state(89.9, 100.0) == (89.9, "in_progress")
    assert compute_watch_progress_state(90.0, 100.0) == (90.0, "watched")
    # Within 10s of end on >15s video promotes to watched.
    assert compute_watch_progress_state(111.0, 120.0) == (111.0, "watched")
    assert compute_watch_progress_state(115.0, 200.0) == (115.0, "in_progress")
    # Short clip (<= 15s) does NOT falsely promote at pos=1s even though remaining <= 10s.
    assert compute_watch_progress_state(1.0, 6.0) == (1.0, "in_progress")
    assert compute_watch_progress_state(5.5, 6.0) == (5.5, "watched")
    # EOF always promotes to watched and snaps position to duration.
    assert compute_watch_progress_state(3.2, 6.0, eof_reached=True) == (6.0, "watched")

    assert compute_start_position(35.5, 120.0, "in_progress") == 35.5
    assert compute_start_position(35.5, 120.0, "in_progress", from_start=True) == 0.0
    assert compute_start_position(35.5, 120.0, "watched") == 0.0
    assert compute_start_position(112.0, 120.0, "in_progress") == 0.0
    assert compute_start_position(0.0, 120.0, "unwatched") == 0.0


def test_concurrent_multi_window_pipe_isolation_and_progress(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    adapter = FakePlayerAdapter()
    app = create_app(
        bin_dir=tmp_path / "bin",
        cache_dir=tmp_path / "cache",
        db_path=db_path,
        player_adapter=adapter,
    )
    lib = create_library(db_path, name="Films", folders=[str(tmp_path / "vids")])
    v1 = _seed_video(db_path, lib.id, tmp_path / "vids" / "one.mp4", title="One", duration=120.0)
    v2 = _seed_video(db_path, lib.id, tmp_path / "vids" / "two.mp4", title="Two", duration=60.0)

    with TestClient(app) as client:
        r1 = client.post(f"/api/libraries/{lib.id}/videos/{v1}/play", json={})
        r2 = client.post(f"/api/libraries/{lib.id}/videos/{v2}/play", json={})
        assert r1.status_code == 200
        assert r2.status_code == 200

        s1 = r1.json()["session"]
        s2 = r2.json()["session"]
        assert s1["pipe_name"].startswith(r"\\.\pipe\mytube-mpv-")
        assert s2["pipe_name"].startswith(r"\\.\pipe\mytube-mpv-")
        assert s1["pipe_name"] != s2["pipe_name"]
        assert s1["session_id"] != s2["session_id"]

        sessions_resp = client.get(f"/api/libraries/{lib.id}/player/sessions")
        assert sessions_resp.status_code == 200
        assert len(sessions_resp.json()) == 2

        adapter.emit_progress(s1["session_id"], 45.0, 120.0, False)
        adapter.emit_progress(s2["session_id"], 55.0, 60.0, False)

        v1_row = get_video(db_path, lib.id, v1)
        v2_row = get_video(db_path, lib.id, v2)
        assert v1_row is not None and v1_row.resume_position == 45.0 and v1_row.watch_status == "in_progress"
        assert v2_row is not None and v2_row.resume_position == 55.0 and v2_row.watch_status == "watched"

        adapter.close_session(s1["session_id"], 48.0, 120.0, False)
        sessions_after = client.get(f"/api/libraries/{lib.id}/player/sessions").json()
        assert len(sessions_after) == 1

        history = client.get(f"/api/libraries/{lib.id}/history").json()
        assert len(history) == 2
        by_video = {h["video_id"]: h for h in history}
        assert by_video[v1]["ended_at"] is not None
        assert by_video[v1]["position_seconds"] == 48.0
        assert by_video[v2]["ended_at"] is None
        assert by_video[v2]["position_seconds"] == 55.0

        # Resuming v1 should pass --start=48.0; from_start=True passes 0.0.
        r1_resume = client.post(f"/api/libraries/{lib.id}/videos/{v1}/play", json={})
        assert r1_resume.status_code == 200
        assert r1_resume.json()["session"]["start_position"] == 48.0

        r1_restart = client.post(
            f"/api/libraries/{lib.id}/videos/{v1}/play",
            json={"from_start": True},
        )
        assert r1_restart.status_code == 200
        assert r1_restart.json()["session"]["start_position"] == 0.0

    assert adapter.shutdown_called is True
    assert adapter.threads_exited is True


def test_two_library_history_isolation_and_crud(tmp_path: Path) -> None:
    db_path = tmp_path / "iso.db"
    adapter = FakePlayerAdapter()
    app = create_app(
        bin_dir=tmp_path / "bin",
        cache_dir=tmp_path / "cache",
        db_path=db_path,
        player_adapter=adapter,
    )
    lib_a = create_library(db_path, name="LibA", folders=[str(tmp_path / "a")])
    lib_b = create_library(db_path, name="LibB", folders=[str(tmp_path / "b")])
    va = _seed_video(db_path, lib_a.id, tmp_path / "a" / "alpha.mp4", title="Alpha Clip")
    vb = _seed_video(db_path, lib_b.id, tmp_path / "b" / "beta.mp4", title="Beta Clip")

    with TestClient(app) as client:
        assert client.post(f"/api/libraries/{lib_a.id}/videos/{va}/play").status_code == 200
        assert client.post(f"/api/libraries/{lib_b.id}/videos/{vb}/play").status_code == 200

        # Cross-library play attempt returns 404.
        cross_play = client.post(f"/api/libraries/{lib_a.id}/videos/{vb}/play")
        assert cross_play.status_code == 404
        assert cross_play.json()["detail"]["code"] == "video_not_found"

        hist_a = client.get(f"/api/libraries/{lib_a.id}/history").json()
        hist_b = client.get(f"/api/libraries/{lib_b.id}/history").json()
        assert len(hist_a) == 1 and hist_a[0]["video_title"] == "Alpha Clip"
        assert len(hist_b) == 1 and hist_b[0]["video_title"] == "Beta Clip"

        # Search only matches inside library.
        assert client.get(f"/api/libraries/{lib_a.id}/history?q=Beta").json() == []
        assert len(client.get(f"/api/libraries/{lib_a.id}/history?q=Alpha").json()) == 1

        # Cross-library delete returns 404 and leaves lib_b untouched.
        assert client.delete(f"/api/libraries/{lib_a.id}/history/{hist_b[0]['id']}").status_code == 404
        assert len(client.get(f"/api/libraries/{lib_b.id}/history").json()) == 1

        # Clear lib_a leaves lib_b untouched.
        cleared = client.delete(f"/api/libraries/{lib_a.id}/history")
        assert cleared.status_code == 200
        assert cleared.json()["deleted_count"] == 1
        assert client.get(f"/api/libraries/{lib_a.id}/history").json() == []
        assert len(client.get(f"/api/libraries/{lib_b.id}/history").json()) == 1


def test_player_error_codes_binary_and_file_missing(tmp_path: Path) -> None:
    db_path = tmp_path / "errs.db"
    adapter = FakePlayerAdapter(available=False)
    app = create_app(
        bin_dir=tmp_path / "empty_bin",
        cache_dir=tmp_path / "cache",
        db_path=db_path,
        player_adapter=adapter,
    )
    lib = create_library(db_path, name="ErrLib", folders=[str(tmp_path / "v")])
    existing_vid = _seed_video(db_path, lib.id, tmp_path / "v" / "ok.mp4", title="Exists")
    missing_path = tmp_path / "v" / "gone.mp4"
    missing_vid = _seed_video(db_path, lib.id, missing_path, title="Gone")
    missing_path.unlink()

    with TestClient(app) as client:
        r_bin = client.post(f"/api/libraries/{lib.id}/videos/{existing_vid}/play")
        assert r_bin.status_code == 503
        assert r_bin.json()["detail"]["code"] == "binary_missing"

        r_file = client.post(f"/api/libraries/{lib.id}/videos/{missing_vid}/play")
        assert r_file.status_code == 409
        assert r_file.json()["detail"]["code"] == "file_missing"

        r_404 = client.post(f"/api/libraries/{lib.id}/videos/99999/play")
        assert r_404.status_code == 404
        assert r_404.json()["detail"]["code"] == "video_not_found"

        # No spurious history rows created for failed launches.
        assert list_view_history(db_path, lib.id) == []


def test_graceful_shutdown_flushes_ended_at_promptly(tmp_path: Path) -> None:
    db_path = tmp_path / "shutdown.db"
    init_db(db_path)
    adapter = FakePlayerAdapter()
    manager = PlaybackManager(db_path=db_path, adapter=adapter)
    lib = create_library(db_path, name="ShutLib", folders=[str(tmp_path / "v")])
    vid = _seed_video(db_path, lib.id, tmp_path / "v" / "clip.mp4", title="Clip", duration=100.0)

    res = manager.play_video(lib.id, vid)
    assert res.ok and res.session is not None
    adapter.emit_progress(res.session.session_id, 22.0, 100.0, False)

    t0 = time.monotonic()
    manager.shutdown()
    elapsed = time.monotonic() - t0
    assert elapsed < 1.0
    assert adapter.threads_exited is True

    entries = list_view_history(db_path, lib.id)
    assert len(entries) == 1
    assert entries[0].ended_at is not None
    assert entries[0].position_seconds == 22.0

    # Updating deleted/non-existent video returns None safely without raising.
    assert (
        update_playback_progress(
            db_path,
            library_id=lib.id,
            video_id=999999,
            history_id=999999,
            position_seconds=10.0,
            finished=True,
        )
        is None
    )
