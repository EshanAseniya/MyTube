from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from backend.config import (
    DEFAULT_APP_WINDOW_HEIGHT,
    DEFAULT_APP_WINDOW_WIDTH,
    MAX_APP_WINDOW_HEIGHT,
    MAX_APP_WINDOW_WIDTH,
    MIN_APP_WINDOW_HEIGHT,
    MIN_APP_WINDOW_WIDTH,
)
from backend.db.schema import connect, init_connection

SettingValueType = Literal["bool", "int", "str", "enum"]


class SettingValidationError(ValueError):
    """Raised when a setting key or value fails registry validation."""


@dataclass(frozen=True)
class SettingSpec:
    key: str
    default: Any
    value_type: SettingValueType
    choices: tuple[Any, ...] = ()
    min_value: int | None = None
    max_value: int | None = None
    description: str = ""


SETTINGS_REGISTRY: dict[str, SettingSpec] = {
    "appearance.theme": SettingSpec(
        key="appearance.theme",
        default="dark",
        value_type="enum",
        choices=("dark", "light"),
        description="Active UI color theme.",
    ),
    "appearance.font_scale": SettingSpec(
        key="appearance.font_scale",
        default=100,
        value_type="int",
        min_value=85,
        max_value=130,
        description="Global UI font scale percentage (85 to 130).",
    ),
    "appearance.grid_columns": SettingSpec(
        key="appearance.grid_columns",
        default=4,
        value_type="int",
        min_value=2,
        max_value=8,
        description="Number of video card columns per row in the library grid.",
    ),
    "appearance.sidebar_collapsed": SettingSpec(
        key="appearance.sidebar_collapsed",
        default=False,
        value_type="bool",
        description="Whether the left navigation sidebar is collapsed.",
    ),
    "appearance.reduce_motion": SettingSpec(
        key="appearance.reduce_motion",
        default=False,
        value_type="bool",
        description="Reduce UI transitions and animations across the app.",
    ),
    "appearance.library_card_size": SettingSpec(
        key="appearance.library_card_size",
        default="md",
        value_type="enum",
        choices=("sm", "md", "lg"),
        description="Card size preset for the Libraries overview grid (sm, md, lg).",
    ),
    "app.remember_window_size": SettingSpec(
        key="app.remember_window_size",
        default=True,
        value_type="bool",
        description="Remember the last app window size across launches.",
    ),
    "app.window_width": SettingSpec(
        key="app.window_width",
        default=DEFAULT_APP_WINDOW_WIDTH,
        value_type="int",
        min_value=MIN_APP_WINDOW_WIDTH,
        max_value=MAX_APP_WINDOW_WIDTH,
        description="Saved app window width in CSS pixels.",
    ),
    "app.window_height": SettingSpec(
        key="app.window_height",
        default=DEFAULT_APP_WINDOW_HEIGHT,
        value_type="int",
        min_value=MIN_APP_WINDOW_HEIGHT,
        max_value=MAX_APP_WINDOW_HEIGHT,
        description="Saved app window height in CSS pixels.",
    ),
    "app.start_on_login": SettingSpec(
        key="app.start_on_login",
        default=False,
        value_type="bool",
        description="Start the MyTube background server quietly on Windows sign-in.",
    ),
    "app.close_to_tray": SettingSpec(
        key="app.close_to_tray",
        default=True,
        value_type="bool",
        description="Minimize MyTube to the system tray instead of quitting when closing the window.",
    ),
    "playback.default_click_action": SettingSpec(
        key="playback.default_click_action",
        default="from_start",
        value_type="enum",
        choices=("from_start", "resume"),
        description="Default action when clicking a video card.",
    ),
    "player.remember_window_size": SettingSpec(
        key="player.remember_window_size",
        default=True,
        value_type="bool",
        description="Remember the last mpv window size globally across videos.",
    ),
    "player.window_width": SettingSpec(
        key="player.window_width",
        default=960,
        value_type="int",
        min_value=320,
        max_value=7680,
        description="Saved global mpv window width in pixels.",
    ),
    "player.window_height": SettingSpec(
        key="player.window_height",
        default=540,
        value_type="int",
        min_value=180,
        max_value=4320,
        description="Saved global mpv window height in pixels.",
    ),
    "player.double_click_pause": SettingSpec(
        key="player.double_click_pause",
        default=True,
        value_type="bool",
        description="Enable double-click to pause/play in mpv via managed input.conf.",
    ),
    "media.previews_enabled": SettingSpec(
        key="media.previews_enabled",
        default=True,
        value_type="bool",
        description="Allow generating muted hover previews across the app.",
    ),
    "media.hardware_accel": SettingSpec(
        key="media.hardware_accel",
        default="auto",
        value_type="enum",
        choices=("auto", "cpu"),
        description="Hardware acceleration mode for thumbnail and hover preview encoding.",
    ),
    "media.preview_quality": SettingSpec(
        key="media.preview_quality",
        default="high",
        value_type="enum",
        choices=("standard", "high", "ultra"),
        description="Resolution, frame rate, and bitrate cap preset for H.264 MP4 hover previews.",
    ),
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_default_settings() -> dict[str, Any]:
    return {key: spec.default for key, spec in SETTINGS_REGISTRY.items()}


def validate_setting_value(key: str, value: Any) -> Any:
    spec = SETTINGS_REGISTRY.get(key)
    if spec is None:
        raise SettingValidationError(f"Unknown setting key: {key!r}")

    if spec.value_type == "bool":
        if not isinstance(value, bool):
            raise SettingValidationError(
                f"Setting {key!r} must be a boolean, got {type(value).__name__}"
            )
        return value

    if spec.value_type == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            raise SettingValidationError(
                f"Setting {key!r} must be an integer, got {type(value).__name__}"
            )
        if spec.min_value is not None and value < spec.min_value:
            raise SettingValidationError(
                f"Setting {key!r} must be >= {spec.min_value}, got {value}"
            )
        if spec.max_value is not None and value > spec.max_value:
            raise SettingValidationError(
                f"Setting {key!r} must be <= {spec.max_value}, got {value}"
            )
        return value

    if spec.value_type == "str":
        if not isinstance(value, str):
            raise SettingValidationError(
                f"Setting {key!r} must be a string, got {type(value).__name__}"
            )
        return value

    if spec.value_type == "enum":
        if value not in spec.choices:
            choices_str = ", ".join(repr(c) for c in spec.choices)
            raise SettingValidationError(
                f"Setting {key!r} must be one of ({choices_str}), got {value!r}"
            )
        return value

    raise SettingValidationError(f"Unsupported value type for {key!r}")


def get_all_settings(db_path: Path) -> dict[str, Any]:
    result = get_default_settings()
    conn = connect(db_path)
    try:
        init_connection(conn)
        rows = conn.execute("SELECT key, value_json FROM app_settings").fetchall()
        for row in rows:
            key = str(row["key"])
            if key not in SETTINGS_REGISTRY:
                continue
            try:
                raw_value = json.loads(str(row["value_json"]))
                result[key] = validate_setting_value(key, raw_value)
            except (ValueError, SettingValidationError):
                # Keep default value if stored JSON is corrupted or invalid.
                continue
    finally:
        conn.close()
    return result


def get_setting(db_path: Path, key: str) -> Any:
    if key not in SETTINGS_REGISTRY:
        raise SettingValidationError(f"Unknown setting key: {key!r}")
    return get_all_settings(db_path)[key]


def update_settings(db_path: Path, updates: dict[str, Any]) -> dict[str, Any]:
    validated: dict[str, Any] = {}
    for key, value in updates.items():
        validated[key] = validate_setting_value(key, value)

    if not validated:
        return get_all_settings(db_path)

    now = _now_iso()
    conn = connect(db_path)
    try:
        init_connection(conn)
        conn.execute("BEGIN IMMEDIATE")
        try:
            for key, value in validated.items():
                conn.execute(
                    """
                    INSERT INTO app_settings (key, value_json, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET
                        value_json = excluded.value_json,
                        updated_at = excluded.updated_at
                    """,
                    (key, json.dumps(value), now),
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    finally:
        conn.close()

    return get_all_settings(db_path)


def reset_settings(
    db_path: Path,
    keys: list[str] | None = None,
) -> dict[str, Any]:
    if keys is not None:
        for key in keys:
            if key not in SETTINGS_REGISTRY:
                raise SettingValidationError(f"Unknown setting key: {key!r}")

    conn = connect(db_path)
    try:
        init_connection(conn)
        if keys is None:
            conn.execute("DELETE FROM app_settings")
        elif keys:
            placeholders = ",".join("?" for _ in keys)
            conn.execute(
                f"DELETE FROM app_settings WHERE key IN ({placeholders})",
                tuple(keys),
            )
        conn.commit()
    finally:
        conn.close()

    return get_all_settings(db_path)
