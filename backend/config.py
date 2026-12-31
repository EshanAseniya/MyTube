from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "MyTube"
APP_VERSION = "0.1.1"

ROOT_DIR = Path(__file__).resolve().parent.parent
BIN_DIR = ROOT_DIR / "bin"
CACHE_DIR = ROOT_DIR / ".cache"
APP_PROFILE_DIR = CACHE_DIR / "browser-profile"
SERVER_PID_FILE = CACHE_DIR / "mytube-server.pid"
DB_PATH = ROOT_DIR / "mytube.db"
FRONTEND_DIST_DIR = ROOT_DIR / "frontend" / "dist"

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765

DEFAULT_APP_WINDOW_WIDTH = 1280
DEFAULT_APP_WINDOW_HEIGHT = 800
MIN_APP_WINDOW_WIDTH = 760
MIN_APP_WINDOW_HEIGHT = 480
MAX_APP_WINDOW_WIDTH = 7680
MAX_APP_WINDOW_HEIGHT = 4320


@dataclass(frozen=True)
class BinarySpec:
    name: str
    candidates: tuple[Path, ...]
    expected_path: str
    download_hint: str


@dataclass(frozen=True)
class BinaryInfo:
    name: str
    available: bool
    path: str | None
    expected_path: str
    download_hint: str


BINARY_SPECS: dict[str, BinarySpec] = {
    "ffmpeg": BinarySpec(
        name="ffmpeg",
        candidates=(Path("ffmpeg.exe"), Path("ffmpeg") / "ffmpeg.exe"),
        expected_path="./bin/ffmpeg.exe",
        download_hint="gyan.dev/ffmpeg/builds (static essentials)",
    ),
    "ffprobe": BinarySpec(
        name="ffprobe",
        candidates=(
            Path("ffprobe.exe"),
            Path("ffmpeg") / "ffprobe.exe",
            Path("ffprobe") / "ffprobe.exe",
        ),
        expected_path="./bin/ffprobe.exe",
        download_hint="gyan.dev/ffmpeg/builds (static essentials)",
    ),
    "mpv": BinarySpec(
        name="mpv",
        candidates=(Path("mpv") / "mpv.exe", Path("mpv.exe")),
        expected_path="./bin/mpv/mpv.exe",
        download_hint="shinchiro/mpv-winbuild-cmake",
    ),
}


def _env_path(var_name: str) -> Path | None:
    raw = os.environ.get(var_name, "").strip()
    return Path(raw) if raw else None


def get_app_dir() -> Path:
    """Return the read-only application root (MYTUBE_APP_DIR or repo ROOT_DIR)."""
    override = _env_path("MYTUBE_APP_DIR")
    return override if override is not None else ROOT_DIR


def get_data_dir() -> Path:
    """Return the writable data root (MYTUBE_DATA_DIR or repo ROOT_DIR in dev mode)."""
    override = _env_path("MYTUBE_DATA_DIR")
    return override if override is not None else ROOT_DIR


def is_installed_mode(data_dir: Path | None = None) -> bool:
    """True when running with an explicit writable data directory separate from dev defaults."""
    return data_dir is not None or _env_path("MYTUBE_DATA_DIR") is not None


def get_bin_dir(app_dir: Path | None = None) -> Path:
    if app_dir is not None:
        return app_dir / "bin"
    override = _env_path("MYTUBE_BIN_DIR")
    if override is not None:
        return override
    return get_app_dir() / "bin"


def get_frontend_dist_dir(app_dir: Path | None = None) -> Path:
    base = app_dir if app_dir is not None else get_app_dir()
    return base / "frontend" / "dist"


def get_db_path(data_dir: Path | None = None) -> Path:
    if data_dir is not None:
        return data_dir / "mytube.db"
    override = _env_path("MYTUBE_DB_PATH")
    if override is not None:
        return override
    return get_data_dir() / "mytube.db"


def get_cache_dir(data_dir: Path | None = None) -> Path:
    if data_dir is not None:
        return data_dir / "cache"
    env_data = _env_path("MYTUBE_DATA_DIR")
    if env_data is not None:
        return env_data / "cache"
    return CACHE_DIR


def get_mpv_config_dir(data_dir: Path | None = None) -> Path:
    if data_dir is not None:
        return data_dir / "mpv"
    env_data = _env_path("MYTUBE_DATA_DIR")
    if env_data is not None:
        return env_data / "mpv"
    return CACHE_DIR / "mpv"


def get_logs_dir(data_dir: Path | None = None) -> Path:
    if data_dir is not None:
        return data_dir / "logs"
    env_data = _env_path("MYTUBE_DATA_DIR")
    if env_data is not None:
        return env_data / "logs"
    return CACHE_DIR / "logs"


def get_backups_dir(data_dir: Path | None = None) -> Path:
    if data_dir is not None:
        return data_dir / "backups"
    env_data = _env_path("MYTUBE_DATA_DIR")
    if env_data is not None:
        return env_data / "backups"
    return CACHE_DIR / "backups"


def get_server_pid_file(data_dir: Path | None = None) -> Path:
    return get_cache_dir(data_dir) / "mytube-server.pid"


def resolve_binary(name: str, bin_dir: Path | None = None) -> BinaryInfo:
    if name not in BINARY_SPECS:
        raise ValueError(f"Unknown binary: {name}")
    spec = BINARY_SPECS[name]
    base = bin_dir if bin_dir is not None else get_bin_dir()
    for rel in spec.candidates:
        candidate = base / rel
        if candidate.is_file():
            return BinaryInfo(
                name=spec.name,
                available=True,
                path=str(candidate),
                expected_path=spec.expected_path,
                download_hint=spec.download_hint,
            )
    return BinaryInfo(
        name=spec.name,
        available=False,
        path=None,
        expected_path=spec.expected_path,
        download_hint=spec.download_hint,
    )


def get_binaries_status(bin_dir: Path | None = None) -> dict[str, BinaryInfo]:
    base = bin_dir if bin_dir is not None else get_bin_dir()
    return {name: resolve_binary(name, base) for name in BINARY_SPECS}
