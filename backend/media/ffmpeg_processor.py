from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from backend.config import resolve_binary
from backend.media.interfaces import ProbeResult, ThumbnailResult

PROBE_TIMEOUT_SECONDS = 30
THUMB_TIMEOUT_SECONDS = 45
THUMB_WIDTH = 480
_SUBPROCESS_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _safe_float(value: object) -> float | None:
    if value is None:
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if parsed < 0 or parsed != parsed:  # guard negative and NaN
        return None
    return parsed


def _safe_int(value: object) -> int | None:
    if value is None:
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _thumbnail_seek_seconds(duration: float | None) -> float:
    if duration is None or duration <= 3.0:
        return 0.0
    return round(min(duration * 0.1, 30.0), 2)


class FFmpegMediaProcessor:
    def __init__(self, bin_dir: Path | None = None) -> None:
        self._bin_dir = bin_dir

    def _get_ffprobe(self) -> str | None:
        info = resolve_binary("ffprobe", self._bin_dir)
        return info.path if info.available else None

    def _get_ffmpeg(self) -> str | None:
        info = resolve_binary("ffmpeg", self._bin_dir)
        return info.path if info.available else None

    def probe(self, file_path: Path) -> ProbeResult:
        ffprobe_path = self._get_ffprobe()
        if not ffprobe_path:
            return ProbeResult(
                ok=False,
                error_code="binary_missing",
                error_message="ffprobe binary not found in ./bin/ffprobe.exe",
            )
        if not file_path.is_file():
            return ProbeResult(
                ok=False,
                error_code="file_missing",
                error_message=f"File not found: {file_path}",
            )

        cmd = [
            ffprobe_path,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(file_path),
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=PROBE_TIMEOUT_SECONDS,
                check=False,
                creationflags=_SUBPROCESS_FLAGS,
            )
        except subprocess.TimeoutExpired:
            return ProbeResult(
                ok=False,
                error_code="probe_timeout",
                error_message=f"ffprobe timed out after {PROBE_TIMEOUT_SECONDS}s",
            )
        except OSError as exc:
            return ProbeResult(
                ok=False,
                error_code="probe_os_error",
                error_message=str(exc),
            )

        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip().splitlines()
            msg = detail[0] if detail else f"ffprobe exited with code {proc.returncode}"
            return ProbeResult(
                ok=False,
                error_code="probe_failed",
                error_message=msg,
            )

        try:
            payload = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            return ProbeResult(
                ok=False,
                error_code="probe_invalid_json",
                error_message=str(exc),
            )

        streams = payload.get("streams") or []
        fmt = payload.get("format") or {}

        video_stream = next(
            (s for s in streams if isinstance(s, dict) and s.get("codec_type") == "video"),
            None,
        )
        audio_stream = next(
            (s for s in streams if isinstance(s, dict) and s.get("codec_type") == "audio"),
            None,
        )

        duration = _safe_float(fmt.get("duration"))
        if duration is None and video_stream is not None:
            duration = _safe_float(video_stream.get("duration"))

        width = _safe_int(video_stream.get("width")) if video_stream else None
        height = _safe_int(video_stream.get("height")) if video_stream else None
        video_codec = (
            str(video_stream["codec_name"])
            if video_stream and video_stream.get("codec_name")
            else None
        )
        audio_codec = (
            str(audio_stream["codec_name"])
            if audio_stream and audio_stream.get("codec_name")
            else None
        )

        return ProbeResult(
            ok=True,
            duration=duration,
            width=width,
            height=height,
            video_codec=video_codec,
            audio_codec=audio_codec,
        )

    def generate_thumbnail(
        self,
        file_path: Path,
        output_path: Path,
        *,
        duration: float | None = None,
    ) -> ThumbnailResult:
        ffmpeg_path = self._get_ffmpeg()
        if not ffmpeg_path:
            return ThumbnailResult(
                ok=False,
                error_code="binary_missing",
                error_message="ffmpeg binary not found in ./bin/ffmpeg.exe",
            )
        if not file_path.is_file():
            return ThumbnailResult(
                ok=False,
                error_code="file_missing",
                error_message=f"File not found: {file_path}",
            )

        output_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = output_path.with_name(f"{output_path.stem}.tmp{output_path.suffix}")
        seek = _thumbnail_seek_seconds(duration)

        cmd = [ffmpeg_path, "-nostdin", "-y", "-hide_banner", "-loglevel", "error"]
        if seek > 0.0:
            cmd.extend(["-ss", str(seek)])
        cmd.extend(
            [
                "-i",
                str(file_path),
                "-vf",
                f"thumbnail,scale={THUMB_WIDTH}:-2",
                "-frames:v",
                "1",
                "-q:v",
                "4",
                str(temp_path),
            ]
        )

        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=THUMB_TIMEOUT_SECONDS,
                check=False,
                creationflags=_SUBPROCESS_FLAGS,
            )
        except subprocess.TimeoutExpired:
            temp_path.unlink(missing_ok=True)
            return ThumbnailResult(
                ok=False,
                error_code="thumb_timeout",
                error_message=f"ffmpeg timed out after {THUMB_TIMEOUT_SECONDS}s",
            )
        except OSError as exc:
            temp_path.unlink(missing_ok=True)
            return ThumbnailResult(
                ok=False,
                error_code="thumb_os_error",
                error_message=str(exc),
            )

        if proc.returncode != 0 or not temp_path.is_file() or temp_path.stat().st_size == 0:
            temp_path.unlink(missing_ok=True)
            detail = (proc.stderr or proc.stdout or "").strip().splitlines()
            msg = detail[0] if detail else f"ffmpeg exited with code {proc.returncode}"
            return ThumbnailResult(
                ok=False,
                error_code="thumb_failed",
                error_message=msg,
            )

        os.replace(temp_path, output_path)
        return ThumbnailResult(ok=True, output_path=output_path)
