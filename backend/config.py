from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "MyTube"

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
        candidates=(Path("ffmpeg.exe"),),
        expected_path="./bin/ffmpeg.exe",
        download_hint="gyan.dev/ffmpeg/builds (static essentials)",
    ),
    "ffprobe": BinarySpec(
        name="ffprobe",
        candidates=(Path("ffprobe.exe"),),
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


def get_bin_dir() -> Path:
    override = os.environ.get("MYTUBE_BIN_DIR")
    return Path(override) if override else BIN_DIR


def get_db_path() -> Path:
    override = os.environ.get("MYTUBE_DB_PATH")
    return Path(override) if override else DB_PATH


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
