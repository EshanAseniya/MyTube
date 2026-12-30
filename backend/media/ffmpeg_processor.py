from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from pathlib import Path

from backend.config import resolve_binary
from backend.media.interfaces import (
    PreviewResult,
    ProbeResult,
    ThumbnailCandidate,
    ThumbnailCandidatesResult,
    ThumbnailResult,
)

PROBE_TIMEOUT_SECONDS = 30
THUMB_TIMEOUT_SECONDS = 45
PREVIEW_TIMEOUT_SECONDS = 90
THUMB_WIDTH = 480
PREVIEW_WIDTH = 320
PREVIEW_FPS = 12
PREVIEW_SEGMENT_COUNT = 5
PREVIEW_SEGMENT_DURATION = 1.0
PREVIEW_SHORT_THRESHOLD = 6.0
PREVIEW_MAX_SINGLE_DURATION = 5.0
_SUBPROCESS_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_BELOW_NORMAL_PRIORITY_CLASS = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
_PREVIEW_SUBPROCESS_FLAGS = _SUBPROCESS_FLAGS | _BELOW_NORMAL_PRIORITY_CLASS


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


def _build_preview_segment_timestamps(
    duration: float | None,
    *,
    segment_count: int = PREVIEW_SEGMENT_COUNT,
    segment_duration: float = PREVIEW_SEGMENT_DURATION,
) -> list[float]:
    if duration is None or duration <= PREVIEW_SHORT_THRESHOLD:
        return []
    usable = max(0.0, duration - segment_duration)
    if usable <= 0.1:
        return []
    return [
        round(usable * (i + 0.5) / segment_count, 2)
        for i in range(segment_count)
    ]


def _build_stitched_preview_cmd(
    ffmpeg_path: str,
    file_path: Path,
    temp_path: Path,
    timestamps: list[float],
    *,
    segment_duration: float = PREVIEW_SEGMENT_DURATION,
) -> list[str]:
    cmd = [ffmpeg_path, "-nostdin", "-y", "-hide_banner", "-loglevel", "error"]
    for ts in timestamps:
        if ts > 0.0:
            cmd.extend(["-ss", str(ts)])
        cmd.extend(["-t", str(segment_duration), "-i", str(file_path)])

    filter_parts = [
        (
            f"[{idx}:v]scale={PREVIEW_WIDTH}:-2,fps={PREVIEW_FPS},"
            f"setsar=1,format=yuv420p,setpts=PTS-STARTPTS[v{idx}]"
        )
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
            "-c:v",
            "libvpx-vp9",
            "-deadline",
            "realtime",
            "-cpu-used",
            "8",
            "-row-mt",
            "1",
            "-crf",
            "40",
            "-b:v",
            "0",
            "-threads",
            "2",
            "-f",
            "webm",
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
) -> list[str]:
    return [
        ffmpeg_path,
        "-nostdin",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-t",
        str(max_duration),
        "-i",
        str(file_path),
        "-vf",
        f"scale={PREVIEW_WIDTH}:-2,fps={PREVIEW_FPS},setsar=1,format=yuv420p",
        "-an",
        "-c:v",
        "libvpx-vp9",
        "-deadline",
        "realtime",
        "-cpu-used",
        "8",
        "-row-mt",
        "1",
        "-crf",
        "40",
        "-b:v",
        "0",
        "-threads",
        "2",
        "-f",
        "webm",
        str(temp_path),
    ]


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

    def _extract_single_frame(
        self,
        ffmpeg_path: str,
        file_path: Path,
        output_path: Path,
        timestamp: float,
    ) -> bool:
        temp_path = output_path.with_name(f"{output_path.stem}.tmp{output_path.suffix}")
        cmd = [ffmpeg_path, "-nostdin", "-y", "-hide_banner", "-loglevel", "error"]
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
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=THUMB_TIMEOUT_SECONDS,
                check=False,
                creationflags=_SUBPROCESS_FLAGS,
            )
        except (subprocess.TimeoutExpired, OSError):
            temp_path.unlink(missing_ok=True)
            return False

        if proc.returncode != 0 or not temp_path.is_file() or temp_path.stat().st_size == 0:
            temp_path.unlink(missing_ok=True)
            return False

        os.replace(temp_path, output_path)
        return True

    def extract_thumbnail_candidates(
        self,
        file_path: Path,
        output_dir: Path,
        *,
        duration: float | None = None,
        count: int = 5,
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

        if resolved_duration is not None and resolved_duration > 0.1:
            max_seek = max(0.0, round(resolved_duration - 0.05, 2))
            timestamps = [
                max(0.0, min(round(resolved_duration * (i + 1) / (count + 1), 2), max_seek))
                for i in range(count)
            ]
        else:
            timestamps = [0.0 for _ in range(count)]

        output_dir.mkdir(parents=True, exist_ok=True)
        for old_frame in output_dir.glob("frame_*.jpg"):
            old_frame.unlink(missing_ok=True)

        candidates: list[ThumbnailCandidate] = []
        for index, ts in enumerate(timestamps):
            frame_path = output_dir / f"frame_{index}.jpg"
            extracted = self._extract_single_frame(ffmpeg_path, file_path, frame_path, ts)
            actual_ts = ts
            if not extracted and ts > 0.0:
                extracted = self._extract_single_frame(ffmpeg_path, file_path, frame_path, 0.0)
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

    def generate_preview(
        self,
        file_path: Path,
        output_path: Path,
        *,
        duration: float | None = None,
        cancel_event: threading.Event | None = None,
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

        output_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = output_path.with_name(f"{output_path.stem}.tmp{output_path.suffix}")
        timestamps = _build_preview_segment_timestamps(resolved_duration)

        expected_duration: float | None
        if timestamps:
            cmd = _build_stitched_preview_cmd(
                ffmpeg_path, file_path, temp_path, timestamps
            )
            ok, err_code, err_msg = self._run_preview_command(
                cmd,
                temp_path,
                timeout=PREVIEW_TIMEOUT_SECONDS,
                cancel_event=cancel_event,
            )
            expected_duration = round(len(timestamps) * PREVIEW_SEGMENT_DURATION, 2)
            if not ok and err_code not in {"cancelled", "preview_timeout"}:
                fallback_cmd = _build_single_preview_cmd(
                    ffmpeg_path, file_path, temp_path
                )
                ok, err_code, err_msg = self._run_preview_command(
                    fallback_cmd,
                    temp_path,
                    timeout=PREVIEW_TIMEOUT_SECONDS,
                    cancel_event=cancel_event,
                )
                expected_duration = PREVIEW_MAX_SINGLE_DURATION
        else:
            single_cmd = _build_single_preview_cmd(
                ffmpeg_path, file_path, temp_path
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

        if not ok:
            return PreviewResult(
                ok=False,
                error_code=err_code,
                error_message=err_msg,
            )

        os.replace(temp_path, output_path)
        return PreviewResult(
            ok=True,
            output_path=output_path,
            duration=expected_duration,
        )
