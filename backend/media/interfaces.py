from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import threading
from typing import Protocol


@dataclass(frozen=True)
class ProbeResult:
    ok: bool
    duration: float | None = None
    width: int | None = None
    height: int | None = None
    video_codec: str | None = None
    audio_codec: str | None = None
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class ThumbnailResult:
    ok: bool
    output_path: Path | None = None
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class ThumbnailCandidate:
    index: int
    timestamp: float
    output_path: Path


@dataclass(frozen=True)
class ThumbnailCandidatesResult:
    ok: bool
    candidates: tuple[ThumbnailCandidate, ...] = ()
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class EncoderInfo:
    codec: str
    label: str
    is_hardware: bool
    hwaccel: str | None = None


@dataclass(frozen=True)
class PreviewResult:
    ok: bool
    output_path: Path | None = None
    duration: float | None = None
    encoder: str | None = None
    used_fallback: bool = False
    error_code: str | None = None
    error_message: str | None = None


class MediaProcessor(Protocol):
    def probe(self, file_path: Path) -> ProbeResult:
        """Extract media metadata from a video file without modifying it."""
        ...

    def generate_thumbnail(
        self,
        file_path: Path,
        output_path: Path,
        *,
        duration: float | None = None,
    ) -> ThumbnailResult:
        """Generate a Phase 1 smart thumbnail into output_path."""
        ...

    def extract_thumbnail_candidates(
        self,
        file_path: Path,
        output_dir: Path,
        *,
        duration: float | None = None,
        count: int = 5,
        randomize: bool = False,
    ) -> ThumbnailCandidatesResult:
        """Extract evenly-spaced or stratified-random candidate frames into output_dir."""
        ...

    def generate_preview(
        self,
        file_path: Path,
        output_path: Path,
        *,
        duration: float | None = None,
        cancel_event: threading.Event | None = None,
        randomize: bool = False,
    ) -> PreviewResult:
        """Generate a muted stitched hover preview into output_path."""
        ...
