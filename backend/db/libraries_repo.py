from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from backend.db.schema import connect
from backend.db.videos_repo import DeletedVideoCacheRef

ViewMode = Literal["flat", "folders"]
VALID_VIEW_MODES: frozenset[str] = frozenset({"flat", "folders"})


class LibraryNotFoundError(Exception):
    pass


class LibraryConflictError(Exception):
    pass


@dataclass(frozen=True)
class LibraryFolderRecord:
    id: int
    library_id: int
    path: str
    created_at: str


@dataclass(frozen=True)
class LibraryRecord:
    id: int
    name: str
    auto_seed_channel: bool
    auto_seed_category: bool
    folders: list[LibraryFolderRecord]
    video_count: int
    missing_count: int
    created_at: str
    updated_at: str
    view_mode: str = "flat"
    sort_order: int | None = None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_folder_path(raw_path: str) -> str:
    cleaned = raw_path.strip().strip('"')
    if not cleaned:
        return ""
    if len(cleaned) >= 2 and cleaned[1] == ":":
        if len(cleaned) == 2:
            return f"{cleaned}\\"
        drive = cleaned[:2]
        rest = cleaned[2:].rstrip("\\/")
        if not rest:
            return f"{drive}\\"
        return f"{drive}{rest}"
    stripped = cleaned.rstrip("\\/")
    return stripped if stripped else cleaned


def _dedupe_folders(folders: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for raw in folders:
        normalized = normalize_folder_path(raw)
        if not normalized:
            continue
        key = normalized.lower()
        if key not in seen:
            seen.add(key)
            result.append(normalized)
    return result


def _load_folders(
    conn: sqlite3.Connection, library_id: int
) -> list[LibraryFolderRecord]:
    rows = conn.execute(
        """
        SELECT id, library_id, path, created_at
        FROM library_folders
        WHERE library_id = ?
        ORDER BY id ASC
        """,
        (library_id,),
    ).fetchall()
    return [
        LibraryFolderRecord(
            id=int(row["id"]),
            library_id=int(row["library_id"]),
            path=str(row["path"]),
            created_at=str(row["created_at"]),
        )
        for row in rows
    ]


def _row_to_library(conn: sqlite3.Connection, row: sqlite3.Row) -> LibraryRecord:
    library_id = int(row["id"])
    return LibraryRecord(
        id=library_id,
        name=str(row["name"]),
        auto_seed_channel=bool(row["auto_seed_channel"]),
        auto_seed_category=bool(row["auto_seed_category"]),
        folders=_load_folders(conn, library_id),
        video_count=int(row["video_count"]),
        missing_count=int(row["missing_count"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        view_mode=str(row["view_mode"]),
        sort_order=int(row["sort_order"]) if row["sort_order"] is not None else None,
    )


def _fetch_library_row(
    conn: sqlite3.Connection, library_id: int
) -> sqlite3.Row | None:
    return conn.execute(
        """
        SELECT
            l.id,
            l.name,
            l.auto_seed_channel,
            l.auto_seed_category,
            l.view_mode,
            l.sort_order,
            l.created_at,
            l.updated_at,
            (SELECT COUNT(*) FROM videos v WHERE v.library_id = l.id AND v.is_missing = 0) AS video_count,
            (SELECT COUNT(*) FROM videos v WHERE v.library_id = l.id AND v.is_missing = 1) AS missing_count
        FROM libraries l
        WHERE l.id = ?
        """,
        (library_id,),
    ).fetchone()


def list_libraries(db_path: Path) -> list[LibraryRecord]:
    conn = connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT
                l.id,
                l.name,
                l.auto_seed_channel,
                l.auto_seed_category,
                l.view_mode,
                l.sort_order,
                l.created_at,
                l.updated_at,
                (SELECT COUNT(*) FROM videos v WHERE v.library_id = l.id AND v.is_missing = 0) AS video_count,
                (SELECT COUNT(*) FROM videos v WHERE v.library_id = l.id AND v.is_missing = 1) AS missing_count
            FROM libraries l
            ORDER BY COALESCE(l.sort_order, 2147483647) ASC, l.name COLLATE NOCASE ASC, l.id ASC
            """
        ).fetchall()
        return [_row_to_library(conn, row) for row in rows]
    finally:
        conn.close()


def get_library(db_path: Path, library_id: int) -> LibraryRecord | None:
    conn = connect(db_path)
    try:
        row = _fetch_library_row(conn, library_id)
        return _row_to_library(conn, row) if row is not None else None
    finally:
        conn.close()


def create_library(
    db_path: Path,
    *,
    name: str,
    folders: list[str] | None = None,
    auto_seed_channel: bool = False,
    auto_seed_category: bool = False,
    view_mode: str = "flat",
) -> LibraryRecord:
    if view_mode not in VALID_VIEW_MODES:
        raise ValueError(f"Invalid view_mode: {view_mode!r}")
    cleaned_name = name.strip()
    deduped_folders = _dedupe_folders(folders or [])
    now = _now_iso()
    conn = connect(db_path)
    try:
        with conn:
            has_null = (
                conn.execute(
                    "SELECT 1 FROM libraries WHERE sort_order IS NULL LIMIT 1"
                ).fetchone()
                is not None
            )
            if has_null:
                existing_ids = [
                    int(r["id"])
                    for r in conn.execute(
                        """
                        SELECT id
                        FROM libraries
                        ORDER BY COALESCE(sort_order, 2147483647) ASC, name COLLATE NOCASE ASC, id ASC
                        """
                    ).fetchall()
                ]
                for idx, existing_id in enumerate(existing_ids):
                    conn.execute(
                        "UPDATE libraries SET sort_order = ? WHERE id = ?",
                        (idx, existing_id),
                    )
                next_sort_order = len(existing_ids)
            else:
                max_row = conn.execute(
                    "SELECT MAX(sort_order) AS max_order FROM libraries"
                ).fetchone()
                next_sort_order = (
                    int(max_row["max_order"]) + 1
                    if max_row is not None and max_row["max_order"] is not None
                    else 0
                )

            cursor = conn.execute(
                """
                INSERT INTO libraries (
                    name, auto_seed_channel, auto_seed_category, view_mode, sort_order, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cleaned_name,
                    int(auto_seed_channel),
                    int(auto_seed_category),
                    view_mode,
                    next_sort_order,
                    now,
                    now,
                ),
            )
            library_id = int(cursor.lastrowid)
            for folder_path in deduped_folders:
                conn.execute(
                    """
                    INSERT INTO library_folders (library_id, path, created_at)
                    VALUES (?, ?, ?)
                    """,
                    (library_id, folder_path, now),
                )
        row = _fetch_library_row(conn, library_id)
        assert row is not None
        return _row_to_library(conn, row)
    except sqlite3.IntegrityError as exc:
        raise LibraryConflictError(f"Library '{cleaned_name}' already exists") from exc
    finally:
        conn.close()


def _path_key(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def _is_under_folder(file_path_str: str, folder_path_str: str) -> bool:
    file_norm = _path_key(file_path_str)
    folder_norm = _path_key(folder_path_str)
    if file_norm == folder_norm:
        return True
    sep = os.sep
    prefix = folder_norm if folder_norm.endswith(sep) else folder_norm + sep
    return file_norm.startswith(prefix)


def _sync_folders(
    conn: sqlite3.Connection, library_id: int, folders: list[str], now: str
) -> list[DeletedVideoCacheRef]:
    desired = _dedupe_folders(folders)
    desired_by_key = {path.lower(): path for path in desired}

    existing_rows = conn.execute(
        "SELECT id, path FROM library_folders WHERE library_id = ?",
        (library_id,),
    ).fetchall()
    removed_folders: list[tuple[int, str]] = []
    existing_by_key: dict[str, int] = {}
    for row in existing_rows:
        folder_id = int(row["id"])
        folder_path = str(row["path"])
        key = folder_path.lower()
        existing_by_key[key] = folder_id
        if key not in desired_by_key:
            removed_folders.append((folder_id, folder_path))

    removed_refs: list[DeletedVideoCacheRef] = []
    if removed_folders:
        removed_ids = {folder_id for folder_id, _ in removed_folders}
        removed_paths = [folder_path for _, folder_path in removed_folders]
        remaining_paths = list(desired_by_key.values())

        video_rows = conn.execute(
            """
            SELECT id, folder_id, file_path, thumb_path, preview_path
            FROM videos
            WHERE library_id = ?
            """,
            (library_id,),
        ).fetchall()

        video_ids_to_delete: list[int] = []
        for vrow in video_rows:
            v_file = str(vrow["file_path"])
            v_folder_id = (
                int(vrow["folder_id"]) if vrow["folder_id"] is not None else None
            )
            belongs_to_removed = v_folder_id in removed_ids or (
                v_folder_id is None
                and any(_is_under_folder(v_file, rp) for rp in removed_paths)
            )
            if not belongs_to_removed:
                continue
            if any(_is_under_folder(v_file, keep_path) for keep_path in remaining_paths):
                continue
            vid = int(vrow["id"])
            video_ids_to_delete.append(vid)
            removed_refs.append(
                DeletedVideoCacheRef(
                    video_id=vid,
                    thumb_path=str(vrow["thumb_path"])
                    if vrow["thumb_path"] is not None
                    else None,
                    preview_path=str(vrow["preview_path"])
                    if vrow["preview_path"] is not None
                    else None,
                )
            )

        # Delete videos BEFORE deleting library_folders so trg_library_folders_before_delete
        # doesn't NULL out folder_id first. Cascaded FKs clear join tables, history, and covers.
        if video_ids_to_delete:
            chunk_size = 500
            for start in range(0, len(video_ids_to_delete), chunk_size):
                chunk = video_ids_to_delete[start : start + chunk_size]
                placeholders = ",".join("?" for _ in chunk)
                conn.execute(
                    f"DELETE FROM videos_fts WHERE library_id = ? AND video_id IN ({placeholders})",
                    [library_id, *chunk],
                )
                conn.execute(
                    f"DELETE FROM videos WHERE library_id = ? AND id IN ({placeholders})",
                    [library_id, *chunk],
                )

        for folder_id, _ in removed_folders:
            conn.execute(
                "DELETE FROM library_folders WHERE library_id = ? AND id = ?",
                (library_id, folder_id),
            )

    for key, path in desired_by_key.items():
        if key not in existing_by_key:
            conn.execute(
                """
                INSERT INTO library_folders (library_id, path, created_at)
                VALUES (?, ?, ?)
                """,
                (library_id, path, now),
            )

    return removed_refs


def update_library_with_removed_cache(
    db_path: Path,
    library_id: int,
    *,
    name: str | None = None,
    folders: list[str] | None = None,
    auto_seed_channel: bool | None = None,
    auto_seed_category: bool | None = None,
    view_mode: str | None = None,
) -> tuple[LibraryRecord, list[DeletedVideoCacheRef]]:
    if view_mode is not None and view_mode not in VALID_VIEW_MODES:
        raise ValueError(f"Invalid view_mode: {view_mode!r}")
    now = _now_iso()
    removed_refs: list[DeletedVideoCacheRef] = []
    conn = connect(db_path)
    try:
        with conn:
            current = conn.execute(
                """
                SELECT name, auto_seed_channel, auto_seed_category, view_mode
                FROM libraries
                WHERE id = ?
                """,
                (library_id,),
            ).fetchone()
            if current is None:
                raise LibraryNotFoundError(f"Library {library_id} not found")

            new_name = name.strip() if name is not None else str(current["name"])
            new_seed_channel = (
                int(auto_seed_channel)
                if auto_seed_channel is not None
                else int(current["auto_seed_channel"])
            )
            new_seed_category = (
                int(auto_seed_category)
                if auto_seed_category is not None
                else int(current["auto_seed_category"])
            )
            new_view_mode = (
                view_mode if view_mode is not None else str(current["view_mode"])
            )

            conn.execute(
                """
                UPDATE libraries
                SET name = ?,
                    auto_seed_channel = ?,
                    auto_seed_category = ?,
                    view_mode = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    new_name,
                    new_seed_channel,
                    new_seed_category,
                    new_view_mode,
                    now,
                    library_id,
                ),
            )
            if folders is not None:
                removed_refs = _sync_folders(conn, library_id, folders, now)

        row = _fetch_library_row(conn, library_id)
        assert row is not None
        return _row_to_library(conn, row), removed_refs
    except sqlite3.IntegrityError as exc:
        raise LibraryConflictError(f"Library name already exists") from exc
    finally:
        conn.close()


def update_library(
    db_path: Path,
    library_id: int,
    *,
    name: str | None = None,
    folders: list[str] | None = None,
    auto_seed_channel: bool | None = None,
    auto_seed_category: bool | None = None,
    view_mode: str | None = None,
) -> LibraryRecord:
    record, _ = update_library_with_removed_cache(
        db_path,
        library_id,
        name=name,
        folders=folders,
        auto_seed_channel=auto_seed_channel,
        auto_seed_category=auto_seed_category,
        view_mode=view_mode,
    )
    return record


def reorder_libraries(
    db_path: Path, ordered_library_ids: list[int]
) -> list[LibraryRecord]:
    if len(set(ordered_library_ids)) != len(ordered_library_ids):
        raise ValueError("Duplicate library IDs are not allowed")

    conn = connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE;")
        try:
            existing_rows = conn.execute("SELECT id FROM libraries").fetchall()
            existing_ids = {int(row["id"]) for row in existing_rows}

            unknown_ids = [
                lib_id for lib_id in ordered_library_ids if lib_id not in existing_ids
            ]
            if unknown_ids:
                raise LibraryNotFoundError(
                    f"Libraries not found: {', '.join(str(i) for i in unknown_ids)}"
                )

            if set(ordered_library_ids) != existing_ids:
                missing_ids = sorted(existing_ids - set(ordered_library_ids))
                raise ValueError(
                    f"ordered_library_ids must include all libraries (missing: {', '.join(str(i) for i in missing_ids)})"
                )

            for idx, lib_id in enumerate(ordered_library_ids):
                conn.execute(
                    "UPDATE libraries SET sort_order = ? WHERE id = ?",
                    (idx, lib_id),
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise

        rows = conn.execute(
            """
            SELECT
                l.id,
                l.name,
                l.auto_seed_channel,
                l.auto_seed_category,
                l.view_mode,
                l.sort_order,
                l.created_at,
                l.updated_at,
                (SELECT COUNT(*) FROM videos v WHERE v.library_id = l.id AND v.is_missing = 0) AS video_count,
                (SELECT COUNT(*) FROM videos v WHERE v.library_id = l.id AND v.is_missing = 1) AS missing_count
            FROM libraries l
            ORDER BY COALESCE(l.sort_order, 2147483647) ASC, l.name COLLATE NOCASE ASC, l.id ASC
            """
        ).fetchall()
        return [_row_to_library(conn, row) for row in rows]
    finally:
        conn.close()


def delete_library(db_path: Path, library_id: int) -> bool:
    conn = connect(db_path)
    try:
        with conn:
            exists = conn.execute(
                "SELECT 1 FROM libraries WHERE id = ?", (library_id,)
            ).fetchone()
            if exists is None:
                return False
            conn.execute("DELETE FROM videos_fts WHERE library_id = ?", (library_id,))
            conn.execute("DELETE FROM folder_metadata WHERE library_id = ?", (library_id,))
            conn.execute("DELETE FROM view_history WHERE library_id = ?", (library_id,))
            conn.execute("DELETE FROM video_tags WHERE library_id = ?", (library_id,))
            conn.execute("DELETE FROM video_people WHERE library_id = ?", (library_id,))
            conn.execute("DELETE FROM videos WHERE library_id = ?", (library_id,))
            conn.execute("DELETE FROM libraries WHERE id = ?", (library_id,))
            return True
    finally:
        conn.close()
