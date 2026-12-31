from __future__ import annotations

import random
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
    CPU_ENCODER,
    PREVIEW_QUALITY_PRESETS,
    FFmpegMediaProcessor,
    _build_preview_segment_timestamps,
    _build_single_preview_cmd,
    _build_stitched_preview_cmd,
    _build_thumbnail_cmd,
    build_video_encoder_args,
    probe_h264_encoder,
    sample_timestamps,
)
from backend.media.interfaces import (
    EncoderInfo,
    PreviewResult,
    ProbeResult,
    ThumbnailCandidate,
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
        self.randomize_flags: list[bool] = []
        self.candidate_randomize_flags: list[bool] = []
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
        randomize: bool = False,
    ) -> ThumbnailCandidatesResult:
        with self.lock:
            self.candidate_randomize_flags.append(randomize)
        if self.binary_missing:
            return ThumbnailCandidatesResult(
                ok=False,
                error_code="binary_missing",
                error_message="ffmpeg binary not found in ./bin/ffmpeg.exe",
            )
        output_dir.mkdir(parents=True, exist_ok=True)
        timestamps = sample_timestamps(
            duration if duration is not None else 60.0,
            count,
            randomize=randomize,
            segment_duration=0.0,
        )
        candidates: list[ThumbnailCandidate] = []
        for idx, ts in enumerate(timestamps):
            path = output_dir / f"frame_{idx}.jpg"
            path.write_bytes(f"\xff\xd8\xff\xe0FRAME_{idx}_{ts}".encode("latin1"))
            candidates.append(
                ThumbnailCandidate(index=idx, timestamp=ts, output_path=path)
            )
        return ThumbnailCandidatesResult(ok=True, candidates=tuple(candidates))

    def generate_preview(
        self,
        file_path: Path,
        output_path: Path,
        *,
        duration: float | None = None,
        cancel_event: threading.Event | None = None,
        randomize: bool = False,
    ) -> PreviewResult:
        with self.lock:
            self.calls.append(file_path.name)
            self.randomize_flags.append(randomize)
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


def test_encoder_probe_order_and_caching(tmp_path: Path, monkeypatch) -> None:
    # 1. Prefers NVENC when available
    seen: list[str] = []

    def _run_nvenc(cmd: list[str], **_kwargs):
        codec = cmd[cmd.index("-c:v") + 1]
        seen.append(codec)
        return type("Proc", (), {"returncode": 0 if codec == "h264_nvenc" else 1})()

    enc = probe_h264_encoder("ffmpeg.exe", run_fn=_run_nvenc)
    assert enc.codec == "h264_nvenc"
    assert enc.is_hardware is True
    assert seen == ["h264_nvenc"]

    # 2. Falls through NVENC -> AMF
    seen.clear()

    def _run_amf(cmd: list[str], **_kwargs):
        codec = cmd[cmd.index("-c:v") + 1]
        seen.append(codec)
        return type("Proc", (), {"returncode": 0 if codec == "h264_amf" else 1})()

    enc_amf = probe_h264_encoder("ffmpeg.exe", run_fn=_run_amf)
    assert enc_amf.codec == "h264_amf"
    assert enc_amf.label == "AMD AMF (h264_amf)"
    assert seen == ["h264_nvenc", "h264_amf"]

    # 3. Falls through NVENC -> AMF -> QSV -> CPU
    seen.clear()

    def _run_qsv(cmd: list[str], **_kwargs):
        codec = cmd[cmd.index("-c:v") + 1]
        seen.append(codec)
        return type("Proc", (), {"returncode": 0 if codec == "h264_qsv" else 1})()

    enc_qsv = probe_h264_encoder("ffmpeg.exe", run_fn=_run_qsv)
    assert enc_qsv.codec == "h264_qsv"
    assert seen == ["h264_nvenc", "h264_amf", "h264_qsv"]

    seen.clear()

    def _run_none(cmd: list[str], **_kwargs):
        codec = cmd[cmd.index("-c:v") + 1]
        seen.append(codec)
        return type("Proc", (), {"returncode": 1})()

    enc_cpu = probe_h264_encoder("ffmpeg.exe", run_fn=_run_none)
    assert enc_cpu == CPU_ENCODER
    assert enc_cpu.is_hardware is False
    assert seen == ["h264_nvenc", "h264_amf", "h264_qsv"]

    # 4. detect_encoder() caches per ffmpeg path
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "ffmpeg.exe").write_bytes(b"placeholder")
    probe_calls = 0

    def _fake_probe(_ffmpeg_path: str) -> EncoderInfo:
        nonlocal probe_calls
        probe_calls += 1
        return EncoderInfo(
            codec="h264_amf",
            label="AMD AMF (h264_amf)",
            is_hardware=True,
            hwaccel="d3d11va",
        )

    monkeypatch.setattr(
        "backend.media.ffmpeg_processor.probe_h264_encoder",
        _fake_probe,
    )
    proc = FFmpegMediaProcessor(bin_dir=fake_bin)
    first = proc.detect_encoder()
    second = proc.detect_encoder()
    assert first == second
    assert probe_calls == 1
    assert proc.detect_encoder(force_refresh=True) == first
    assert probe_calls == 2


def test_encoder_specific_flag_builders_and_mp4_commands() -> None:
    standard = PREVIEW_QUALITY_PRESETS["standard"]
    high = PREVIEW_QUALITY_PRESETS["high"]
    ultra = PREVIEW_QUALITY_PRESETS["ultra"]

    assert (standard.width, standard.fps, standard.bitrate, standard.maxrate) == (
        480,
        12,
        "350k",
        "500k",
    )
    assert (high.width, high.fps, high.bitrate, high.maxrate) == (
        640,
        15,
        "500k",
        "750k",
    )
    assert (ultra.width, ultra.fps, ultra.bitrate, ultra.maxrate) == (
        720,
        18,
        "750k",
        "1100k",
    )

    amf_args = build_video_encoder_args("h264_amf", high)
    assert "-c:v" in amf_args and "h264_amf" in amf_args
    assert "-rc" in amf_args and "vbr_peak" in amf_args
    assert "-cq" not in amf_args
    assert "-maxrate" in amf_args and "750k" in amf_args

    nvenc_args = build_video_encoder_args("h264_nvenc", high)
    assert "h264_nvenc" in nvenc_args
    assert "-rc" in nvenc_args and "vbr" in nvenc_args
    assert "-cq" in nvenc_args

    qsv_args = build_video_encoder_args("h264_qsv", high)
    assert "h264_qsv" in qsv_args
    assert "-b:v" in qsv_args and "500k" in qsv_args
    assert "-cq" not in qsv_args

    cpu_args = build_video_encoder_args("libx264", high)
    assert "libx264" in cpu_args
    assert "-crf" in cpu_args
    assert "-maxrate" in cpu_args and "750k" in cpu_args

    stitched = _build_stitched_preview_cmd(
        "ffmpeg.exe",
        Path("in.mkv"),
        Path("out.tmp.mp4"),
        [10.0, 20.0],
        codec="h264_amf",
        hwaccel="d3d11va",
        preset=high,
    )
    assert stitched.count("-hwaccel") == 2
    assert "-an" in stitched
    assert "-pix_fmt" in stitched and "yuv420p" in stitched
    assert "-movflags" in stitched and "+faststart" in stitched
    assert "-f" in stitched and "mp4" in stitched
    assert "min(640,trunc(iw/2)*2)" in " ".join(stitched)

    single = _build_single_preview_cmd(
        "ffmpeg.exe",
        Path("in.mkv"),
        Path("out.tmp.mp4"),
        codec="libx264",
        hwaccel=None,
        preset=standard,
    )
    assert "-hwaccel" not in single
    assert "-movflags" in single and "+faststart" in single
    assert "min(480,trunc(iw/2)*2)" in " ".join(single)

    thumb_gpu = _build_thumbnail_cmd(
        "ffmpeg.exe", Path("in.mkv"), Path("t.tmp.jpg"), 2.0, hwaccel="d3d11va"
    )
    assert "-hwaccel" in thumb_gpu and "d3d11va" in thumb_gpu
    thumb_cpu = _build_thumbnail_cmd(
        "ffmpeg.exe", Path("in.mkv"), Path("t.tmp.jpg"), 2.0, hwaccel=None
    )
    assert "-hwaccel" not in thumb_cpu


def test_per_file_gpu_to_cpu_fallback_for_preview_and_thumbnail(
    tmp_path: Path,
    monkeypatch,
) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "ffmpeg.exe").write_bytes(b"placeholder")
    sample = tmp_path / "10bit.mkv"
    sample.write_bytes(b"video-bytes")

    monkeypatch.setattr(
        "backend.media.ffmpeg_processor.probe_h264_encoder",
        lambda _p: EncoderInfo(
            codec="h264_amf",
            label="AMD AMF (h264_amf)",
            is_hardware=True,
            hwaccel="d3d11va",
        ),
    )

    proc = FFmpegMediaProcessor(bin_dir=fake_bin)
    attempts: list[tuple[str, str | None]] = []

    def _fake_run_preview(
        _ffmpeg_path: str,
        _file_path: Path,
        temp_path: Path,
        _timestamps: list[float],
        _resolved_duration: float | None,
        *,
        codec: str,
        hwaccel: str | None,
        preset,
        cancel_event,
    ):
        attempts.append((codec, hwaccel))
        if codec == "h264_amf":
            return False, 5.0, "preview_failed", "unsupported 10-bit pixel format"
        temp_path.write_bytes(b"FAKE_MP4")
        return True, 5.0, None, None

    monkeypatch.setattr(proc, "_run_preview_with_encoder", _fake_run_preview)

    out_mp4 = tmp_path / "out.mp4"
    res = proc.generate_preview(sample, out_mp4, duration=30.0)
    assert res.ok is True
    assert res.encoder == "libx264"
    assert res.used_fallback is True
    assert out_mp4.read_bytes() == b"FAKE_MP4"
    assert attempts == [("h264_amf", "d3d11va"), ("libx264", None)]

    # CPU mode skips GPU attempt entirely
    attempts.clear()
    res_cpu = proc.generate_preview(
        sample, tmp_path / "out_cpu.mp4", duration=30.0, hardware_accel="cpu"
    )
    assert res_cpu.ok is True
    assert res_cpu.used_fallback is False
    assert attempts == [("libx264", None)]

    # Thumbnail GPU decode failure retries on CPU decode
    thumb_cmds: list[list[str]] = []

    def _fake_thumb_run(cmd: list[str], temp_path: Path):
        thumb_cmds.append(cmd)
        if "-hwaccel" in cmd:
            return False, "thumb_failed", "hwaccel decode error"
        temp_path.write_bytes(b"\xff\xd8\xffJPEG")
        return True, None, None

    monkeypatch.setattr(proc, "_run_thumb_command", _fake_thumb_run)
    thumb_out = tmp_path / "thumb.jpg"
    tres = proc.generate_thumbnail(sample, thumb_out, duration=30.0)
    assert tres.ok is True
    assert thumb_out.read_bytes() == b"\xff\xd8\xffJPEG"
    assert len(thumb_cmds) == 2
    assert "-hwaccel" in thumb_cmds[0]
    assert "-hwaccel" not in thumb_cmds[1]


def test_force_regeneration_replaces_webm_with_mp4_and_cleans_old_file(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "mytube.db"
    cache_dir = tmp_path / ".cache"
    init_db(db_path)

    lib = create_library(db_path, name="Legacy", folders=[str(tmp_path / "media")])
    v_ok = _seed_video(db_path, lib.id, tmp_path / "media", "upgrade_me.mp4")
    v_fail = _seed_video(db_path, lib.id, tmp_path / "media", "keep_old.mp4")

    for vid in (v_ok, v_fail):
        old_webm = cache_dir / str(lib.id) / "previews" / f"{vid}.webm"
        old_webm.parent.mkdir(parents=True, exist_ok=True)
        old_webm.write_bytes(b"\x1a\x45\xdf\xa3OLDWEBM")
        set_video_preview_ready(
            db_path,
            library_id=lib.id,
            video_id=vid,
            preview_path=f"{lib.id}/previews/{vid}.webm",
        )

    before_ok = get_video(db_path, lib.id, v_ok)
    assert before_ok is not None
    old_version = before_ok.preview_version

    # Without force=True, existing valid .webm files are preserved and skipped.
    skip_proc = FakePreviewProcessor()
    queue_skip = PreviewQueueManager(
        db_path=db_path, cache_dir=cache_dir, processor=skip_proc
    )
    try:
        queue_skip.enqueue_library(lib.id, force=False)
        assert queue_skip.wait_for_idle(lib.id, timeout=5.0)
        assert skip_proc.calls == []
        assert queue_skip.get_status(lib.id).skipped == 2
    finally:
        queue_skip.shutdown()

    # With force=True, v_ok migrates to .mp4 and deletes old .webm;
    # v_fail keeps its old .webm intact because regeneration failed.
    regen_proc = FakePreviewProcessor(fail_names={"keep_old.mp4"})
    app = create_app(db_path=db_path, cache_dir=cache_dir, media_processor=regen_proc)
    with TestClient(app) as client:
        resp = client.post(
            f"/api/libraries/{lib.id}/previews/start",
            json={"force": True},
        )
        assert resp.status_code == 202
        assert app.state.preview_queue.wait_for_idle(lib.id, timeout=5.0)

        after_ok = get_video(db_path, lib.id, v_ok)
        assert after_ok is not None
        assert after_ok.preview_path == f"{lib.id}/previews/{v_ok}.mp4"
        assert after_ok.preview_version > old_version
        assert (cache_dir / f"{lib.id}/previews/{v_ok}.mp4").is_file()
        assert not (cache_dir / f"{lib.id}/previews/{v_ok}.webm").exists()

        after_fail = get_video(db_path, lib.id, v_fail)
        assert after_fail is not None
        assert after_fail.preview_status == "failed"
        assert (cache_dir / f"{lib.id}/previews/{v_fail}.webm").is_file()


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


def test_sample_timestamps_stratified_random_bounds_and_non_overlap() -> None:
    # Preview mode: short/unknown clips always return empty continuous-pass list
    for short_dur in (None, 0.0, 2.5, 6.0):
        assert sample_timestamps(short_dur, 5, randomize=False, segment_duration=1.0) == []
        assert sample_timestamps(short_dur, 5, randomize=True, segment_duration=1.0) == []

    # Preview mode: non-overlapping 1.0s segments within EOF across varied durations
    for dur in (6.1, 12.0, 60.0, 3600.0):
        even_ts = sample_timestamps(dur, 5, randomize=False, segment_duration=1.0)
        assert len(even_ts) == 5
        assert even_ts == sorted(even_ts)
        assert even_ts[-1] + 1.0 <= dur + 1e-9

        for seed in range(25):
            ts = sample_timestamps(
                dur,
                5,
                randomize=True,
                segment_duration=1.0,
                rng=random.Random(seed),
            )
            assert len(ts) == 5
            assert ts[0] >= 0.0
            assert ts[-1] + 1.0 <= dur + 1e-9
            for idx in range(4):
                assert ts[idx + 1] - ts[idx] >= 1.0 - 1e-9

    # Thumbnail mode: 5%..95% bounds & variance across seeds
    samples_a = sample_timestamps(100.0, 5, randomize=True, segment_duration=0.0, rng=random.Random(1))
    samples_b = sample_timestamps(100.0, 5, randomize=True, segment_duration=0.0, rng=random.Random(2))
    assert samples_a != samples_b
    for ts in samples_a + samples_b:
        assert 5.0 <= ts <= 95.0
    assert samples_a == sorted(samples_a)


def test_thumbnail_candidates_randomize_and_cache_bust_nonces(tmp_path: Path) -> None:
    db_path = tmp_path / "mytube.db"
    cache_dir = tmp_path / ".cache"
    init_db(db_path)

    lib = create_library(db_path, name="Clips", folders=[str(tmp_path / "clips")])
    vid = _seed_video(db_path, lib.id, tmp_path / "clips", "sample.mp4", duration=120.0)
    processor = FakePreviewProcessor()
    app = create_app(db_path=db_path, cache_dir=cache_dir, media_processor=processor)

    with TestClient(app) as client:
        r_even = client.post(
            f"/api/libraries/{lib.id}/videos/{vid}/thumbnail/candidates",
            json={"randomize": False},
        )
        assert r_even.status_code == 200
        even_urls = [c["url"] for c in r_even.json()["candidates"]]
        assert len(even_urls) == 5
        assert all("?v=" in url for url in even_urls)

        r_rand_1 = client.post(
            f"/api/libraries/{lib.id}/videos/{vid}/thumbnail/candidates",
            json={"randomize": True},
        )
        r_rand_2 = client.post(
            f"/api/libraries/{lib.id}/videos/{vid}/thumbnail/candidates",
            json={"randomize": True},
        )
        assert r_rand_1.status_code == 200
        assert r_rand_2.status_code == 200
        rand_urls_1 = [c["url"] for c in r_rand_1.json()["candidates"]]
        rand_urls_2 = [c["url"] for c in r_rand_2.json()["candidates"]]
        assert rand_urls_1[0] != even_urls[0]
        assert rand_urls_1[0] != rand_urls_2[0]
        assert processor.candidate_randomize_flags == [False, True, True]

        # Select flow and thumb_version bumping stay intact
        sel = client.post(
            f"/api/libraries/{lib.id}/videos/{vid}/thumbnail/select",
            json={"candidate_index": 2},
        )
        assert sel.status_code == 200
        assert sel.json()["thumb_url"] is not None
        assert "?v=" in sel.json()["thumb_url"]


def test_single_video_preview_regenerate_and_error_codes(tmp_path: Path) -> None:
    db_path = tmp_path / "mytube.db"
    cache_dir = tmp_path / ".cache"
    init_db(db_path)

    lib = create_library(db_path, name="Clips", folders=[str(tmp_path / "clips")])
    vid = _seed_video(db_path, lib.id, tmp_path / "clips", "long.mp4", duration=90.0)
    short_vid = _seed_video(db_path, lib.id, tmp_path / "clips", "short.mp4", duration=4.5)
    missing_vid = _seed_video(
        db_path,
        lib.id,
        tmp_path / "clips",
        "gone.mp4",
        duration=30.0,
        create_file=False,
    )

    # Seed legacy .webm preview that should be replaced and deleted
    legacy_webm = cache_dir / str(lib.id) / "previews" / f"{vid}.webm"
    legacy_webm.parent.mkdir(parents=True, exist_ok=True)
    legacy_webm.write_bytes(b"\x1a\x45\xdf\xa3OLDWEBM")
    set_video_preview_ready(
        db_path,
        library_id=lib.id,
        video_id=vid,
        preview_path=f"{lib.id}/previews/{vid}.webm",
    )
    old_version = get_video(db_path, lib.id, vid).preview_version  # type: ignore[union-attr]

    processor = FakePreviewProcessor()
    app = create_app(db_path=db_path, cache_dir=cache_dir, media_processor=processor)
    with TestClient(app) as client:
        # 404 video_not_found
        r_404 = client.post(
            f"/api/libraries/{lib.id}/videos/99999/preview/regenerate",
            json={"randomize": True},
        )
        assert r_404.status_code == 404
        assert r_404.json()["detail"]["code"] == "video_not_found"

        # 409 file_missing
        r_409 = client.post(
            f"/api/libraries/{lib.id}/videos/{missing_vid}/preview/regenerate",
            json={"randomize": False},
        )
        assert r_409.status_code == 409
        assert r_409.json()["detail"]["code"] == "file_missing"

        # Replace .webm with .mp4, bump preview_version, return fresh VideoOut
        r_ok = client.post(
            f"/api/libraries/{lib.id}/videos/{vid}/preview/regenerate",
            json={"randomize": True},
        )
        assert r_ok.status_code == 200
        body = r_ok.json()
        assert body["preview_status"] == "ready"
        assert body["preview_url"].startswith(f"/cache/{lib.id}/previews/{vid}.mp4?v=")
        assert not legacy_webm.exists()
        assert (cache_dir / str(lib.id) / "previews" / f"{vid}.mp4").is_file()
        new_version = get_video(db_path, lib.id, vid).preview_version  # type: ignore[union-attr]
        assert new_version > old_version
        assert processor.randomize_flags[-1] is True

        # Short clip succeeds safely with randomize=True (continuous pass)
        r_short = client.post(
            f"/api/libraries/{lib.id}/videos/{short_vid}/preview/regenerate",
            json={"randomize": True},
        )
        assert r_short.status_code == 200
        assert r_short.json()["preview_url"].startswith(
            f"/cache/{lib.id}/previews/{short_vid}.mp4?v="
        )

    # 503 binary_missing
    missing_proc = FakePreviewProcessor(binary_missing=True)
    app_no_bin = create_app(db_path=db_path, cache_dir=cache_dir, media_processor=missing_proc)
    with TestClient(app_no_bin) as client:
        r_503 = client.post(
            f"/api/libraries/{lib.id}/videos/{vid}/preview/regenerate",
            json={"randomize": False},
        )
        assert r_503.status_code == 503
        assert r_503.json()["detail"]["code"] == "binary_missing"


def test_single_video_preview_regenerate_cancels_active_queue_job(tmp_path: Path) -> None:
    db_path = tmp_path / "mytube.db"
    cache_dir = tmp_path / ".cache"
    init_db(db_path)

    lib = create_library(db_path, name="Clips", folders=[str(tmp_path / "clips")])
    vid = _seed_video(db_path, lib.id, tmp_path / "clips", "busy.mp4", duration=60.0)

    started = threading.Event()
    block = threading.Event()
    processor = FakePreviewProcessor(started_event=started, block_event=block)
    queue = PreviewQueueManager(
        db_path=db_path, cache_dir=cache_dir, processor=processor
    )
    try:
        queue.enqueue_library(lib.id)
        assert started.wait(timeout=3.0)

        # Release block after brief pause so the single-video call can finish after cancelling
        def _release_soon() -> None:
            time.sleep(0.05)
            block.set()

        releaser = threading.Thread(target=_release_soon, daemon=True)
        releaser.start()

        res = queue.regenerate_single_video(lib.id, vid, randomize=True, wait_timeout=5.0)
        assert res.ok is True
        assert "busy.mp4" in processor.cancelled_calls
        assert queue.wait_for_idle(lib.id, timeout=3.0)
        assert queue.get_status(lib.id).queued == 0
    finally:
        block.set()
        queue.shutdown()


def test_previews_disabled_setting_blocks_start_and_regenerate_preserves_cache(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "mytube.db"
    cache_dir = tmp_path / ".cache"
    init_db(db_path)

    lib = create_library(db_path, name="OptOut", folders=[str(tmp_path / "clips")])
    vid = _seed_video(db_path, lib.id, tmp_path / "clips", "cached.mp4", duration=60.0)
    cached_file = cache_dir / str(lib.id) / "previews" / f"{vid}.mp4"
    cached_file.parent.mkdir(parents=True, exist_ok=True)
    cached_file.write_bytes(b"EXISTING_MP4_PREVIEW")
    set_video_preview_ready(
        db_path,
        library_id=lib.id,
        video_id=vid,
        preview_path=f"{lib.id}/previews/{vid}.mp4",
    )

    processor = FakePreviewProcessor()
    app = create_app(db_path=db_path, cache_dir=cache_dir, media_processor=processor)
    with TestClient(app) as client:
        r_off = client.patch(
            "/api/settings",
            json={"settings": {"media.previews_enabled": False}},
        )
        assert r_off.status_code == 200
        assert r_off.json()["settings"]["media.previews_enabled"] is False

        r_start = client.post(f"/api/libraries/{lib.id}/previews/start")
        assert r_start.status_code == 409
        assert r_start.json()["detail"]["code"] == "previews_disabled"

        r_regen = client.post(
            f"/api/libraries/{lib.id}/videos/{vid}/preview/regenerate",
            json={"randomize": False},
        )
        assert r_regen.status_code == 409
        assert r_regen.json()["detail"]["code"] == "previews_disabled"
        assert processor.calls == []

        # Existing cached preview stays intact and readable.
        assert cached_file.is_file()
        assert cached_file.read_bytes() == b"EXISTING_MP4_PREVIEW"
        video_data = client.get(f"/api/libraries/{lib.id}/videos/{vid}").json()
        assert video_data["preview_status"] == "ready"
        assert video_data["preview_url"] is not None
        assert client.get(video_data["preview_url"]).content == b"EXISTING_MP4_PREVIEW"

        # Re-enabling allows starting previews again.
        client.patch(
            "/api/settings",
            json={"settings": {"media.previews_enabled": True}},
        )
        r_re_enabled = client.post(f"/api/libraries/{lib.id}/previews/start")
        assert r_re_enabled.status_code == 202
        assert app.state.preview_queue.wait_for_idle(lib.id, timeout=5.0)
