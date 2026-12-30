from __future__ import annotations

import threading
import time
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.db.libraries_repo import create_library
from backend.db.schema import SCHEMA_VERSION, connect, init_connection, init_db
from backend.db.videos_repo import (
    get_video,
    insert_scanned_video,
    set_video_preview_ready,
    set_videos_missing_flag,
)
from backend.media.ffmpeg_processor import (
    FFmpegMediaProcessor,
    _build_preview_segment_timestamps,
)
from backend.media.interfaces import (
    PreviewResult,
    ProbeResult,
    ThumbnailCandidatesResult,
    ThumbnailResult,
)
from backend.media.preview_queue import PreviewQueueManager


class FakePreviewProcessor:
    def __init__(
        self,
        *,
        fail_names: set[str] | None = None,
        binary_missing: bool = False,
        block_event: threading.Event | None = None,
        started_event: threading.Event | None = None,
    ) -> None:
        self.fail_names = set(fail_names or ())
        self.binary_missing = binary_missing
        self.block_event = block_event
        self.started_event = started_event
        self.lock = threading.Lock()
        self.calls: list[str] = []
        self.cancelled_calls: list[str] = []
        self.active_now = 0
        self.max_concurrent = 0

    def probe(self, file_path: Path) -> ProbeResult:
        return ProbeResult(ok=True, duration=60.0, width=640, height=360)

    def generate_thumbnail(
        self,
        file_path: Path,
        output_path: Path,
        *,
        duration: float | None = None,
    ) -> ThumbnailResult:
        return ThumbnailResult(ok=True, output_path=output_path)

    def extract_thumbnail_candidates(
        self,
        file_path: Path,
        output_dir: Path,
        *,
        duration: float | None = None,
        count: int = 5,
    ) -> ThumbnailCandidatesResult:
        return ThumbnailCandidatesResult(ok=False, error_code="unused")

    def generate_preview(
        self,
        file_path: Path,
        output_path: Path,
        *,
        duration: float | None = None,
        cancel_event: threading.Event | None = None,
    ) -> PreviewResult:
        with self.lock:
            self.calls.append(file_path.name)
            self.active_now += 1
            self.max_concurrent = max(self.max_concurrent, self.active_now)

        try:
            if self.started_event is not None:
                self.started_event.set()

            if self.block_event is not None:
                while not self.block_event.is_set():
                    if cancel_event is not None and cancel_event.is_set():
                        with self.lock:
                            self.cancelled_calls.append(file_path.name)
                        return PreviewResult(
                            ok=False,
                            error_code="cancelled",
                            error_message="cancelled",
                        )
                    time.sleep(0.01)

            if self.binary_missing:
                return PreviewResult(
                    ok=False,
                    error_code="binary_missing",
                    error_message="ffmpeg binary not found in ./bin/ffmpeg.exe",
                )

            if file_path.name in self.fail_names:
                return PreviewResult(
                    ok=False,
                    error_code="preview_failed",
                    error_message="corrupt stream",
                )

            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(b"\x1a\x45\xdf\xa3MOCKWEBM")
            return PreviewResult(ok=True, output_path=output_path, duration=5.0)
        finally:
            with self.lock:
                self.active_now -= 1


def _seed_video(
    db_path: Path,
    library_id: int,
    media_dir: Path,
    filename: str,
    *,
    duration: float | None = 60.0,
    create_file: bool = True,
) -> int:
    media_dir.mkdir(parents=True, exist_ok=True)
    path = media_dir / filename
    if create_file:
        path.write_bytes(b"fake video content")
    return insert_scanned_video(
        db_path,
        library_id=library_id,
        folder_id=None,
        file_path=str(path),
        filename=filename,
        title=path.stem,
        fingerprint=f"fp-{library_id}-{filename}",
        file_size=18,
        mtime=1000.0,
        duration=duration,
        width=640,
        height=360,
        video_codec="h264",
        audio_codec="aac",
    )


def test_preview_segment_timestamp_planning() -> None:
    assert _build_preview_segment_timestamps(None) == []
    assert _build_preview_segment_timestamps(0.0) == []
    assert _build_preview_segment_timestamps(1.2) == []
    assert _build_preview_segment_timestamps(6.0) == []

    ts = _build_preview_segment_timestamps(60.0)
    assert len(ts) == 5
    assert ts == sorted(ts)
    assert len(set(ts)) == 5
    assert ts[0] > 0.0
    assert ts[-1] <= 59.0


def test_ffmpeg_generate_preview_error_codes(tmp_path: Path) -> None:
    sample = tmp_path / "clip.mp4"
    sample.write_bytes(b"dummy")

    missing_bin = FFmpegMediaProcessor(bin_dir=tmp_path / "empty_bin")
    res_bin = missing_bin.generate_preview(sample, tmp_path / "out.webm", duration=10.0)
    assert res_bin.ok is False
    assert res_bin.error_code == "binary_missing"

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "ffmpeg.exe").write_bytes(b"placeholder")
    proc = FFmpegMediaProcessor(bin_dir=fake_bin)

    res_missing = proc.generate_preview(
        tmp_path / "nope.mp4", tmp_path / "out.webm", duration=10.0
    )
    assert res_missing.ok is False
    assert res_missing.error_code == "file_missing"

    cancel = threading.Event()
    cancel.set()
    res_cancel = proc.generate_preview(
        sample, tmp_path / "out.webm", duration=10.0, cancel_event=cancel
    )
    assert res_cancel.ok is False
    assert res_cancel.error_code == "cancelled"


def test_preview_queue_lifecycle_skips_isolation_and_cache_busting(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "mytube.db"
    cache_dir = tmp_path / ".cache"
    init_db(db_path)

    lib_a = create_library(db_path, name="Films", folders=[str(tmp_path / "a")])
    lib_b = create_library(db_path, name="Gaming", folders=[str(tmp_path / "b")])

    v_ready = _seed_video(db_path, lib_a.id, tmp_path / "a", "already.mp4")
    v_missing = _seed_video(db_path, lib_a.id, tmp_path / "a", "missing.mp4")
    v_ok = _seed_video(db_path, lib_a.id, tmp_path / "a", "good.mp4")
    v_fail = _seed_video(db_path, lib_a.id, tmp_path / "a", "broken.mp4")
    v_other = _seed_video(db_path, lib_b.id, tmp_path / "b", "other_lib.mp4")

    # Mark v_ready as already having a valid preview file on disk
    ready_file = cache_dir / str(lib_a.id) / "previews" / f"{v_ready}.webm"
    ready_file.parent.mkdir(parents=True, exist_ok=True)
    ready_file.write_bytes(b"\x1a\x45\xdf\xa3EXISTING")
    set_video_preview_ready(
        db_path,
        library_id=lib_a.id,
        video_id=v_ready,
        preview_path=f"{lib_a.id}/previews/{v_ready}.webm",
    )

    # Mark v_missing as missing
    set_videos_missing_flag(
        db_path, library_id=lib_a.id, video_ids=[v_missing], is_missing=True
    )

    processor = FakePreviewProcessor(fail_names={"broken.mp4"})
    app = create_app(db_path=db_path, cache_dir=cache_dir, media_processor=processor)
    with TestClient(app) as client:
        # 404 on unknown library
        assert client.get("/api/libraries/9999/previews/status").status_code == 404

        start_resp = client.post(f"/api/libraries/{lib_a.id}/previews/start")
        assert start_resp.status_code == 202
        assert app.state.preview_queue.wait_for_idle(lib_a.id, timeout=5.0)

        st_a = client.get(f"/api/libraries/{lib_a.id}/previews/status").json()
        assert st_a["state"] == "completed"
        assert st_a["completed"] == 1
        assert st_a["skipped"] == 1
        assert st_a["failed"] == 1
        assert st_a["total_videos"] == 3  # excludes missing video
        assert st_a["ready_videos"] == 2
        assert len(st_a["warnings"]) == 1
        assert processor.max_concurrent == 1
        assert set(processor.calls) == {"good.mp4", "broken.mp4"}

        # Strict isolation: Library B untouched
        st_b = client.get(f"/api/libraries/{lib_b.id}/previews/status").json()
        assert st_b["state"] == "idle"
        assert st_b["total_videos"] == 1
        assert st_b["ready_videos"] == 0
        other_vid = get_video(db_path, lib_b.id, v_other)
        assert other_vid is not None and other_vid.preview_path is None

        # Video response exposes cache-busted preview_url serving real cached bytes
        videos_a = client.get(f"/api/libraries/{lib_a.id}/videos").json()
        by_id = {v["id"]: v for v in videos_a}
        assert by_id[v_ok]["preview_status"] == "ready"
        assert "?v=" in by_id[v_ok]["preview_url"]
        assert client.get(by_id[v_ok]["preview_url"]).content == b"\x1a\x45\xdf\xa3MOCKWEBM"
        assert by_id[v_fail]["preview_status"] == "failed"
        assert by_id[v_fail]["preview_url"] is None
        assert by_id[v_missing]["preview_status"] == "pending"

    # Simulated restart: new queue skips already-valid WebM previews
    restart_proc = FakePreviewProcessor()
    restarted = PreviewQueueManager(
        db_path=db_path, cache_dir=cache_dir, processor=restart_proc
    )
    try:
        restarted.enqueue_library(lib_a.id)
        assert restarted.wait_for_idle(lib_a.id, timeout=5.0)
        assert restart_proc.calls == ["broken.mp4"]
    finally:
        restarted.shutdown()


def test_preview_queue_pause_resume_and_cancel(tmp_path: Path) -> None:
    db_path = tmp_path / "mytube.db"
    cache_dir = tmp_path / ".cache"
    init_db(db_path)

    lib = create_library(db_path, name="Clips", folders=[str(tmp_path / "clips")])
    _seed_video(db_path, lib.id, tmp_path / "clips", "one.mp4")
    v_two = _seed_video(db_path, lib.id, tmp_path / "clips", "two.mp4")
    v_three = _seed_video(db_path, lib.id, tmp_path / "clips", "three.mp4")

    started = threading.Event()
    unblock = threading.Event()
    processor = FakePreviewProcessor(block_event=unblock, started_event=started)
    app = create_app(db_path=db_path, cache_dir=cache_dir, media_processor=processor)

    with TestClient(app) as client:
        assert client.post(f"/api/libraries/{lib.id}/previews/start").status_code == 202
        assert started.wait(timeout=3.0)

        # Pause interrupts active job and keeps all 3 queued
        paused = client.post(f"/api/libraries/{lib.id}/previews/pause").json()
        assert paused["state"] == "paused"
        assert app.state.preview_queue.wait_for_idle(lib.id, timeout=3.0)
        paused_after = client.get(f"/api/libraries/{lib.id}/previews/status").json()
        assert paused_after["state"] == "paused"
        assert paused_after["queued"] == 3
        assert len(processor.cancelled_calls) == 1

        # Prioritize v_two while paused, then cancel
        prio = client.post(
            f"/api/libraries/{lib.id}/previews/prioritize",
            json={"video_ids": [v_two, v_three]},
        ).json()
        assert prio["queued"] == 3

        cancelled = client.post(f"/api/libraries/{lib.id}/previews/cancel").json()
        assert cancelled["state"] == "cancelled"
        assert cancelled["queued"] == 0

        # Resume after cancel re-queues pending videos and finishes cleanly
        unblock.set()
        processor.calls.clear()
        resumed = client.post(f"/api/libraries/{lib.id}/previews/resume").json()
        assert resumed["state"] in {"running", "completed"}
        assert app.state.preview_queue.wait_for_idle(lib.id, timeout=5.0)

        done = client.get(f"/api/libraries/{lib.id}/previews/status").json()
        assert done["state"] == "completed"
        assert done["ready_videos"] == 3
        assert set(processor.calls) == {"one.mp4", "two.mp4", "three.mp4"}


def test_preview_queue_binary_missing_does_not_mark_failed(tmp_path: Path) -> None:
    db_path = tmp_path / "mytube.db"
    cache_dir = tmp_path / ".cache"
    init_db(db_path)

    lib = create_library(db_path, name="NoBin", folders=[str(tmp_path / "clips")])
    v1 = _seed_video(db_path, lib.id, tmp_path / "clips", "a.mp4")
    v2 = _seed_video(db_path, lib.id, tmp_path / "clips", "b.mp4")

    processor = FakePreviewProcessor(binary_missing=True)
    queue = PreviewQueueManager(
        db_path=db_path, cache_dir=cache_dir, processor=processor
    )
    try:
        queue.enqueue_library(lib.id)
        assert queue.wait_for_idle(lib.id, timeout=3.0)
        st = queue.get_status(lib.id)
        assert st.state == "binary_missing"
        assert st.binary_missing is True
        assert st.queued == 2
        assert len(processor.calls) == 1
        assert get_video(db_path, lib.id, v1).preview_status == "pending"  # type: ignore[union-attr]
        assert get_video(db_path, lib.id, v2).preview_status == "pending"  # type: ignore[union-attr]
    finally:
        queue.shutdown()


def test_schema_v2_to_v3_migration_adds_preview_version(tmp_path: Path) -> None:
    db_path = tmp_path / "v2.db"
    conn = connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE libraries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                auto_seed_channel INTEGER NOT NULL DEFAULT 0,
                auto_seed_category INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE videos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                library_id INTEGER NOT NULL,
                file_path TEXT NOT NULL,
                filename TEXT NOT NULL,
                title TEXT NOT NULL,
                thumb_version INTEGER NOT NULL DEFAULT 1,
                preview_path TEXT,
                preview_status TEXT NOT NULL DEFAULT 'pending'
            );
            PRAGMA user_version = 2;
            """
        )
        conn.commit()
        init_connection(conn)
        cols = {
            str(r["name"])
            for r in conn.execute("PRAGMA table_info(videos);").fetchall()
        }
        assert "preview_version" in cols
        assert conn.execute("PRAGMA user_version;").fetchone()[0] == SCHEMA_VERSION
    finally:
        conn.close()
