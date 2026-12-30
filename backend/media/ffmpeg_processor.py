from __future__ import annotations

import json
import logging
import math
import os
import random
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from backend.config import resolve_binary
from backend.media.interfaces import (
    EncoderInfo,
    PreviewResult,
    ProbeResult,
    ThumbnailCandidate,
    ThumbnailCandidatesResult,
    ThumbnailResult,
)

logger = logging.getLogger(__name__)

PROBE_TIMEOUT_SECONDS = 30
ENCODER_PROBE_TIMEOUT_SECONDS = 10
THUMB_TIMEOUT_SECONDS = 45
PREVIEW_TIMEOUT_SECONDS = 90
THUMB_WIDTH = 480
PREVIEW_SEGMENT_COUNT = 5
PREVIEW_SEGMENT_DURATION = 1.0
PREVIEW_SHORT_THRESHOLD = 6.0
PREVIEW_MAX_SINGLE_DURATION = 5.0
DEFAULT_HARDWARE_ACCEL = "auto"
DEFAULT_PREVIEW_QUALITY = "high"
_SUBPROCESS_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_BELOW_NORMAL_PRIORITY_CLASS = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
_PREVIEW_SUBPROCESS_FLAGS = _SUBPROCESS_FLAGS | _BELOW_NORMAL_PRIORITY_CLASS
_DEFAULT_HWACCEL = "d3d11va" if os.name == "nt" else "auto"


@dataclass(frozen=True)
class PreviewQualityPreset:
    name: str
    width: int
    fps: int
    bitrate: str
    maxrate: str
    bufsize: str
    crf: int
    cq: int


PREVIEW_QUALITY_PRESETS: dict[str, PreviewQualityPreset] = {
    "standard": PreviewQualityPreset(
        name="standard",
        width=480,
        fps=12,
        bitrate="350k",
        maxrate="500k",
        bufsize="700k",
        crf=30,
        cq=31,
    ),
    "high": PreviewQualityPreset(
        name="high",
        width=640,
        fps=15,
        bitrate="500k",
        maxrate="750k",
        bufsize="1000k",
        crf=28,
        cq=29,
    ),
    "ultra": PreviewQualityPreset(
        name="ultra",
        width=720,
        fps=18,
        bitrate="750k",
        maxrate="1100k",
        bufsize="1500k",
        crf=26,
        cq=27,
    ),
}

HARDWARE_ENCODER_CANDIDATES: tuple[EncoderInfo, ...] = (
    EncoderInfo(
        codec="h264_nvenc",
        label="NVIDIA NVENC (h264_nvenc)",
        is_hardware=True,
        hwaccel=_DEFAULT_HWACCEL,
    ),
    EncoderInfo(
        codec="h264_amf",
        label="AMD AMF (h264_amf)",
        is_hardware=True,
        hwaccel=_DEFAULT_HWACCEL,
    ),
    EncoderInfo(
        codec="h264_qsv",
        label="Intel QSV (h264_qsv)",
        is_hardware=True,
        hwaccel=_DEFAULT_HWACCEL,
    ),
)

CPU_ENCODER = EncoderInfo(
    codec="libx264",
    label="CPU (libx264)",
    is_hardware=False,
    hwaccel=None,
)


def resolve_preview_quality(quality: str | None) -> PreviewQualityPreset:
    if quality and quality in PREVIEW_QUALITY_PRESETS:
        return PREVIEW_QUALITY_PRESETS[quality]
    return PREVIEW_QUALITY_PRESETS[DEFAULT_PREVIEW_QUALITY]


def _build_encoder_probe_cmd(ffmpeg_path: str, codec: str) -> list[str]:
    return [
        ffmpeg_path,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "testsrc=duration=0.1:size=256x256:rate=30",
        "-frames:v",
        "1",
        "-pix_fmt",
        "yuv420p",
        "-c:v",
        codec,
        "-f",
        "null",
        "-",
    ]


def probe_h264_encoder(
    ffmpeg_path: str,
    *,
    run_fn: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> EncoderInfo:
    for candidate in HARDWARE_ENCODER_CANDIDATES:
        cmd = _build_encoder_probe_cmd(ffmpeg_path, candidate.codec)
        try:
            proc = run_fn(
                cmd,
                capture_output=True,
                text=True,
                timeout=ENCODER_PROBE_TIMEOUT_SECONDS,
                check=False,
                creationflags=_PREVIEW_SUBPROCESS_FLAGS,
            )
            if proc.returncode == 0:
                return candidate
        except (subprocess.TimeoutExpired, OSError):
            continue
    return CPU_ENCODER


def build_video_encoder_args(
    codec: str,
    preset: PreviewQualityPreset,
) -> list[str]:
    if codec == "h264_nvenc":
        return [
            "-c:v",
            "h264_nvenc",
            "-preset",
            "p4",
            "-rc",
            "vbr",
            "-b:v",
            preset.bitrate,
            "-maxrate",
            preset.maxrate,
            "-bufsize",
            preset.bufsize,
            "-cq",
            str(preset.cq),
        ]
    if codec == "h264_amf":
        return [
            "-c:v",
            "h264_amf",
            "-quality",
            "balanced",
            "-rc",
            "vbr_peak",
            "-b:v",
            preset.bitrate,
            "-maxrate",
            preset.maxrate,
            "-bufsize",
            preset.bufsize,
        ]
    if codec == "h264_qsv":
        return [
            "-c:v",
            "h264_qsv",
            "-preset",
            "fast",
            "-b:v",
            preset.bitrate,
            "-maxrate",
            preset.maxrate,
            "-bufsize",
            preset.bufsize,
        ]
    return [
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        str(preset.crf),
        "-maxrate",
        preset.maxrate,
        "-bufsize",
        preset.bufsize,
        "-threads",
        "2",
    ]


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


def sample_timestamps(
    duration: float | None,
    count: int,
    *,
    randomize: bool = False,
    segment_duration: float = 0.0,
    rng: random.Random | None = None,
) -> list[float]:
    if count <= 0:
        return []

    if segment_duration > 0.0:
        if duration is None or duration <= PREVIEW_SHORT_THRESHOLD:
            return []
        usable = max(0.0, duration - segment_duration)
        if usable <= 0.1:
            return []
        if not randomize:
            return [
                round(usable * (i + 0.5) / count, 2)
                for i in range(count)
            ]

        window_start = duration * 0.05
        window_end = duration * 0.95
        if window_end - window_start < count * segment_duration:
            window_start = 0.0
            window_end = duration
        if window_end - window_start < count * segment_duration:
            return []

        bucket_width = (window_end - window_start) / count
        rand = rng if rng is not None else random
        max_start = max(0.0, math.floor((duration - segment_duration) * 100) / 100)
        timestamps: list[float] = []
        for i in range(count):
            bucket_start = window_start + i * bucket_width
            bucket_end = window_start + (i + 1) * bucket_width
            lo = math.ceil(bucket_start * 100) / 100
            hi = min(math.floor((bucket_end - segment_duration) * 100) / 100, max_start)
            if hi <= lo:
                ts = min(round(bucket_start, 2), max_start)
            else:
                ts = round(rand.uniform(lo, hi), 2)
                ts = max(lo, min(ts, hi))
            timestamps.append(max(0.0, ts))
        return timestamps

    if duration is None or duration <= 0.1:
        return [0.0 for _ in range(count)]

    max_seek = max(0.0, round(duration - 0.05, 2))
    if not randomize:
        return [
            max(0.0, min(round(duration * (i + 1) / (count + 1), 2), max_seek))
            for i in range(count)
        ]

    window_start = duration * 0.05
    window_end = min(duration * 0.95, max_seek)
    if window_end <= window_start:
        window_start = 0.0
        window_end = max_seek
    bucket_width = (window_end - window_start) / count
    rand = rng if rng is not None else random
    return [
        max(
            0.0,
            min(
                round(
                    rand.uniform(
                        window_start + i * bucket_width,
                        window_start + (i + 1) * bucket_width,
                    ),
                    2,
                ),
                max_seek,
            ),
        )
        for i in range(count)
    ]


def _build_preview_segment_timestamps(
    duration: float | None,
    *,
    segment_count: int = PREVIEW_SEGMENT_COUNT,
    segment_duration: float = PREVIEW_SEGMENT_DURATION,
    randomize: bool = False,
    rng: random.Random | None = None,
) -> list[float]:
    return sample_timestamps(
        duration,
        segment_count,
        randomize=randomize,
        segment_duration=segment_duration,
        rng=rng,
    )


def _build_thumbnail_cmd(
    ffmpeg_path: str,
    file_path: Path,
    temp_path: Path,
    seek: float,
    *,
    hwaccel: str | None = None,
) -> list[str]:
    cmd = [ffmpeg_path, "-nostdin", "-y", "-hide_banner", "-loglevel", "error"]
    if hwaccel:
        cmd.extend(["-hwaccel", hwaccel])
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
    return cmd


def _build_single_frame_cmd(
    ffmpeg_path: str,
    file_path: Path,
    temp_path: Path,
    timestamp: float,
    *,
    hwaccel: str | None = None,
) -> list[str]:
    cmd = [ffmpeg_path, "-nostdin", "-y", "-hide_banner", "-loglevel", "error"]
    if hwaccel:
        cmd.extend(["-hwaccel", hwaccel])
    if timestamp > 0.0:
        cmd.extend(["-ss", str(timestamp)])
    cmd.extend(
        [
            "-i",
            str(file_path),
            "-frames:v",
            "1",
            "-vf",
            f"scale={THUMB_WIDTH}:-2",
            "-q:v",
            "4",
            str(temp_path),
        ]
    )
    return cmd


def _scale_filter(preset: PreviewQualityPreset) -> str:
    return f"scale='min({preset.width},trunc(iw/2)*2)':-2,fps={preset.fps},setsar=1,format=yuv420p"


def _build_stitched_preview_cmd(
    ffmpeg_path: str,
    file_path: Path,
    temp_path: Path,
    timestamps: list[float],
    *,
    segment_duration: float = PREVIEW_SEGMENT_DURATION,
    codec: str = "libx264",
    hwaccel: str | None = None,
    preset: PreviewQualityPreset | None = None,
) -> list[str]:
    resolved_preset = preset or PREVIEW_QUALITY_PRESETS[DEFAULT_PREVIEW_QUALITY]
    cmd = [ffmpeg_path, "-nostdin", "-y", "-hide_banner", "-loglevel", "error"]
    for ts in timestamps:
        if hwaccel:
            cmd.extend(["-hwaccel", hwaccel])
        if ts > 0.0:
            cmd.extend(["-ss", str(ts)])
        cmd.extend(["-t", str(segment_duration), "-i", str(file_path)])

    filter_expr = _scale_filter(resolved_preset)
    filter_parts = [
        f"[{idx}:v]{filter_expr},setpts=PTS-STARTPTS[v{idx}]"
        for idx in range(len(timestamps))
    ]
    concat_inputs = "".join(f"[v{idx}]" for idx in range(len(timestamps)))
    filter_parts.append(f"{concat_inputs}concat=n={len(timestamps)}:v=1:a=0[outv]")

    cmd.extend(
        [
            "-filter_complex",
            ";".join(filter_parts),
            "-map",
            "[outv]",
            "-an",
            *build_video_encoder_args(codec, resolved_preset),
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            "-f",
            "mp4",
            str(temp_path),
        ]
    )
    return cmd


def _build_single_preview_cmd(
    ffmpeg_path: str,
    file_path: Path,
    temp_path: Path,
    *,
    max_duration: float = PREVIEW_MAX_SINGLE_DURATION,
    codec: str = "libx264",
    hwaccel: str | None = None,
    preset: PreviewQualityPreset | None = None,
) -> list[str]:
    resolved_preset = preset or PREVIEW_QUALITY_PRESETS[DEFAULT_PREVIEW_QUALITY]
    cmd = [ffmpeg_path, "-nostdin", "-y", "-hide_banner", "-loglevel", "error"]
    if hwaccel:
        cmd.extend(["-hwaccel", hwaccel])
    cmd.extend(
        [
            "-t",
            str(max_duration),
            "-i",
            str(file_path),
            "-vf",
            _scale_filter(resolved_preset),
            "-an",
            *build_video_encoder_args(codec, resolved_preset),
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            "-f",
            "mp4",
            str(temp_path),
        ]
    )
    return cmd


class FFmpegMediaProcessor:
    def __init__(
        self,
        bin_dir: Path | None = None,
        *,
        hardware_accel: str = DEFAULT_HARDWARE_ACCEL,
        preview_quality: str = DEFAULT_PREVIEW_QUALITY,
        hardware_accel_provider: Callable[[], str] | None = None,
        preview_quality_provider: Callable[[], str] | None = None,
    ) -> None:
        self._bin_dir = bin_dir
        self._hardware_accel = hardware_accel
        self._preview_quality = preview_quality
        self._hardware_accel_provider = hardware_accel_provider
        self._preview_quality_provider = preview_quality_provider
        self._encoder_lock = threading.Lock()
        self._encoder_cache: dict[str, EncoderInfo] = {}

    def _get_ffprobe(self) -> str | None:
        info = resolve_binary("ffprobe", self._bin_dir)
        return info.path if info.available else None

    def _get_ffmpeg(self) -> str | None:
        info = resolve_binary("ffmpeg", self._bin_dir)
        return info.path if info.available else None

    def _resolve_hardware_accel(self, override: str | None = None) -> str:
        if override in {"auto", "cpu"}:
            return override
        if self._hardware_accel_provider is not None:
            try:
                val = self._hardware_accel_provider()
                if val in {"auto", "cpu"}:
                    return val
            except Exception:
                pass
        return self._hardware_accel if self._hardware_accel in {"auto", "cpu"} else DEFAULT_HARDWARE_ACCEL

    def _resolve_preview_quality(self, override: str | None = None) -> PreviewQualityPreset:
        if override is not None:
            return resolve_preview_quality(override)
        if self._preview_quality_provider is not None:
            try:
                val = self._preview_quality_provider()
                return resolve_preview_quality(val)
            except Exception:
                pass
        return resolve_preview_quality(self._preview_quality)

    def detect_encoder(self, *, force_refresh: bool = False) -> EncoderInfo | None:
        ffmpeg_path = self._get_ffmpeg()
        if not ffmpeg_path:
            return None
        with self._encoder_lock:
            if not force_refresh and ffmpeg_path in self._encoder_cache:
                return self._encoder_cache[ffmpeg_path]
        detected = probe_h264_encoder(ffmpeg_path)
        with self._encoder_lock:
            self._encoder_cache[ffmpeg_path] = detected
        return detected

    def get_encoder_status(self) -> dict[str, object]:
        detected = self.detect_encoder()
        mode = self._resolve_hardware_accel()
        if detected is None:
            return {
                "available": False,
                "codec": None,
                "label": "Unavailable (ffmpeg.exe missing)",
                "is_hardware": False,
                "hwaccel": None,
                "mode": mode,
                "active_codec": None,
                "active_label": "Unavailable (ffmpeg.exe missing)",
            }
        active = CPU_ENCODER if mode == "cpu" else detected
        return {
            "available": True,
            "codec": detected.codec,
            "label": detected.label,
            "is_hardware": detected.is_hardware,
            "hwaccel": detected.hwaccel,
            "mode": mode,
            "active_codec": active.codec,
            "active_label": active.label,
        }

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
                creationflags=_PREVIEW_SUBPROCESS_FLAGS,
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

    def _run_thumb_command(
        self,
        cmd: list[str],
        temp_path: Path,
    ) -> tuple[bool, str | None, str | None]:
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=THUMB_TIMEOUT_SECONDS,
                check=False,
                creationflags=_PREVIEW_SUBPROCESS_FLAGS,
            )
        except subprocess.TimeoutExpired:
            temp_path.unlink(missing_ok=True)
            return False, "thumb_timeout", f"ffmpeg timed out after {THUMB_TIMEOUT_SECONDS}s"
        except OSError as exc:
            temp_path.unlink(missing_ok=True)
            return False, "thumb_os_error", str(exc)

        if proc.returncode != 0 or not temp_path.is_file() or temp_path.stat().st_size == 0:
            temp_path.unlink(missing_ok=True)
            detail = (proc.stderr or proc.stdout or "").strip().splitlines()
            msg = detail[0] if detail else f"ffmpeg exited with code {proc.returncode}"
            return False, "thumb_failed", msg

        return True, None, None

    def generate_thumbnail(
        self,
        file_path: Path,
        output_path: Path,
        *,
        duration: float | None = None,
        hardware_accel: str | None = None,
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
        hw_mode = self._resolve_hardware_accel(hardware_accel)
        hwaccel_attempts: list[str | None] = (
            [_DEFAULT_HWACCEL, None] if hw_mode == "auto" else [None]
        )

        last_err_code: str | None = "thumb_failed"
        last_err_msg: str | None = "Thumbnail extraction failed"
        for hwaccel in hwaccel_attempts:
            cmd = _build_thumbnail_cmd(
                ffmpeg_path, file_path, temp_path, seek, hwaccel=hwaccel
            )
            ok, err_code, err_msg = self._run_thumb_command(cmd, temp_path)
            if ok:
                os.replace(temp_path, output_path)
                return ThumbnailResult(ok=True, output_path=output_path)
            last_err_code = err_code
            last_err_msg = err_msg
            if err_code == "thumb_timeout":
                break
            if hwaccel is not None:
                logger.warning(
                    "Thumbnail GPU decode (%s) failed for %s (%s); retrying on CPU",
                    hwaccel,
                    file_path.name,
                    err_msg,
                )

        return ThumbnailResult(
            ok=False,
            error_code=last_err_code,
            error_message=last_err_msg,
        )

    def _extract_single_frame(
        self,
        ffmpeg_path: str,
        file_path: Path,
        output_path: Path,
        timestamp: float,
        *,
        hwaccel: str | None = None,
    ) -> bool:
        temp_path = output_path.with_name(f"{output_path.stem}.tmp{output_path.suffix}")
        hwaccel_attempts: list[str | None] = [hwaccel, None] if hwaccel else [None]
        for current_hwaccel in hwaccel_attempts:
            cmd = _build_single_frame_cmd(
                ffmpeg_path,
                file_path,
                temp_path,
                timestamp,
                hwaccel=current_hwaccel,
            )
            ok, err_code, _ = self._run_thumb_command(cmd, temp_path)
            if ok:
                os.replace(temp_path, output_path)
                return True
            if err_code == "thumb_timeout":
                break
        return False

    def extract_thumbnail_candidates(
        self,
        file_path: Path,
        output_dir: Path,
        *,
        duration: float | None = None,
        count: int = 5,
        randomize: bool = False,
        hardware_accel: str | None = None,
    ) -> ThumbnailCandidatesResult:
        ffmpeg_path = self._get_ffmpeg()
        if not ffmpeg_path:
            return ThumbnailCandidatesResult(
                ok=False,
                error_code="binary_missing",
                error_message="ffmpeg binary not found in ./bin/ffmpeg.exe",
            )
        if not file_path.is_file():
            return ThumbnailCandidatesResult(
                ok=False,
                error_code="file_missing",
                error_message=f"File not found: {file_path}",
            )

        resolved_duration = duration
        if resolved_duration is None:
            probed = self.probe(file_path)
            if probed.ok:
                resolved_duration = probed.duration

        timestamps = sample_timestamps(
            resolved_duration,
            count,
            randomize=randomize,
            segment_duration=0.0,
        )

        output_dir.mkdir(parents=True, exist_ok=True)
        for old_frame in output_dir.glob("frame_*.jpg"):
            old_frame.unlink(missing_ok=True)

        hw_mode = self._resolve_hardware_accel(hardware_accel)
        hwaccel = _DEFAULT_HWACCEL if hw_mode == "auto" else None

        candidates: list[ThumbnailCandidate] = []
        for index, ts in enumerate(timestamps):
            frame_path = output_dir / f"frame_{index}.jpg"
            extracted = self._extract_single_frame(
                ffmpeg_path, file_path, frame_path, ts, hwaccel=hwaccel
            )
            actual_ts = ts
            if not extracted and ts > 0.0:
                extracted = self._extract_single_frame(
                    ffmpeg_path, file_path, frame_path, 0.0, hwaccel=hwaccel
                )
                actual_ts = 0.0
            if extracted:
                candidates.append(
                    ThumbnailCandidate(
                        index=index,
                        timestamp=actual_ts,
                        output_path=frame_path,
                    )
                )

        if not candidates:
            return ThumbnailCandidatesResult(
                ok=False,
                error_code="candidates_failed",
                error_message="Failed to extract any candidate thumbnail frames",
            )

        return ThumbnailCandidatesResult(ok=True, candidates=tuple(candidates))

    def _run_preview_command(
        self,
        cmd: list[str],
        temp_path: Path,
        *,
        timeout: float,
        cancel_event: threading.Event | None,
    ) -> tuple[bool, str | None, str | None]:
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                creationflags=_PREVIEW_SUBPROCESS_FLAGS,
            )
        except OSError as exc:
            temp_path.unlink(missing_ok=True)
            return False, "preview_os_error", str(exc)

        deadline = time.monotonic() + timeout
        stderr_out = ""
        try:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    proc.terminate()
                    try:
                        proc.communicate(timeout=2.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.communicate()
                    temp_path.unlink(missing_ok=True)
                    return False, "cancelled", "Preview generation cancelled"

                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    proc.terminate()
                    try:
                        proc.communicate(timeout=2.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.communicate()
                    temp_path.unlink(missing_ok=True)
                    return (
                        False,
                        "preview_timeout",
                        f"ffmpeg timed out after {int(timeout)}s",
                    )

                try:
                    _, stderr_data = proc.communicate(timeout=min(0.15, remaining))
                    stderr_out = stderr_data or ""
                    break
                except subprocess.TimeoutExpired:
                    continue
        except OSError as exc:
            temp_path.unlink(missing_ok=True)
            return False, "preview_os_error", str(exc)

        if proc.returncode != 0 or not temp_path.is_file() or temp_path.stat().st_size == 0:
            temp_path.unlink(missing_ok=True)
            detail = stderr_out.strip().splitlines()
            msg = detail[0] if detail else f"ffmpeg exited with code {proc.returncode}"
            return False, "preview_failed", msg

        return True, None, None

    def _run_preview_with_encoder(
        self,
        ffmpeg_path: str,
        file_path: Path,
        temp_path: Path,
        timestamps: list[float],
        resolved_duration: float | None,
        *,
        codec: str,
        hwaccel: str | None,
        preset: PreviewQualityPreset,
        cancel_event: threading.Event | None,
    ) -> tuple[bool, float | None, str | None, str | None]:
        if timestamps:
            cmd = _build_stitched_preview_cmd(
                ffmpeg_path,
                file_path,
                temp_path,
                timestamps,
                codec=codec,
                hwaccel=hwaccel,
                preset=preset,
            )
            ok, err_code, err_msg = self._run_preview_command(
                cmd,
                temp_path,
                timeout=PREVIEW_TIMEOUT_SECONDS,
                cancel_event=cancel_event,
            )
            expected_duration: float | None = round(
                len(timestamps) * PREVIEW_SEGMENT_DURATION, 2
            )
            if ok or err_code in {"cancelled", "preview_timeout"}:
                return ok, expected_duration, err_code, err_msg

            fallback_cmd = _build_single_preview_cmd(
                ffmpeg_path,
                file_path,
                temp_path,
                codec=codec,
                hwaccel=hwaccel,
                preset=preset,
            )
            ok, err_code, err_msg = self._run_preview_command(
                fallback_cmd,
                temp_path,
                timeout=PREVIEW_TIMEOUT_SECONDS,
                cancel_event=cancel_event,
            )
            return ok, PREVIEW_MAX_SINGLE_DURATION, err_code, err_msg

        single_cmd = _build_single_preview_cmd(
            ffmpeg_path,
            file_path,
            temp_path,
            codec=codec,
            hwaccel=hwaccel,
            preset=preset,
        )
        ok, err_code, err_msg = self._run_preview_command(
            single_cmd,
            temp_path,
            timeout=PREVIEW_TIMEOUT_SECONDS,
            cancel_event=cancel_event,
        )
        expected_duration = (
            min(resolved_duration, PREVIEW_MAX_SINGLE_DURATION)
            if resolved_duration is not None and resolved_duration > 0
            else None
        )
        return ok, expected_duration, err_code, err_msg

    def generate_preview(
        self,
        file_path: Path,
        output_path: Path,
        *,
        duration: float | None = None,
        cancel_event: threading.Event | None = None,
        randomize: bool = False,
        hardware_accel: str | None = None,
        preview_quality: str | None = None,
    ) -> PreviewResult:
        ffmpeg_path = self._get_ffmpeg()
        if not ffmpeg_path:
            return PreviewResult(
                ok=False,
                error_code="binary_missing",
                error_message="ffmpeg binary not found in ./bin/ffmpeg.exe",
            )
        if not file_path.is_file():
            return PreviewResult(
                ok=False,
                error_code="file_missing",
                error_message=f"File not found: {file_path}",
            )
        if cancel_event is not None and cancel_event.is_set():
            return PreviewResult(
                ok=False,
                error_code="cancelled",
                error_message="Preview generation cancelled",
            )

        resolved_duration = duration
        if resolved_duration is None:
            probed = self.probe(file_path)
            if probed.ok:
                resolved_duration = probed.duration

        preset = self._resolve_preview_quality(preview_quality)
        hw_mode = self._resolve_hardware_accel(hardware_accel)
        primary_encoder = (
            CPU_ENCODER if hw_mode == "cpu" else (self.detect_encoder() or CPU_ENCODER)
        )

        output_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = output_path.with_name(f"{output_path.stem}.tmp{output_path.suffix}")
        timestamps = _build_preview_segment_timestamps(
            resolved_duration,
            randomize=randomize,
        )

        attempts: list[EncoderInfo] = [primary_encoder]
        if primary_encoder.is_hardware or primary_encoder.hwaccel is not None:
            attempts.append(CPU_ENCODER)

        last_err_code: str | None = "preview_failed"
        last_err_msg: str | None = "Preview generation failed"

        for idx, encoder in enumerate(attempts):
            is_fallback = idx > 0
            ok, expected_duration, err_code, err_msg = self._run_preview_with_encoder(
                ffmpeg_path,
                file_path,
                temp_path,
                timestamps,
                resolved_duration,
                codec=encoder.codec,
                hwaccel=encoder.hwaccel,
                preset=preset,
                cancel_event=cancel_event,
            )
            if ok:
                os.replace(temp_path, output_path)
                return PreviewResult(
                    ok=True,
                    output_path=output_path,
                    duration=expected_duration,
                    encoder=encoder.codec,
                    used_fallback=is_fallback,
                )
            last_err_code = err_code
            last_err_msg = err_msg
            if err_code in {"cancelled", "preview_timeout"}:
                break
            if idx + 1 < len(attempts):
                logger.warning(
                    "Preview GPU encode/decode (%s/%s) failed for %s (%s); falling back to CPU (libx264)",
                    encoder.codec,
                    encoder.hwaccel,
                    file_path.name,
                    err_msg,
                )

        return PreviewResult(
            ok=False,
            error_code=last_err_code,
            error_message=last_err_msg,
        )
