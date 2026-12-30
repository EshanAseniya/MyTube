from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from backend.db.schema import connect


@dataclass(frozen=True)
class VideoScanState:
    id: int
    library_id: int
    folder_id: int | None
    file_path: str
    filename: str
    title: str
    fingerprint: str | None
    file_size: int
    mtime: float
    duration: float | None
    channel_id: int | None
    category_id: int | None
    thumb_path: str | None
    is_missing: bool


@dataclass(frozen=True)
class VideoRecord:
    id: int
    library_id: int
    folder_id: int | None
    file_path: str
    filename: str
    title: str
    fingerprint: str | None
    file_size: int
    mtime: float
    duration: float | None
    width: int | None
    height: int | None
    video_codec: str | None
    audio_codec: str | None
    channel_id: int | None
    channel_name: str | None
    category_id: int | None
    category_name: str | None
    thumb_path: str | None
    preview_path: str | None
    preview_status: str
    resume_position: float
    watch_count: int
    watch_status: str
    last_watched_at: str | None
    is_missing: bool
    added_at: str
    updated_at: str


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _get_or_create_named_entity(
    conn: sqlite3.Connection,
    table: str,
    library_id: int,
    name: str,
    now: str,
) -> int:
    if table not in {"channels", "categories"}:
        raise ValueError(f"Unsupported entity table: {table}")
    cleaned = name.strip()
    row = conn.execute(
        f"SELECT id FROM {table} WHERE library_id = ? AND name = ? COLLATE NOCASE",
        (library_id, cleaned),
    ).fetchone()
    if row is not None:
        return int(row["id"])
    cursor = conn.execute(
        f"INSERT INTO {table} (library_id, name, created_at) VALUES (?, ?, ?)",
        (library_id, cleaned, now),
    )
    return int(cursor.lastrowid)


def _sync_video_fts(conn: sqlite3.Connection, library_id: int, video_id: int) -> None:
    row = conn.execute(
        """
        SELECT
            v.title,
            v.filename,
            COALESCE(ch.name, '') AS channel_name,
            COALESCE(cat.name, '') AS category_name
        FROM videos v
        LEFT JOIN channels ch
            ON ch.id = v.channel_id AND ch.library_id = v.library_id
        LEFT JOIN categories cat
            ON cat.id = v.category_id AND cat.library_id = v.library_id
        WHERE v.library_id = ? AND v.id = ?
        """,
        (library_id, video_id),
    ).fetchone()
    conn.execute(
        "DELETE FROM videos_fts WHERE library_id = ? AND video_id = ?",
        (library_id, video_id),
    )
    if row is None:
        return

    tag_rows = conn.execute(
        """
        SELECT t.name
        FROM video_tags vt
        JOIN tags t ON t.id = vt.tag_id AND t.library_id = vt.library_id
        WHERE vt.library_id = ? AND vt.video_id = ?
        ORDER BY t.name COLLATE NOCASE ASC
        """,
        (library_id, video_id),
    ).fetchall()
    person_rows = conn.execute(
        """
        SELECT p.name
        FROM video_people vp
        JOIN people p ON p.id = vp.person_id AND p.library_id = vp.library_id
        WHERE vp.library_id = ? AND vp.video_id = ?
        ORDER BY p.name COLLATE NOCASE ASC
        """,
        (library_id, video_id),
    ).fetchall()

    tags_text = " ".join(str(r["name"]) for r in tag_rows)
    people_text = " ".join(str(r["name"]) for r in person_rows)
    conn.execute(
        """
        INSERT INTO videos_fts (
            video_id, library_id, title, filename,
            tags_text, people_text, channel_name, category_name
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            video_id,
            library_id,
            str(row["title"]),
            str(row["filename"]),
            tags_text,
            people_text,
            str(row["channel_name"]),
            str(row["category_name"]),
        ),
    )


def load_library_scan_states(db_path: Path, library_id: int) -> list[VideoScanState]:
    conn = connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT
                id, library_id, folder_id, file_path, filename, title,
                fingerprint, file_size, mtime, duration, channel_id, category_id,
                thumb_path, is_missing
            FROM videos
            WHERE library_id = ?
            ORDER BY id ASC
            """,
            (library_id,),
        ).fetchall()
        return [
            VideoScanState(
                id=int(row["id"]),
                library_id=int(row["library_id"]),
                folder_id=int(row["folder_id"]) if row["folder_id"] is not None else None,
                file_path=str(row["file_path"]),
                filename=str(row["filename"]),
                title=str(row["title"]),
                fingerprint=str(row["fingerprint"]) if row["fingerprint"] is not None else None,
                file_size=int(row["file_size"]),
                mtime=float(row["mtime"]),
                duration=float(row["duration"]) if row["duration"] is not None else None,
                channel_id=int(row["channel_id"]) if row["channel_id"] is not None else None,
                category_id=int(row["category_id"]) if row["category_id"] is not None else None,
                thumb_path=str(row["thumb_path"]) if row["thumb_path"] is not None else None,
                is_missing=bool(row["is_missing"]),
            )
            for row in rows
        ]
    finally:
        conn.close()


def insert_scanned_video(
    db_path: Path,
    *,
    library_id: int,
    folder_id: int | None,
    file_path: str,
    filename: str,
    title: str,
    fingerprint: str | None,
    file_size: int,
    mtime: float,
    duration: float | None,
    width: int | None,
    height: int | None,
    video_codec: str | None,
    audio_codec: str | None,
    seed_channel_name: str | None = None,
    seed_category_name: str | None = None,
) -> int:
    now = _now_iso()
    conn = connect(db_path)
    try:
        with conn:
            channel_id = (
                _get_or_create_named_entity(
                    conn, "channels", library_id, seed_channel_name, now
                )
                if seed_channel_name
                else None
            )
            category_id = (
                _get_or_create_named_entity(
                    conn, "categories", library_id, seed_category_name, now
                )
                if seed_category_name
                else None
            )
            cursor = conn.execute(
                """
                INSERT INTO videos (
                    library_id, folder_id, file_path, filename, title,
                    fingerprint, file_size, mtime, duration, width, height,
                    video_codec, audio_codec, channel_id, category_id,
                    is_missing, added_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    library_id,
                    folder_id,
                    file_path,
                    filename,
                    title,
                    fingerprint,
                    file_size,
                    mtime,
                    duration,
                    width,
                    height,
                    video_codec,
                    audio_codec,
                    channel_id,
                    category_id,
                    now,
                    now,
                ),
            )
            video_id = int(cursor.lastrowid)
            _sync_video_fts(conn, library_id, video_id)
            return video_id
    finally:
        conn.close()


def update_video_on_rescan(
    db_path: Path,
    *,
    library_id: int,
    video_id: int,
    folder_id: int | None,
    file_path: str,
    filename: str,
    fingerprint: str | None,
    file_size: int,
    mtime: float,
    duration: float | None,
    width: int | None,
    height: int | None,
    video_codec: str | None,
    audio_codec: str | None,
    seed_channel_name: str | None = None,
    seed_category_name: str | None = None,
) -> None:
    now = _now_iso()
    conn = connect(db_path)
    try:
        with conn:
            current = conn.execute(
                """
                SELECT channel_id, category_id
                FROM videos
                WHERE library_id = ? AND id = ?
                """,
                (library_id, video_id),
            ).fetchone()
            if current is None:
                return
            channel_id = (
                int(current["channel_id"])
                if current["channel_id"] is not None
                else None
            )
            category_id = (
                int(current["category_id"])
                if current["category_id"] is not None
                else None
            )
            if channel_id is None and seed_channel_name:
                channel_id = _get_or_create_named_entity(
                    conn, "channels", library_id, seed_channel_name, now
                )
            if category_id is None and seed_category_name:
                category_id = _get_or_create_named_entity(
                    conn, "categories", library_id, seed_category_name, now
                )
            conn.execute(
                """
                UPDATE videos
                SET folder_id = ?,
                    file_path = ?,
                    filename = ?,
                    fingerprint = ?,
                    file_size = ?,
                    mtime = ?,
                    duration = ?,
                    width = ?,
                    height = ?,
                    video_codec = ?,
                    audio_codec = ?,
                    channel_id = ?,
                    category_id = ?,
                    is_missing = 0,
                    updated_at = ?
                WHERE library_id = ? AND id = ?
                """,
                (
                    folder_id,
                    file_path,
                    filename,
                    fingerprint,
                    file_size,
                    mtime,
                    duration,
                    width,
                    height,
                    video_codec,
                    audio_codec,
                    channel_id,
                    category_id,
                    now,
                    library_id,
                    video_id,
                ),
            )
            _sync_video_fts(conn, library_id, video_id)
    finally:
        conn.close()


def relink_video(
    db_path: Path,
    *,
    library_id: int,
    video_id: int,
    folder_id: int | None,
    file_path: str,
    filename: str,
    file_size: int,
    mtime: float,
    seed_channel_name: str | None = None,
    seed_category_name: str | None = None,
) -> None:
    now = _now_iso()
    conn = connect(db_path)
    try:
        with conn:
            current = conn.execute(
                """
                SELECT channel_id, category_id
                FROM videos
                WHERE library_id = ? AND id = ?
                """,
                (library_id, video_id),
            ).fetchone()
            if current is None:
                return
            channel_id = (
                int(current["channel_id"])
                if current["channel_id"] is not None
                else None
            )
            category_id = (
                int(current["category_id"])
                if current["category_id"] is not None
                else None
            )
            if channel_id is None and seed_channel_name:
                channel_id = _get_or_create_named_entity(
                    conn, "channels", library_id, seed_channel_name, now
                )
            if category_id is None and seed_category_name:
                category_id = _get_or_create_named_entity(
                    conn, "categories", library_id, seed_category_name, now
                )
            conn.execute(
                """
                UPDATE videos
                SET folder_id = ?,
                    file_path = ?,
                    filename = ?,
                    file_size = ?,
                    mtime = ?,
                    channel_id = ?,
                    category_id = ?,
                    is_missing = 0,
                    updated_at = ?
                WHERE library_id = ? AND id = ?
                """,
                (
                    folder_id,
                    file_path,
                    filename,
                    file_size,
                    mtime,
                    channel_id,
                    category_id,
                    now,
                    library_id,
                    video_id,
                ),
            )
            _sync_video_fts(conn, library_id, video_id)
    finally:
        conn.close()


def seed_video_taxonomy_if_empty(
    db_path: Path,
    *,
    library_id: int,
    video_id: int,
    seed_channel_name: str | None = None,
    seed_category_name: str | None = None,
) -> bool:
    if not seed_channel_name and not seed_category_name:
        return False
    now = _now_iso()
    conn = connect(db_path)
    try:
        with conn:
            current = conn.execute(
                """
                SELECT channel_id, category_id
                FROM videos
                WHERE library_id = ? AND id = ?
                """,
                (library_id, video_id),
            ).fetchone()
            if current is None:
                return False
            new_channel_id = (
                int(current["channel_id"])
                if current["channel_id"] is not None
                else None
            )
            new_category_id = (
                int(current["category_id"])
                if current["category_id"] is not None
                else None
            )
            changed = False
            if new_channel_id is None and seed_channel_name:
                new_channel_id = _get_or_create_named_entity(
                    conn, "channels", library_id, seed_channel_name, now
                )
                changed = True
            if new_category_id is None and seed_category_name:
                new_category_id = _get_or_create_named_entity(
                    conn, "categories", library_id, seed_category_name, now
                )
                changed = True
            if not changed:
                return False
            conn.execute(
                """
                UPDATE videos
                SET channel_id = ?, category_id = ?, updated_at = ?
                WHERE library_id = ? AND id = ?
                """,
                (new_channel_id, new_category_id, now, library_id, video_id),
            )
            _sync_video_fts(conn, library_id, video_id)
            return True
    finally:
        conn.close()


def set_video_thumb_path(
    db_path: Path,
    *,
    library_id: int,
    video_id: int,
    thumb_path: str,
) -> None:
    now = _now_iso()
    conn = connect(db_path)
    try:
        with conn:
            conn.execute(
                """
                UPDATE videos
                SET thumb_path = ?, updated_at = ?
                WHERE library_id = ? AND id = ?
                """,
                (thumb_path, now, library_id, video_id),
            )
    finally:
        conn.close()


def set_videos_missing_flag(
    db_path: Path,
    *,
    library_id: int,
    video_ids: list[int],
    is_missing: bool,
) -> int:
    if not video_ids:
        return 0
    now = _now_iso()
    placeholders = ",".join("?" for _ in video_ids)
    conn = connect(db_path)
    try:
        with conn:
            cursor = conn.execute(
                f"""
                UPDATE videos
                SET is_missing = ?, updated_at = ?
                WHERE library_id = ?
                  AND id IN ({placeholders})
                  AND is_missing != ?
                """,
                [int(is_missing), now, library_id, *video_ids, int(is_missing)],
            )
            return int(cursor.rowcount)
    finally:
        conn.close()


def list_videos(db_path: Path, library_id: int) -> list[VideoRecord]:
    conn = connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT
                v.id,
                v.library_id,
                v.folder_id,
                v.file_path,
                v.filename,
                v.title,
                v.fingerprint,
                v.file_size,
                v.mtime,
                v.duration,
                v.width,
                v.height,
                v.video_codec,
                v.audio_codec,
                v.channel_id,
                ch.name AS channel_name,
                v.category_id,
                cat.name AS category_name,
                v.thumb_path,
                v.preview_path,
                v.preview_status,
                v.resume_position,
                v.watch_count,
                v.watch_status,
                v.last_watched_at,
                v.is_missing,
                v.added_at,
                v.updated_at
            FROM videos v
            LEFT JOIN channels ch
                ON ch.id = v.channel_id AND ch.library_id = v.library_id
            LEFT JOIN categories cat
                ON cat.id = v.category_id AND cat.library_id = v.library_id
            WHERE v.library_id = ?
            ORDER BY v.is_missing ASC, v.added_at DESC, v.id DESC
            """,
            (library_id,),
        ).fetchall()
        return [
            VideoRecord(
                id=int(row["id"]),
                library_id=int(row["library_id"]),
                folder_id=int(row["folder_id"]) if row["folder_id"] is not None else None,
                file_path=str(row["file_path"]),
                filename=str(row["filename"]),
                title=str(row["title"]),
                fingerprint=str(row["fingerprint"]) if row["fingerprint"] is not None else None,
                file_size=int(row["file_size"]),
                mtime=float(row["mtime"]),
                duration=float(row["duration"]) if row["duration"] is not None else None,
                width=int(row["width"]) if row["width"] is not None else None,
                height=int(row["height"]) if row["height"] is not None else None,
                video_codec=str(row["video_codec"]) if row["video_codec"] is not None else None,
                audio_codec=str(row["audio_codec"]) if row["audio_codec"] is not None else None,
                channel_id=int(row["channel_id"]) if row["channel_id"] is not None else None,
                channel_name=str(row["channel_name"]) if row["channel_name"] is not None else None,
                category_id=int(row["category_id"]) if row["category_id"] is not None else None,
                category_name=str(row["category_name"]) if row["category_name"] is not None else None,
                thumb_path=str(row["thumb_path"]) if row["thumb_path"] is not None else None,
                preview_path=str(row["preview_path"]) if row["preview_path"] is not None else None,
                preview_status=str(row["preview_status"]),
                resume_position=float(row["resume_position"]),
                watch_count=int(row["watch_count"]),
                watch_status=str(row["watch_status"]),
                last_watched_at=str(row["last_watched_at"]) if row["last_watched_at"] is not None else None,
                is_missing=bool(row["is_missing"]),
                added_at=str(row["added_at"]),
                updated_at=str(row["updated_at"]),
            )
            for row in rows
        ]
    finally:
        conn.close()
