from __future__ import annotations

import os
import re
import sqlite3
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from backend.db.schema import connect

SortMode = Literal[
    "recently_added",
    "file_modified",
    "duration",
    "last_watched",
    "title",
    "random",
]
MatchMode = Literal["and", "or"]
WatchStatus = Literal["unwatched", "in_progress", "watched"]
WatchStatusFilter = Literal["all", "unwatched", "in_progress", "watched"]
BulkMode = Literal["add", "remove", "replace"]

VALID_WATCH_STATUSES: frozenset[str] = frozenset({"unwatched", "in_progress", "watched"})
VALID_PREVIEW_STATUSES: frozenset[str] = frozenset({"pending", "ready", "failed"})
VALID_BULK_MODES: frozenset[str] = frozenset({"add", "remove", "replace"})
_FTS_TOKEN_RE = re.compile(r"[0-9A-Za-z\u0080-\uffff]+")
_HYDRATE_CHUNK_SIZE = 500
UNSET: object = object()


@dataclass(frozen=True)
class BulkTaxonomyOp:
    mode: BulkMode = "add"
    ids: tuple[int, ...] = ()


class VideoNotFoundError(Exception):
    pass


class InvalidTaxonomyReferenceError(Exception):
    pass


@dataclass(frozen=True)
class TaxonomyRef:
    id: int
    name: str


@dataclass(frozen=True)
class VideoQuery:
    search: str | None = None
    tag_ids: tuple[int, ...] = ()
    person_ids: tuple[int, ...] = ()
    match_mode: MatchMode = "and"
    channel_id: int | None = None
    category_ids: tuple[int, ...] = ()
    watch_status: WatchStatusFilter = "all"
    sort: SortMode = "recently_added"
    random_seed: int | None = None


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
    thumb_path: str | None
    is_missing: bool


@dataclass(frozen=True)
class PreviewCandidate:
    id: int
    library_id: int
    file_path: str
    duration: float | None
    preview_path: str | None
    preview_status: str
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
    thumb_path: str | None
    thumb_version: int
    preview_path: str | None
    preview_version: int
    preview_status: str
    resume_position: float
    watch_count: int
    watch_status: str
    last_watched_at: str | None
    is_missing: bool
    added_at: str
    updated_at: str
    tags: tuple[TaxonomyRef, ...] = ()
    people: tuple[TaxonomyRef, ...] = ()
    categories: tuple[TaxonomyRef, ...] = ()
    sort_order: int | None = None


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


def sync_video_fts(conn: sqlite3.Connection, library_id: int, video_id: int) -> None:
    row = conn.execute(
        """
        SELECT
            v.title,
            v.filename,
            COALESCE(ch.name, '') AS channel_name
        FROM videos v
        LEFT JOIN channels ch
            ON ch.id = v.channel_id AND ch.library_id = v.library_id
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
    category_rows = conn.execute(
        """
        SELECT c.name
        FROM video_categories vc
        JOIN categories c ON c.id = vc.category_id AND c.library_id = vc.library_id
        WHERE vc.library_id = ? AND vc.video_id = ?
        ORDER BY c.name COLLATE NOCASE ASC
        """,
        (library_id, video_id),
    ).fetchall()

    tags_text = " ".join(str(r["name"]) for r in tag_rows)
    people_text = " ".join(str(r["name"]) for r in person_rows)
    categories_text = " ".join(str(r["name"]) for r in category_rows)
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
            categories_text,
        ),
    )


_sync_video_fts = sync_video_fts


def load_library_scan_states(db_path: Path, library_id: int) -> list[VideoScanState]:
    conn = connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT
                id, library_id, folder_id, file_path, filename, title,
                fingerprint, file_size, mtime, duration, channel_id,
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
                    video_codec, audio_codec, channel_id,
                    is_missing, added_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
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
                    now,
                    now,
                ),
            )
            video_id = int(cursor.lastrowid)
            if category_id is not None:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO video_categories (library_id, video_id, category_id)
                    VALUES (?, ?, ?)
                    """,
                    (library_id, video_id, category_id),
                )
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
                SELECT channel_id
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
            if channel_id is None and seed_channel_name:
                channel_id = _get_or_create_named_entity(
                    conn, "channels", library_id, seed_channel_name, now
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
                    now,
                    library_id,
                    video_id,
                ),
            )
            if seed_category_name:
                has_cat = conn.execute(
                    """
                    SELECT 1 FROM video_categories
                    WHERE library_id = ? AND video_id = ?
                    LIMIT 1
                    """,
                    (library_id, video_id),
                ).fetchone()
                if has_cat is None:
                    category_id = _get_or_create_named_entity(
                        conn, "categories", library_id, seed_category_name, now
                    )
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO video_categories (library_id, video_id, category_id)
                        VALUES (?, ?, ?)
                        """,
                        (library_id, video_id, category_id),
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
                SELECT channel_id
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
            if channel_id is None and seed_channel_name:
                channel_id = _get_or_create_named_entity(
                    conn, "channels", library_id, seed_channel_name, now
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
                    now,
                    library_id,
                    video_id,
                ),
            )
            if seed_category_name:
                has_cat = conn.execute(
                    """
                    SELECT 1 FROM video_categories
                    WHERE library_id = ? AND video_id = ?
                    LIMIT 1
                    """,
                    (library_id, video_id),
                ).fetchone()
                if has_cat is None:
                    category_id = _get_or_create_named_entity(
                        conn, "categories", library_id, seed_category_name, now
                    )
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO video_categories (library_id, video_id, category_id)
                        VALUES (?, ?, ?)
                        """,
                        (library_id, video_id, category_id),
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
                SELECT channel_id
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
            changed = False
            if new_channel_id is None and seed_channel_name:
                new_channel_id = _get_or_create_named_entity(
                    conn, "channels", library_id, seed_channel_name, now
                )
                conn.execute(
                    """
                    UPDATE videos
                    SET channel_id = ?, updated_at = ?
                    WHERE library_id = ? AND id = ?
                    """,
                    (new_channel_id, now, library_id, video_id),
                )
                changed = True
            if seed_category_name:
                has_cat = conn.execute(
                    """
                    SELECT 1 FROM video_categories
                    WHERE library_id = ? AND video_id = ?
                    LIMIT 1
                    """,
                    (library_id, video_id),
                ).fetchone()
                if has_cat is None:
                    new_category_id = _get_or_create_named_entity(
                        conn, "categories", library_id, seed_category_name, now
                    )
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO video_categories (library_id, video_id, category_id)
                        VALUES (?, ?, ?)
                        """,
                        (library_id, video_id, new_category_id),
                    )
                    conn.execute(
                        """
                        UPDATE videos
                        SET updated_at = ?
                        WHERE library_id = ? AND id = ?
                        """,
                        (now, library_id, video_id),
                    )
                    changed = True
            if not changed:
                return False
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
) -> int:
    now = _now_iso()
    version_floor = int(time.time() * 1000)
    conn = connect(db_path)
    try:
        with conn:
            cursor = conn.execute(
                """
                UPDATE videos
                SET thumb_path = ?,
                    thumb_version = MAX(thumb_version + 1, ?),
                    updated_at = ?
                WHERE library_id = ? AND id = ?
                """,
                (thumb_path, version_floor, now, library_id, video_id),
            )
            if cursor.rowcount == 0:
                raise VideoNotFoundError(
                    f"Video {video_id} not found in library {library_id}"
                )
            row = conn.execute(
                "SELECT thumb_version FROM videos WHERE library_id = ? AND id = ?",
                (library_id, video_id),
            ).fetchone()
            assert row is not None
            return int(row["thumb_version"])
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


def _dedupe_ids(raw_ids: tuple[int, ...] | list[int]) -> list[int]:
    seen: set[int] = set()
    result: list[int] = []
    for item in raw_ids:
        val = int(item)
        if val not in seen:
            seen.add(val)
            result.append(val)
    return result


def _build_fts_query(raw: str) -> str | None:
    tokens = _FTS_TOKEN_RE.findall(raw)
    if not tokens:
        return None
    return " ".join(f'"{token}"*' for token in tokens)


def _row_to_video_record(
    row: sqlite3.Row,
    tags: tuple[TaxonomyRef, ...] = (),
    people: tuple[TaxonomyRef, ...] = (),
    categories: tuple[TaxonomyRef, ...] = (),
) -> VideoRecord:
    return VideoRecord(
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
        thumb_path=str(row["thumb_path"]) if row["thumb_path"] is not None else None,
        thumb_version=int(row["thumb_version"]),
        preview_path=str(row["preview_path"]) if row["preview_path"] is not None else None,
        preview_version=int(row["preview_version"]),
        preview_status=str(row["preview_status"]),
        sort_order=int(row["sort_order"]) if row["sort_order"] is not None else None,
        resume_position=float(row["resume_position"]),
        watch_count=int(row["watch_count"]),
        watch_status=str(row["watch_status"]),
        last_watched_at=str(row["last_watched_at"]) if row["last_watched_at"] is not None else None,
        is_missing=bool(row["is_missing"]),
        added_at=str(row["added_at"]),
        updated_at=str(row["updated_at"]),
        tags=tags,
        people=people,
        categories=categories,
    )


def _hydrate_video_taxonomy(
    conn: sqlite3.Connection,
    library_id: int,
    video_ids: list[int],
) -> tuple[
    dict[int, tuple[TaxonomyRef, ...]],
    dict[int, tuple[TaxonomyRef, ...]],
    dict[int, tuple[TaxonomyRef, ...]],
]:
    tags_map: dict[int, list[TaxonomyRef]] = defaultdict(list)
    people_map: dict[int, list[TaxonomyRef]] = defaultdict(list)
    categories_map: dict[int, list[TaxonomyRef]] = defaultdict(list)

    for start in range(0, len(video_ids), _HYDRATE_CHUNK_SIZE):
        chunk = video_ids[start : start + _HYDRATE_CHUNK_SIZE]
        placeholders = ",".join("?" for _ in chunk)

        tag_rows = conn.execute(
            f"""
            SELECT vt.video_id, t.id, t.name
            FROM video_tags vt
            JOIN tags t ON t.id = vt.tag_id AND t.library_id = vt.library_id
            WHERE vt.library_id = ? AND vt.video_id IN ({placeholders})
            ORDER BY t.name COLLATE NOCASE ASC, t.id ASC
            """,
            [library_id, *chunk],
        ).fetchall()
        for row in tag_rows:
            tags_map[int(row["video_id"])].append(
                TaxonomyRef(id=int(row["id"]), name=str(row["name"]))
            )

        person_rows = conn.execute(
            f"""
            SELECT vp.video_id, p.id, p.name
            FROM video_people vp
            JOIN people p ON p.id = vp.person_id AND p.library_id = vp.library_id
            WHERE vp.library_id = ? AND vp.video_id IN ({placeholders})
            ORDER BY p.name COLLATE NOCASE ASC, p.id ASC
            """,
            [library_id, *chunk],
        ).fetchall()
        for row in person_rows:
            people_map[int(row["video_id"])].append(
                TaxonomyRef(id=int(row["id"]), name=str(row["name"]))
            )

        category_rows = conn.execute(
            f"""
            SELECT vc.video_id, c.id, c.name
            FROM video_categories vc
            JOIN categories c ON c.id = vc.category_id AND c.library_id = vc.library_id
            WHERE vc.library_id = ? AND vc.video_id IN ({placeholders})
            ORDER BY c.name COLLATE NOCASE ASC, c.id ASC
            """,
            [library_id, *chunk],
        ).fetchall()
        for row in category_rows:
            categories_map[int(row["video_id"])].append(
                TaxonomyRef(id=int(row["id"]), name=str(row["name"]))
            )

    return (
        {vid: tuple(items) for vid, items in tags_map.items()},
        {vid: tuple(items) for vid, items in people_map.items()},
        {vid: tuple(items) for vid, items in categories_map.items()},
    )


_VIDEO_SELECT_FROM = """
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
        v.thumb_path,
        v.thumb_version,
        v.preview_path,
        v.preview_version,
        v.preview_status,
        v.sort_order,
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
"""


def list_videos(
    db_path: Path,
    library_id: int,
    query: VideoQuery | None = None,
) -> list[VideoRecord]:
    q = query if query is not None else VideoQuery()
    conditions: list[str] = ["v.library_id = ?"]
    params: list[object] = [library_id]

    if q.search is not None:
        cleaned_search = q.search.strip()
        if cleaned_search:
            fts_query = _build_fts_query(cleaned_search)
            if fts_query is not None:
                conditions.append(
                    """
                    v.id IN (
                        SELECT video_id
                        FROM videos_fts
                        WHERE library_id = ? AND videos_fts MATCH ?
                    )
                    """
                )
                params.extend([library_id, fts_query])
            else:
                like_term = f"%{cleaned_search.lower()}%"
                conditions.append(
                    "(LOWER(v.title) LIKE ? OR LOWER(v.filename) LIKE ?)"
                )
                params.extend([like_term, like_term])

    if q.channel_id is not None:
        conditions.append("v.channel_id = ?")
        params.append(q.channel_id)

    if q.watch_status != "all":
        if q.watch_status not in VALID_WATCH_STATUSES:
            raise ValueError(f"Invalid watch status filter: {q.watch_status}")
        conditions.append("v.watch_status = ?")
        params.append(q.watch_status)

    tag_ids = _dedupe_ids(q.tag_ids)
    person_ids = _dedupe_ids(q.person_ids)
    category_ids = _dedupe_ids(q.category_ids)
    if tag_ids or person_ids or category_ids:
        if q.match_mode == "and":
            if tag_ids:
                placeholders = ",".join("?" for _ in tag_ids)
                conditions.append(
                    f"""
                    (
                        SELECT COUNT(DISTINCT vt.tag_id)
                        FROM video_tags vt
                        WHERE vt.library_id = ?
                          AND vt.video_id = v.id
                          AND vt.tag_id IN ({placeholders})
                    ) = ?
                    """
                )
                params.extend([library_id, *tag_ids, len(tag_ids)])
            if person_ids:
                placeholders = ",".join("?" for _ in person_ids)
                conditions.append(
                    f"""
                    (
                        SELECT COUNT(DISTINCT vp.person_id)
                        FROM video_people vp
                        WHERE vp.library_id = ?
                          AND vp.video_id = v.id
                          AND vp.person_id IN ({placeholders})
                    ) = ?
                    """
                )
                params.extend([library_id, *person_ids, len(person_ids)])
            if category_ids:
                placeholders = ",".join("?" for _ in category_ids)
                conditions.append(
                    f"""
                    (
                        SELECT COUNT(DISTINCT vc.category_id)
                        FROM video_categories vc
                        WHERE vc.library_id = ?
                          AND vc.video_id = v.id
                          AND vc.category_id IN ({placeholders})
                    ) = ?
                    """
                )
                params.extend([library_id, *category_ids, len(category_ids)])
        elif q.match_mode == "or":
            or_clauses: list[str] = []
            if tag_ids:
                placeholders = ",".join("?" for _ in tag_ids)
                or_clauses.append(
                    f"""
                    EXISTS (
                        SELECT 1
                        FROM video_tags vt
                        WHERE vt.library_id = ?
                          AND vt.video_id = v.id
                          AND vt.tag_id IN ({placeholders})
                    )
                    """
                )
                params.extend([library_id, *tag_ids])
            if person_ids:
                placeholders = ",".join("?" for _ in person_ids)
                or_clauses.append(
                    f"""
                    EXISTS (
                        SELECT 1
                        FROM video_people vp
                        WHERE vp.library_id = ?
                          AND vp.video_id = v.id
                          AND vp.person_id IN ({placeholders})
                    )
                    """
                )
                params.extend([library_id, *person_ids])
            if category_ids:
                placeholders = ",".join("?" for _ in category_ids)
                or_clauses.append(
                    f"""
                    EXISTS (
                        SELECT 1
                        FROM video_categories vc
                        WHERE vc.library_id = ?
                          AND vc.video_id = v.id
                          AND vc.category_id IN ({placeholders})
                    )
                    """
                )
                params.extend([library_id, *category_ids])
            conditions.append("(" + " OR ".join(or_clauses) + ")")
        else:
            raise ValueError(f"Invalid match mode: {q.match_mode}")

    order_params: list[object] = []
    if q.sort == "recently_added":
        order_sql = "ORDER BY v.is_missing ASC, v.added_at DESC, v.id DESC"
    elif q.sort == "file_modified":
        order_sql = "ORDER BY v.is_missing ASC, v.mtime DESC, v.id DESC"
    elif q.sort == "duration":
        order_sql = (
            "ORDER BY v.is_missing ASC, (v.duration IS NULL) ASC, "
            "v.duration DESC, v.id DESC"
        )
    elif q.sort == "last_watched":
        order_sql = (
            "ORDER BY v.is_missing ASC, (v.last_watched_at IS NULL) ASC, "
            "v.last_watched_at DESC, v.added_at DESC, v.id DESC"
        )
    elif q.sort == "title":
        order_sql = "ORDER BY v.is_missing ASC, v.title COLLATE NOCASE ASC, v.id ASC"
    elif q.sort == "random":
        if q.random_seed is not None:
            order_sql = (
                "ORDER BY v.is_missing ASC, "
                "((v.id * 1103515245 + ?) & 2147483647) ASC, v.id ASC"
            )
            order_params.append(int(q.random_seed))
        else:
            order_sql = "ORDER BY v.is_missing ASC, RANDOM()"
    else:
        raise ValueError(f"Invalid sort mode: {q.sort}")

    where_sql = " AND ".join(conditions)
    sql = f"{_VIDEO_SELECT_FROM} WHERE {where_sql} {order_sql}"

    conn = connect(db_path)
    try:
        rows = conn.execute(sql, [*params, *order_params]).fetchall()
        video_ids = [int(row["id"]) for row in rows]
        tags_map, people_map, categories_map = _hydrate_video_taxonomy(
            conn, library_id, video_ids
        )
        return [
            _row_to_video_record(
                row,
                tags=tags_map.get(int(row["id"]), ()),
                people=people_map.get(int(row["id"]), ()),
                categories=categories_map.get(int(row["id"]), ()),
            )
            for row in rows
        ]
    finally:
        conn.close()


def _get_video_on_conn(
    conn: sqlite3.Connection,
    library_id: int,
    video_id: int,
) -> VideoRecord | None:
    row = conn.execute(
        f"{_VIDEO_SELECT_FROM} WHERE v.library_id = ? AND v.id = ?",
        (library_id, video_id),
    ).fetchone()
    if row is None:
        return None
    tags_map, people_map, categories_map = _hydrate_video_taxonomy(
        conn, library_id, [video_id]
    )
    return _row_to_video_record(
        row,
        tags=tags_map.get(video_id, ()),
        people=people_map.get(video_id, ()),
        categories=categories_map.get(video_id, ()),
    )


def get_video(
    db_path: Path,
    library_id: int,
    video_id: int,
) -> VideoRecord | None:
    conn = connect(db_path)
    try:
        return _get_video_on_conn(conn, library_id, video_id)
    finally:
        conn.close()


def _verify_single_ref(
    conn: sqlite3.Connection,
    table: str,
    library_id: int,
    item_id: int,
) -> None:
    if table not in {"channels"}:
        raise ValueError(f"Unsupported entity table: {table}")
    row = conn.execute(
        f"SELECT 1 FROM {table} WHERE library_id = ? AND id = ?",
        (library_id, item_id),
    ).fetchone()
    if row is None:
        raise InvalidTaxonomyReferenceError(
            f"{table[:-1].capitalize()} {item_id} does not exist in library {library_id}"
        )


def _verify_videos_in_library(
    conn: sqlite3.Connection,
    library_id: int,
    video_ids: list[int],
) -> None:
    if not video_ids:
        raise ValueError("video_ids cannot be empty")
    found: set[int] = set()
    for start in range(0, len(video_ids), _HYDRATE_CHUNK_SIZE):
        chunk = video_ids[start : start + _HYDRATE_CHUNK_SIZE]
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT id
            FROM videos
            WHERE library_id = ? AND id IN ({placeholders})
            """,
            [library_id, *chunk],
        ).fetchall()
        found.update(int(r["id"]) for r in rows)
    missing = [vid for vid in video_ids if vid not in found]
    if missing:
        raise VideoNotFoundError(
            f"Video IDs {missing} not found in library {library_id}"
        )


def _verify_multi_refs(
    conn: sqlite3.Connection,
    table: str,
    library_id: int,
    item_ids: list[int],
) -> None:
    if table not in {"tags", "people", "categories"}:
        raise ValueError(f"Unsupported entity table: {table}")
    if not item_ids:
        return
    found: set[int] = set()
    for start in range(0, len(item_ids), _HYDRATE_CHUNK_SIZE):
        chunk = item_ids[start : start + _HYDRATE_CHUNK_SIZE]
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT id
            FROM {table}
            WHERE library_id = ? AND id IN ({placeholders})
            """,
            [library_id, *chunk],
        ).fetchall()
        found.update(int(r["id"]) for r in rows)
    missing = [iid for iid in item_ids if iid not in found]
    if missing:
        raise InvalidTaxonomyReferenceError(
            f"Invalid {table} IDs {missing} for library {library_id}"
        )


def _apply_bulk_multi_op(
    conn: sqlite3.Connection,
    *,
    join_table: str,
    fk_col: str,
    library_id: int,
    video_ids: list[int],
    mode: BulkMode,
    item_ids: list[int],
) -> None:
    if mode == "add":
        if not item_ids:
            return
        conn.executemany(
            f"""
            INSERT OR IGNORE INTO {join_table} (library_id, video_id, {fk_col})
            VALUES (?, ?, ?)
            """,
            [(library_id, vid, iid) for vid in video_ids for iid in item_ids],
        )
    elif mode == "remove":
        if not item_ids:
            return
        item_placeholders = ",".join("?" for _ in item_ids)
        for start in range(0, len(video_ids), _HYDRATE_CHUNK_SIZE):
            chunk = video_ids[start : start + _HYDRATE_CHUNK_SIZE]
            vid_placeholders = ",".join("?" for _ in chunk)
            conn.execute(
                f"""
                DELETE FROM {join_table}
                WHERE library_id = ?
                  AND video_id IN ({vid_placeholders})
                  AND {fk_col} IN ({item_placeholders})
                """,
                [library_id, *chunk, *item_ids],
            )
    elif mode == "replace":
        for start in range(0, len(video_ids), _HYDRATE_CHUNK_SIZE):
            chunk = video_ids[start : start + _HYDRATE_CHUNK_SIZE]
            vid_placeholders = ",".join("?" for _ in chunk)
            conn.execute(
                f"""
                DELETE FROM {join_table}
                WHERE library_id = ? AND video_id IN ({vid_placeholders})
                """,
                [library_id, *chunk],
            )
        if item_ids:
            conn.executemany(
                f"""
                INSERT OR IGNORE INTO {join_table} (library_id, video_id, {fk_col})
                VALUES (?, ?, ?)
                """,
                [(library_id, vid, iid) for vid in video_ids for iid in item_ids],
            )
    else:
        raise ValueError(f"Invalid bulk mode: {mode!r}")


def _get_videos_by_ids_on_conn(
    conn: sqlite3.Connection,
    library_id: int,
    video_ids: list[int],
) -> list[VideoRecord]:
    if not video_ids:
        return []
    rows_by_id: dict[int, sqlite3.Row] = {}
    for start in range(0, len(video_ids), _HYDRATE_CHUNK_SIZE):
        chunk = video_ids[start : start + _HYDRATE_CHUNK_SIZE]
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            {_VIDEO_SELECT_FROM}
            WHERE v.library_id = ? AND v.id IN ({placeholders})
            """,
            [library_id, *chunk],
        ).fetchall()
        for row in rows:
            rows_by_id[int(row["id"])] = row
    tags_map, people_map, categories_map = _hydrate_video_taxonomy(
        conn, library_id, video_ids
    )
    return [
        _row_to_video_record(
            rows_by_id[vid],
            tags=tags_map.get(vid, ()),
            people=people_map.get(vid, ()),
            categories=categories_map.get(vid, ()),
        )
        for vid in video_ids
        if vid in rows_by_id
    ]


def update_video_metadata(
    db_path: Path,
    library_id: int,
    video_id: int,
    *,
    title: object = UNSET,
    channel_id: object = UNSET,
    category_ids: object = UNSET,
    tag_ids: object = UNSET,
    person_ids: object = UNSET,
    watch_status: object = UNSET,
    sort_order: object = UNSET,
) -> VideoRecord:
    now = _now_iso()
    conn = connect(db_path)
    try:
        with conn:
            current = conn.execute(
                """
                SELECT title, channel_id, watch_status, sort_order
                FROM videos
                WHERE library_id = ? AND id = ?
                """,
                (library_id, video_id),
            ).fetchone()
            if current is None:
                raise VideoNotFoundError(
                    f"Video {video_id} not found in library {library_id}"
                )

            new_title = str(current["title"])
            if title is not UNSET:
                if not isinstance(title, str) or not title.strip():
                    raise ValueError("Video title cannot be blank")
                new_title = title.strip()

            new_channel_id: int | None = (
                int(current["channel_id"])
                if current["channel_id"] is not None
                else None
            )
            if channel_id is not UNSET:
                if channel_id is None:
                    new_channel_id = None
                else:
                    cid = int(channel_id)  # type: ignore[arg-type]
                    _verify_single_ref(conn, "channels", library_id, cid)
                    new_channel_id = cid

            new_watch_status = str(current["watch_status"])
            if watch_status is not UNSET:
                if (
                    not isinstance(watch_status, str)
                    or watch_status not in VALID_WATCH_STATUSES
                ):
                    raise ValueError(f"Invalid watch status: {watch_status!r}")
                new_watch_status = watch_status

            new_sort_order: int | None = (
                int(current["sort_order"])
                if current["sort_order"] is not None
                else None
            )
            if sort_order is not UNSET:
                if sort_order is None:
                    new_sort_order = None
                elif isinstance(sort_order, bool) or not isinstance(sort_order, int):
                    raise ValueError(f"Invalid sort_order: {sort_order!r}")
                else:
                    new_sort_order = sort_order

            if tag_ids is not UNSET:
                deduped_tags = _dedupe_ids(tag_ids)  # type: ignore[arg-type]
                _verify_multi_refs(conn, "tags", library_id, deduped_tags)
                conn.execute(
                    "DELETE FROM video_tags WHERE library_id = ? AND video_id = ?",
                    (library_id, video_id),
                )
                for tid in deduped_tags:
                    conn.execute(
                        """
                        INSERT INTO video_tags (library_id, video_id, tag_id)
                        VALUES (?, ?, ?)
                        """,
                        (library_id, video_id, tid),
                    )

            if person_ids is not UNSET:
                deduped_people = _dedupe_ids(person_ids)  # type: ignore[arg-type]
                _verify_multi_refs(conn, "people", library_id, deduped_people)
                conn.execute(
                    "DELETE FROM video_people WHERE library_id = ? AND video_id = ?",
                    (library_id, video_id),
                )
                for pid in deduped_people:
                    conn.execute(
                        """
                        INSERT INTO video_people (library_id, video_id, person_id)
                        VALUES (?, ?, ?)
                        """,
                        (library_id, video_id, pid),
                    )

            if category_ids is not UNSET:
                deduped_categories = _dedupe_ids(category_ids)  # type: ignore[arg-type]
                _verify_multi_refs(conn, "categories", library_id, deduped_categories)
                conn.execute(
                    "DELETE FROM video_categories WHERE library_id = ? AND video_id = ?",
                    (library_id, video_id),
                )
                for cat_id in deduped_categories:
                    conn.execute(
                        """
                        INSERT INTO video_categories (library_id, video_id, category_id)
                        VALUES (?, ?, ?)
                        """,
                        (library_id, video_id, cat_id),
                    )

            conn.execute(
                """
                UPDATE videos
                SET title = ?,
                    channel_id = ?,
                    watch_status = ?,
                    sort_order = ?,
                    updated_at = ?
                WHERE library_id = ? AND id = ?
                """,
                (
                    new_title,
                    new_channel_id,
                    new_watch_status,
                    new_sort_order,
                    now,
                    library_id,
                    video_id,
                ),
            )
            sync_video_fts(conn, library_id, video_id)

        updated = _get_video_on_conn(conn, library_id, video_id)
        assert updated is not None
        return updated
    finally:
        conn.close()


def reorder_videos(
    db_path: Path,
    library_id: int,
    *,
    ordered_video_ids: list[int] | tuple[int, ...] | None = None,
    items: list[tuple[int, int | None]] | None = None,
    reset_video_ids: list[int] | tuple[int, ...] | None = None,
) -> list[VideoRecord]:
    """Bulk-set or reset videos.sort_order inside a single SQLite transaction."""
    modes = sum(
        1
        for val in (ordered_video_ids, items, reset_video_ids)
        if val is not None
    )
    if modes != 1:
        raise ValueError(
            "Provide exactly one of ordered_video_ids, items, or reset_video_ids"
        )

    assignments: list[tuple[int, int | None]] = []
    if ordered_video_ids is not None:
        deduped = _dedupe_ids(ordered_video_ids)
        if not deduped:
            raise ValueError("ordered_video_ids cannot be empty")
        assignments = [(vid, idx) for idx, vid in enumerate(deduped)]
    elif items is not None:
        if not items:
            raise ValueError("items cannot be empty")
        seen: set[int] = set()
        for vid, order in items:
            int_vid = int(vid)
            if int_vid in seen:
                continue
            if order is not None and (isinstance(order, bool) or not isinstance(order, int)):
                raise ValueError(f"Invalid sort_order: {order!r}")
            seen.add(int_vid)
            assignments.append((int_vid, order))
    else:
        assert reset_video_ids is not None
        deduped = _dedupe_ids(reset_video_ids)
        if not deduped:
            raise ValueError("reset_video_ids cannot be empty")
        assignments = [(vid, None) for vid in deduped]

    target_ids = [vid for vid, _ in assignments]
    now = _now_iso()
    conn = connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            _verify_videos_in_library(conn, library_id, target_ids)
            conn.executemany(
                """
                UPDATE videos
                SET sort_order = ?, updated_at = ?
                WHERE library_id = ? AND id = ?
                """,
                [(order, now, library_id, vid) for vid, order in assignments],
            )
            updated = _get_videos_by_ids_on_conn(conn, library_id, target_ids)
            conn.commit()
            return updated
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise
    finally:
        conn.close()


def bulk_update_videos(
    db_path: Path,
    library_id: int,
    video_ids: list[int] | tuple[int, ...],
    *,
    tags: BulkTaxonomyOp | None = None,
    people: BulkTaxonomyOp | None = None,
    categories: BulkTaxonomyOp | None = None,
    channel_id: object = UNSET,
    watch_status: object = UNSET,
) -> list[VideoRecord]:
    deduped_video_ids = _dedupe_ids(video_ids)
    if not deduped_video_ids:
        raise ValueError("video_ids must not be empty")

    if (
        tags is None
        and people is None
        and categories is None
        and channel_id is UNSET
        and watch_status is UNSET
    ):
        raise ValueError("At least one bulk edit field must be provided")

    deduped_tag_ids: list[int] = []
    if tags is not None:
        if tags.mode not in VALID_BULK_MODES:
            raise ValueError(f"Invalid tags bulk mode: {tags.mode!r}")
        deduped_tag_ids = _dedupe_ids(tags.ids)

    deduped_person_ids: list[int] = []
    if people is not None:
        if people.mode not in VALID_BULK_MODES:
            raise ValueError(f"Invalid people bulk mode: {people.mode!r}")
        deduped_person_ids = _dedupe_ids(people.ids)

    deduped_category_ids: list[int] = []
    if categories is not None:
        if categories.mode not in VALID_BULK_MODES:
            raise ValueError(f"Invalid categories bulk mode: {categories.mode!r}")
        deduped_category_ids = _dedupe_ids(categories.ids)

    if watch_status is not UNSET:
        if (
            not isinstance(watch_status, str)
            or watch_status not in VALID_WATCH_STATUSES
        ):
            raise ValueError(f"Invalid watch status: {watch_status!r}")

    now = _now_iso()
    conn = connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            _verify_videos_in_library(conn, library_id, deduped_video_ids)

            if channel_id is not UNSET and channel_id is not None:
                _verify_single_ref(conn, "channels", library_id, int(channel_id))  # type: ignore[arg-type]

            if tags is not None:
                _verify_multi_refs(conn, "tags", library_id, deduped_tag_ids)

            if people is not None:
                _verify_multi_refs(conn, "people", library_id, deduped_person_ids)

            if categories is not None:
                _verify_multi_refs(conn, "categories", library_id, deduped_category_ids)

            set_clauses: list[str] = ["updated_at = ?"]
            set_params: list[object] = [now]
            if channel_id is not UNSET:
                set_clauses.append("channel_id = ?")
                set_params.append(None if channel_id is None else int(channel_id))  # type: ignore[arg-type]
            if watch_status is not UNSET:
                set_clauses.append("watch_status = ?")
                set_params.append(str(watch_status))

            set_sql = ", ".join(set_clauses)
            for start in range(0, len(deduped_video_ids), _HYDRATE_CHUNK_SIZE):
                chunk = deduped_video_ids[start : start + _HYDRATE_CHUNK_SIZE]
                placeholders = ",".join("?" for _ in chunk)
                conn.execute(
                    f"""
                    UPDATE videos
                    SET {set_sql}
                    WHERE library_id = ? AND id IN ({placeholders})
                    """,
                    [*set_params, library_id, *chunk],
                )

            if tags is not None:
                _apply_bulk_multi_op(
                    conn,
                    join_table="video_tags",
                    fk_col="tag_id",
                    library_id=library_id,
                    video_ids=deduped_video_ids,
                    mode=tags.mode,
                    item_ids=deduped_tag_ids,
                )

            if people is not None:
                _apply_bulk_multi_op(
                    conn,
                    join_table="video_people",
                    fk_col="person_id",
                    library_id=library_id,
                    video_ids=deduped_video_ids,
                    mode=people.mode,
                    item_ids=deduped_person_ids,
                )

            if categories is not None:
                _apply_bulk_multi_op(
                    conn,
                    join_table="video_categories",
                    fk_col="category_id",
                    library_id=library_id,
                    video_ids=deduped_video_ids,
                    mode=categories.mode,
                    item_ids=deduped_category_ids,
                )

            for vid in deduped_video_ids:
                sync_video_fts(conn, library_id, vid)

            updated = _get_videos_by_ids_on_conn(conn, library_id, deduped_video_ids)
            conn.commit()
            return updated
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise
    finally:
        conn.close()


def list_videos_for_preview(
    db_path: Path,
    library_id: int,
    *,
    video_ids: list[int] | tuple[int, ...] | None = None,
) -> list[PreviewCandidate]:
    conditions: list[str] = ["library_id = ?", "is_missing = 0"]
    params: list[object] = [library_id]
    if video_ids is not None:
        deduped = _dedupe_ids(video_ids)
        if not deduped:
            return []
        placeholders = ",".join("?" for _ in deduped)
        conditions.append(f"id IN ({placeholders})")
        params.extend(deduped)

    where_sql = " AND ".join(conditions)
    conn = connect(db_path)
    try:
        rows = conn.execute(
            f"""
            SELECT id, library_id, file_path, duration, preview_path, preview_status, is_missing
            FROM videos
            WHERE {where_sql}
            ORDER BY added_at DESC, id DESC
            """,
            params,
        ).fetchall()
        return [
            PreviewCandidate(
                id=int(row["id"]),
                library_id=int(row["library_id"]),
                file_path=str(row["file_path"]),
                duration=float(row["duration"]) if row["duration"] is not None else None,
                preview_path=str(row["preview_path"]) if row["preview_path"] is not None else None,
                preview_status=str(row["preview_status"]),
                is_missing=bool(row["is_missing"]),
            )
            for row in rows
        ]
    finally:
        conn.close()


def set_video_preview_ready(
    db_path: Path,
    *,
    library_id: int,
    video_id: int,
    preview_path: str,
) -> int:
    now = _now_iso()
    version_floor = int(time.time() * 1000)
    conn = connect(db_path)
    try:
        with conn:
            cursor = conn.execute(
                """
                UPDATE videos
                SET preview_path = ?,
                    preview_status = 'ready',
                    preview_version = MAX(preview_version + 1, ?),
                    updated_at = ?
                WHERE library_id = ? AND id = ?
                """,
                (preview_path, version_floor, now, library_id, video_id),
            )
            if cursor.rowcount == 0:
                raise VideoNotFoundError(
                    f"Video {video_id} not found in library {library_id}"
                )
            row = conn.execute(
                "SELECT preview_version FROM videos WHERE library_id = ? AND id = ?",
                (library_id, video_id),
            ).fetchone()
            assert row is not None
            return int(row["preview_version"])
    finally:
        conn.close()


def set_video_preview_status(
    db_path: Path,
    *,
    library_id: int,
    video_id: int,
    preview_status: str,
    preview_path: object = UNSET,
) -> None:
    if preview_status not in VALID_PREVIEW_STATUSES:
        raise ValueError(f"Invalid preview status: {preview_status!r}")
    now = _now_iso()
    conn = connect(db_path)
    try:
        with conn:
            if preview_path is UNSET:
                conn.execute(
                    """
                    UPDATE videos
                    SET preview_status = ?, updated_at = ?
                    WHERE library_id = ? AND id = ?
                    """,
                    (preview_status, now, library_id, video_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE videos
                    SET preview_status = ?, preview_path = ?, updated_at = ?
                    WHERE library_id = ? AND id = ?
                    """,
                    (preview_status, preview_path, now, library_id, video_id),
                )
    finally:
        conn.close()


def count_library_preview_stats(
    db_path: Path,
    library_id: int,
) -> dict[str, int]:
    conn = connect(db_path)
    try:
        row = conn.execute(
            """
            SELECT
                COUNT(CASE WHEN is_missing = 0 THEN 1 END) AS total,
                COUNT(CASE WHEN is_missing = 0 AND preview_status = 'ready' AND preview_path IS NOT NULL THEN 1 END) AS ready,
                COUNT(CASE WHEN is_missing = 0 AND preview_status = 'failed' THEN 1 END) AS failed,
                COUNT(CASE WHEN is_missing = 0 AND preview_status = 'pending' THEN 1 END) AS pending,
                COUNT(CASE WHEN is_missing = 1 THEN 1 END) AS missing
            FROM videos
            WHERE library_id = ?
            """,
            (library_id,),
        ).fetchone()
        if row is None:
            return {"total": 0, "ready": 0, "failed": 0, "pending": 0, "missing": 0}
        return {
            "total": int(row["total"] or 0),
            "ready": int(row["ready"] or 0),
            "failed": int(row["failed"] or 0),
            "pending": int(row["pending"] or 0),
            "missing": int(row["missing"] or 0),
        }
    finally:
        conn.close()


@dataclass(frozen=True)
class DeletedVideoCacheRef:
    video_id: int
    thumb_path: str | None
    preview_path: str | None


@dataclass(frozen=True)
class CacheReferenceSnapshot:
    library_ids: frozenset[int]
    refs_by_library: dict[int, frozenset[str]]


def get_cache_reference_snapshot(db_path: Path) -> CacheReferenceSnapshot:
    """Return active library IDs and normalized cache-relative paths referenced by videos."""
    conn = connect(db_path)
    try:
        lib_rows = conn.execute("SELECT id FROM libraries").fetchall()
        library_ids = frozenset(int(row["id"]) for row in lib_rows)

        video_rows = conn.execute(
            """
            SELECT library_id, thumb_path, preview_path
            FROM videos
            WHERE thumb_path IS NOT NULL OR preview_path IS NOT NULL
            """
        ).fetchall()
        refs: dict[int, set[str]] = {lid: set() for lid in library_ids}
        for row in video_rows:
            lid = int(row["library_id"])
            bucket = refs.setdefault(lid, set())
            for col in ("thumb_path", "preview_path"):
                raw = row[col]
                if raw:
                    norm = str(raw).replace("\\", "/").lstrip("/")
                    bucket.add(norm.lower() if os.name == "nt" else norm)
        return CacheReferenceSnapshot(
            library_ids=library_ids,
            refs_by_library={lid: frozenset(paths) for lid, paths in refs.items()},
        )
    finally:
        conn.close()


def delete_video(
    db_path: Path,
    library_id: int,
    video_id: int,
) -> DeletedVideoCacheRef:
    """Delete a single video row (and cascaded metadata/FTS) from a library."""
    conn = connect(db_path)
    try:
        with conn:
            row = conn.execute(
                """
                SELECT id, thumb_path, preview_path
                FROM videos
                WHERE library_id = ? AND id = ?
                """,
                (library_id, video_id),
            ).fetchone()
            if row is None:
                raise VideoNotFoundError(
                    f"Video {video_id} not found in library {library_id}"
                )
            conn.execute(
                "DELETE FROM videos WHERE library_id = ? AND id = ?",
                (library_id, video_id),
            )
            return DeletedVideoCacheRef(
                video_id=int(row["id"]),
                thumb_path=row["thumb_path"],
                preview_path=row["preview_path"],
            )
    finally:
        conn.close()


def delete_missing_videos(
    db_path: Path,
    library_id: int,
) -> list[DeletedVideoCacheRef]:
    """Delete all is_missing=1 video rows (and cascaded metadata/FTS) in a library."""
    conn = connect(db_path)
    try:
        with conn:
            rows = conn.execute(
                """
                SELECT id, thumb_path, preview_path
                FROM videos
                WHERE library_id = ? AND is_missing = 1
                """,
                (library_id,),
            ).fetchall()
            if not rows:
                return []
            conn.execute(
                "DELETE FROM videos WHERE library_id = ? AND is_missing = 1",
                (library_id,),
            )
            return [
                DeletedVideoCacheRef(
                    video_id=int(row["id"]),
                    thumb_path=row["thumb_path"],
                    preview_path=row["preview_path"],
                )
                for row in rows
            ]
    finally:
        conn.close()
