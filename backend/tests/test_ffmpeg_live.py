from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

import pytest

from backend.config import resolve_binary
from backend.db.libraries_repo import create_library
from backend.db.schema import init_db
from backend.db.videos_repo import list_videos
from backend.media.ffmpeg_processor import FFmpegMediaProcessor
from backend.media.scanner import scan_library


def test_ffmpeg_processor_missing_binaries_returns_structured_error(
    tmp_path: Path,
) -> None:
    sample = tmp_path / "dummy.mp4"
    sample.write_bytes(b"fake")
    processor = FFmpegMediaProcessor(bin_dir=tmp_path / "empty_bin")

    probe = processor.probe(sample)
    assert probe.ok is False
    assert probe.error_code == "binary_missing"

    thumb = processor.generate_thumbnail(sample, tmp_path / "out.jpg")
    assert thumb.ok is False
    assert thumb.error_code == "binary_missing"


def test_live_ffprobe_thumbnail_and_scan_smoke(tmp_path: Path) -> None:
    ffmpeg_info = resolve_binary("ffmpeg")
    ffprobe_info = resolve_binary("ffprobe")
    if not (ffmpeg_info.available and ffprobe_info.available):
        pytest.skip("Portable ffmpeg.exe/ffprobe.exe not present in ./bin/")

    assert ffmpeg_info.path is not None
    media_dir = tmp_path / "user_videos" / "TestChannel"
    media_dir.mkdir(parents=True, exist_ok=True)
    clip_path = media_dir / "synthetic_smoke.mp4"

    # Generate a tiny 1.5s synthetic clip in temp folder
    gen = subprocess.run(
        [
            ffmpeg_info.path,
            "-nostdin",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=duration=1.5:size=320x240:rate=24",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1.5",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(clip_path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert gen.returncode == 0, f"Synthetic clip generation failed: {gen.stderr}"
    digest_before = hashlib.sha256(clip_path.read_bytes()).hexdigest()
    mtime_before = clip_path.stat().st_mtime_ns

    processor = FFmpegMediaProcessor()
    probe = processor.probe(clip_path)
    assert probe.ok is True, probe.error_message
    assert probe.duration is not None and 1.2 <= probe.duration <= 2.0
    assert probe.width == 320
    assert probe.height == 240
    assert probe.video_codec == "h264"
    assert probe.audio_codec == "aac"

    thumb_out = tmp_path / "direct_thumb.jpg"
    thumb = processor.generate_thumbnail(clip_path, thumb_out, duration=probe.duration)
    assert thumb.ok is True, thumb.error_message
    assert thumb_out.is_file()
    thumb_bytes = thumb_out.read_bytes()
    assert len(thumb_bytes) > 500
    assert thumb_bytes.startswith(b"\xff\xd8\xff")

    # End-to-end live scan into temp DB and cache
    db_path = tmp_path / "smoke.db"
    cache_dir = tmp_path / ".cache"
    init_db(db_path)
    lib = create_library(
        db_path,
        name="Smoke",
        folders=[str(tmp_path / "user_videos")],
        auto_seed_channel=True,
    )
    status = scan_library(
        db_path=db_path,
        cache_dir=cache_dir,
        library_id=lib.id,
        processor=processor,
    )
    assert status.state == "completed"
    assert status.added == 1
    assert status.thumbs_generated == 1
    assert status.warnings == ()

    videos = list_videos(db_path, lib.id)
    assert len(videos) == 1
    v = videos[0]
    assert v.channel_name == "TestChannel"
    assert v.width == 320 and v.height == 240
    assert v.thumb_path is not None
    assert (cache_dir / v.thumb_path).read_bytes().startswith(b"\xff\xd8\xff")

    # Strictly read-only: user clip was not modified in any way
    assert hashlib.sha256(clip_path.read_bytes()).hexdigest() == digest_before
    assert clip_path.stat().st_mtime_ns == mtime_before
