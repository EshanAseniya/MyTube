from __future__ import annotations

import hashlib
import subprocess
import time
from pathlib import Path

import pytest

from backend.config import resolve_binary
from backend.db.history_repo import list_view_history
from backend.db.libraries_repo import create_library
from backend.db.schema import init_db
from backend.db.videos_repo import get_video, insert_scanned_video
from backend.player.manager import PlaybackManager
from backend.player.mpv_adapter import MpvPlayerAdapter


def _make_synthetic_clip(ffmpeg_path: str, out_path: Path, duration_sec: float) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [
            ffmpeg_path,
            "-nostdin",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=duration={duration_sec}:size=320x240:rate=24",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={duration_sec}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(out_path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"Synthetic clip generation failed: {proc.stderr}"


def test_live_mpv_two_window_named_pipe_ipc_and_resume(tmp_path: Path) -> None:
    ffmpeg_info = resolve_binary("ffmpeg")
    mpv_info = resolve_binary("mpv")
    if not (ffmpeg_info.available and mpv_info.available and ffmpeg_info.path):
        pytest.skip("Portable ffmpeg.exe or mpv.exe not present in ./bin/")

    clip_path = tmp_path / "media" / "live_ipc.mp4"
    _make_synthetic_clip(ffmpeg_info.path, clip_path, 6.0)
    digest_before = hashlib.sha256(clip_path.read_bytes()).hexdigest()
    mtime_before = clip_path.stat().st_mtime_ns

    db_path = tmp_path / "live.db"
    init_db(db_path)
    lib = create_library(db_path, name="Live", folders=[str(clip_path.parent)])

    v1 = insert_scanned_video(
        db_path,
        library_id=lib.id,
        folder_id=None,
        file_path=str(clip_path),
        filename=clip_path.name,
        title="Live Window 1",
        fingerprint="live-fp-1",
        file_size=clip_path.stat().st_size,
        mtime=clip_path.stat().st_mtime,
        duration=6.0,
        width=320,
        height=240,
        video_codec="h264",
        audio_codec="aac",
    )
    # Create a second copy so both windows have distinct library rows.
    clip_path_2 = tmp_path / "media" / "live_ipc_resume.mp4"
    clip_path_2.write_bytes(clip_path.read_bytes())
    v2 = insert_scanned_video(
        db_path,
        library_id=lib.id,
        folder_id=None,
        file_path=str(clip_path_2),
        filename=clip_path_2.name,
        title="Live Window 2 Resume",
        fingerprint="live-fp-2",
        file_size=clip_path_2.stat().st_size,
        mtime=clip_path_2.stat().st_mtime,
        duration=6.0,
        width=320,
        height=240,
        video_codec="h264",
        audio_codec="aac",
    )
    # Seed resume_position=2.0 on v2 before launch.
    from backend.db.history_repo import start_playback_history, update_playback_progress

    seed_hist = start_playback_history(
        db_path,
        library_id=lib.id,
        video_id=v2,
        start_position=2.0,
        duration=6.0,
    )
    update_playback_progress(
        db_path,
        library_id=lib.id,
        video_id=v2,
        history_id=seed_hist,
        position_seconds=2.0,
        duration_seconds=6.0,
        finished=True,
    )

    adapter = MpvPlayerAdapter(
        extra_args=("--vo=null", "--ao=null", "--no-config"),
        connect_timeout_sec=5.0,
        persist_interval_sec=0.3,
        poll_interval_sec=0.25,
    )
    manager = PlaybackManager(db_path=db_path, adapter=adapter)

    try:
        r1 = manager.play_video(lib.id, v1)
        r2 = manager.play_video(lib.id, v2)
        assert r1.ok and r1.session is not None, r1.error_message
        assert r2.ok and r2.session is not None, r2.error_message
        assert r1.session.pipe_name != r2.session.pipe_name
        assert r1.session.start_position == 0.0
        assert r2.session.start_position == 2.0

        deadline = time.monotonic() + 8.0
        v1_progressed = False
        v2_resumed = False
        while time.monotonic() < deadline:
            row1 = get_video(db_path, lib.id, v1)
            row2 = get_video(db_path, lib.id, v2)
            if row1 is not None and row1.resume_position > 0.0:
                v1_progressed = True
            if row2 is not None and row2.resume_position >= 2.0:
                v2_resumed = True
            if v1_progressed and v2_resumed:
                break
            time.sleep(0.15)

        assert v1_progressed, f"Expected real IPC time-pos > 0 for v1, got {get_video(db_path, lib.id, v1)}"
        assert v2_resumed, f"Expected real IPC time-pos >= 2.0 for v2, got {get_video(db_path, lib.id, v2)}"
    finally:
        t0 = time.monotonic()
        manager.shutdown(terminate_processes=True)
        elapsed = time.monotonic() - t0

    assert elapsed < 3.0
    assert manager.list_active_sessions(lib.id) == []

    history = list_view_history(db_path, lib.id)
    assert len(history) >= 2
    assert all(entry.ended_at is not None for entry in history)

    # Verify source video files were never modified.
    assert hashlib.sha256(clip_path.read_bytes()).hexdigest() == digest_before
    assert clip_path.stat().st_mtime_ns == mtime_before


def test_live_mpv_natural_eof_promotes_watched(tmp_path: Path) -> None:
    ffmpeg_info = resolve_binary("ffmpeg")
    mpv_info = resolve_binary("mpv")
    if not (ffmpeg_info.available and mpv_info.available and ffmpeg_info.path):
        pytest.skip("Portable ffmpeg.exe or mpv.exe not present in ./bin/")

    clip_path = tmp_path / "media" / "short_eof.mp4"
    _make_synthetic_clip(ffmpeg_info.path, clip_path, 1.5)

    db_path = tmp_path / "eof.db"
    init_db(db_path)
    lib = create_library(db_path, name="EofLib", folders=[str(clip_path.parent)])
    vid = insert_scanned_video(
        db_path,
        library_id=lib.id,
        folder_id=None,
        file_path=str(clip_path),
        filename=clip_path.name,
        title="Short EOF",
        fingerprint="eof-fp",
        file_size=clip_path.stat().st_size,
        mtime=clip_path.stat().st_mtime,
        duration=1.5,
        width=320,
        height=240,
        video_codec="h264",
        audio_codec="aac",
    )

    adapter = MpvPlayerAdapter(
        extra_args=("--vo=null", "--ao=null", "--no-config"),
        connect_timeout_sec=5.0,
        persist_interval_sec=0.2,
        poll_interval_sec=0.2,
    )
    manager = PlaybackManager(db_path=db_path, adapter=adapter)
    try:
        res = manager.play_video(lib.id, vid)
        assert res.ok, res.error_message

        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            if not manager.list_active_sessions(lib.id):
                break
            time.sleep(0.1)

        assert manager.list_active_sessions(lib.id) == []
        row = get_video(db_path, lib.id, vid)
        assert row is not None
        assert row.watch_status == "watched"
        entries = list_view_history(db_path, lib.id)
        assert len(entries) == 1
        assert entries[0].ended_at is not None
    finally:
        manager.shutdown(terminate_processes=True)
