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


def test_live_five_frame_candidates_and_thumbnail_override(tmp_path: Path) -> None:
    from urllib.parse import parse_qs, urlparse

    from fastapi.testclient import TestClient

    from backend.app import create_app

    ffmpeg_info = resolve_binary("ffmpeg")
    ffprobe_info = resolve_binary("ffprobe")
    if not (ffmpeg_info.available and ffprobe_info.available):
        pytest.skip("Portable ffmpeg.exe/ffprobe.exe not present in ./bin/")

    assert ffmpeg_info.path is not None
    media_dir = tmp_path / "user_videos"
    media_dir.mkdir(parents=True, exist_ok=True)
    clip_path = media_dir / "picker_smoke.mp4"

    # Generate a 3.0s synthetic clip
    gen = subprocess.run(
        [
            ffmpeg_info.path,
            "-nostdin",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=duration=3.0:size=320x240:rate=24",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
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

    db_path = tmp_path / "picker.db"
    cache_dir = tmp_path / ".cache"
    app = create_app(cache_dir=cache_dir, db_path=db_path)
    client = TestClient(app)

    lib = client.post("/api/libraries", json={"name": "PickerSmoke", "folders": [str(media_dir)]}).json()
    scan_resp = client.post(f"/api/libraries/{lib['id']}/scan")
    assert scan_resp.status_code == 202
    done = app.state.scan_manager.wait_for(lib["id"], timeout=15.0)
    assert done.state == "completed"
    assert done.added == 1

    videos = client.get(f"/api/libraries/{lib['id']}/videos").json()
    vid = videos[0]
    initial_v = int(parse_qs(urlparse(vid["thumb_url"]).query)["v"][0])

    # Extract 5 candidate frames via live ./bin/ffmpeg.exe
    cand_resp = client.post(f"/api/libraries/{lib['id']}/videos/{vid['id']}/thumbnail/candidates")
    assert cand_resp.status_code == 200, cand_resp.text
    candidates = cand_resp.json()["candidates"]
    assert len(candidates) == 5

    timestamps = [c["timestamp"] for c in candidates]
    assert timestamps == sorted(timestamps)
    assert len(set(timestamps)) == 5

    chosen = candidates[2]
    chosen_bytes = client.get(chosen["url"]).content
    assert chosen_bytes.startswith(b"\xff\xd8\xff")
    assert len(chosen_bytes) > 500

    # Override thumbnail with candidate 2 and verify cache-busting ?v= bump + JPEG content
    sel_resp = client.post(
        f"/api/libraries/{lib['id']}/videos/{vid['id']}/thumbnail/select",
        json={"candidate_index": chosen["index"]},
    )
    assert sel_resp.status_code == 200, sel_resp.text
    updated = sel_resp.json()
    updated_v = int(parse_qs(urlparse(updated["thumb_url"]).query)["v"][0])
    assert updated_v > initial_v

    served = client.get(updated["thumb_url"])
    assert served.status_code == 200
    assert served.content == chosen_bytes

    # Original video file remains strictly untouched
    assert hashlib.sha256(clip_path.read_bytes()).hexdigest() == digest_before
    assert clip_path.stat().st_mtime_ns == mtime_before


def test_live_mp4_preview_generation_stitched_and_short(tmp_path: Path) -> None:
    ffmpeg_info = resolve_binary("ffmpeg")
    ffprobe_info = resolve_binary("ffprobe")
    if not (ffmpeg_info.available and ffprobe_info.available):
        pytest.skip("Portable ffmpeg.exe/ffprobe.exe not present in ./bin/")

    assert ffmpeg_info.path is not None
    media_dir = tmp_path / "user_videos"
    media_dir.mkdir(parents=True, exist_ok=True)
    long_clip = media_dir / "long_8s.mp4"
    short_clip = media_dir / "tiny_1s.mp4"

    for clip, dur in ((long_clip, "8.0"), (short_clip, "1.0")):
        gen = subprocess.run(
            [
                ffmpeg_info.path,
                "-nostdin",
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"testsrc=duration={dur}:size=320x240:rate=24",
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency=440:duration={dur}",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-shortest",
                str(clip),
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert gen.returncode == 0, f"Synthetic clip generation failed: {gen.stderr}"

    long_digest = hashlib.sha256(long_clip.read_bytes()).hexdigest()
    long_mtime = long_clip.stat().st_mtime_ns
    short_digest = hashlib.sha256(short_clip.read_bytes()).hexdigest()
    short_mtime = short_clip.stat().st_mtime_ns

    processor = FFmpegMediaProcessor()
    detected = processor.detect_encoder()
    assert detected is not None
    assert detected.codec in {"h264_nvenc", "h264_amf", "h264_qsv", "libx264"}

    long_out = tmp_path / ".cache" / "1" / "previews" / "long.mp4"
    long_res = processor.generate_preview(
        long_clip, long_out, duration=8.0, preview_quality="high"
    )
    assert long_res.ok is True, long_res.error_message
    assert long_out.is_file()
    long_bytes = long_out.read_bytes()
    assert len(long_bytes) > 1000
    assert b"ftyp" in long_bytes[:32]

    long_probe = processor.probe(long_out)
    assert long_probe.ok is True
    assert long_probe.video_codec == "h264"
    assert long_probe.audio_codec is None
    # Source is 320px wide, so min(640, iw) must not upscale it.
    assert long_probe.width == 320
    assert long_probe.duration is not None and 4.0 <= long_probe.duration <= 6.0

    short_out = tmp_path / ".cache" / "1" / "previews" / "short.mp4"
    short_res = processor.generate_preview(
        short_clip, short_out, duration=1.0, preview_quality="standard"
    )
    assert short_res.ok is True, short_res.error_message
    assert short_out.is_file()
    short_bytes = short_out.read_bytes()
    assert len(short_bytes) > 500
    assert b"ftyp" in short_bytes[:32]

    short_probe = processor.probe(short_out)
    assert short_probe.ok is True
    assert short_probe.video_codec == "h264"
    assert short_probe.audio_codec is None

    # Strictly read-only: source files untouched
    assert hashlib.sha256(long_clip.read_bytes()).hexdigest() == long_digest
    assert long_clip.stat().st_mtime_ns == long_mtime
    assert hashlib.sha256(short_clip.read_bytes()).hexdigest() == short_digest
    assert short_clip.stat().st_mtime_ns == short_mtime
