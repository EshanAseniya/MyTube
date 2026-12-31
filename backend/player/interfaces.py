from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

ProgressCallback = Callable[[float, float | None, bool], None]
ExitCallback = Callable[[float | None, float | None, bool], None]
WindowSizeCallback = Callable[[int, int], None]


@dataclass(frozen=True)
class LaunchRequest:
    session_id: str
    pipe_name: str
    library_id: int
    video_id: int
    history_id: int
    file_path: Path
    title: str
    start_position: float
    duration: float | None
    window_geometry: str | None = None
    autofit_larger: str | None = None
    input_conf_path: Path | None = None
    mpv_config_dir: Path | None = None


@dataclass(frozen=True)
class PlaybackSessionInfo:
    session_id: str
    library_id: int
    video_id: int
    history_id: int
    pipe_name: str
    pid: int | None
    start_position: float
    current_position: float
    duration: float | None
    watch_status: str
    active: bool
    started_at: str


@dataclass(frozen=True)
class PlayResult:
    ok: bool
    session: PlaybackSessionInfo | None = None
    error_code: str | None = None
    error_message: str | None = None


class PlayerAdapter(Protocol):
    def check_available(self) -> tuple[bool, str | None]:
        ...

    def launch(
        self,
        request: LaunchRequest,
        *,
        on_progress: ProgressCallback,
        on_exit: ExitCallback,
        on_window_size: WindowSizeCallback | None = None,
    ) -> PlayResult:
        ...

    def list_active_sessions(
        self,
        library_id: int | None = None,
    ) -> list[PlaybackSessionInfo]:
        ...

    def shutdown(self, *, terminate_processes: bool = False) -> None:
        ...
