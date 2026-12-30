from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.db.libraries_repo import LibraryNotFoundError
from backend.db.schema import connect
from backend.db.videos_repo import (
    UNSET,
    VideoQuery,
    VideoRecord,
    list_videos,
)

VALID_NODE_TYPES: frozenset[str] = frozenset({"folder", "series", "season"})
_NATURAL_SPLIT_RE = re.compile(r"(\d+)")


class FolderNotFoundError(Exception):
    pass


class InvalidCoverVideoError(Exception):
    pass


@dataclass(frozen=True)
class FolderMetadataRecord:
    library_id: int
    root_folder_id: int
    relative_path: str
    display_name: str | None
    sort_order: int | None
    cover_video_id: int | None
    node_type: str
    extra_json: Any | None
    created_at: str | None = None
    updated_at: str | None = None


@dataclass(frozen=True)
class BreadcrumbItem:
    name: str
    raw_name: str
    relative_path: str
    root_folder_id: int | None


@dataclass(frozen=True)
class BrowseFolderItem:
    library_id: int
    root_folder_id: int
    relative_path: str
    raw_name: str
    display_name: str
    sort_order: int | None
    node_type: str
    extra_json: Any | None
    video_count: int
    watched_count: int
    missing_count: int
    pinned_cover_video_id: int | None
    cover_video_id: int | None
    thumbnail_url: str | None
    preview_url: str | None
    preview_version: int | None


@dataclass(frozen=True)
class BrowseResult:
    library_id: int
    root_folder_id: int | None
    path: str
    breadcrumbs: list[BreadcrumbItem]
    folders: list[BrowseFolderItem]
    videos: list[VideoRecord]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_relative_path(raw: str) -> str:
    """Normalize a relative folder path to POSIX forward slashes with no edge slashes."""
    cleaned = raw.replace("\\", "/").strip().strip("/")
    if not cleaned:
        return ""
    parts: list[str] = []
    for segment in cleaned.split("/"):
        if not segment:
            continue
        if segment in {".", ".."}:
            raise ValueError(f"Invalid relative path segment: {segment!r}")
        parts.append(segment)
    return "/".join(parts)


def natural_sort_key(text: str) -> tuple[tuple[int, int | str], ...]:
    """Split text into numeric and alphabetic runs so 'Ep 2' < 'Ep 10'."""
    parts: list[tuple[int, int | str]] = []
    for chunk in _NATURAL_SPLIT_RE.split(text.casefold()):
        if not chunk:
            continue
        if chunk.isdigit():
            parts.append((0, int(chunk)))
        else:
            parts.append((1, chunk))
    return tuple(parts)


def _extract_relative_dir_parts(file_path: str, root_path: str) -> list[str] | None:
    file_norm = file_path.replace("\\", "/")
    root_norm = root_path.replace("\\", "/").rstrip("/")
    if not root_norm:
        return None
    prefix = f"{root_norm}/"
    if not file_norm.casefold().startswith(prefix.casefold()):
        return None
    rel_file = file_norm[len(prefix) :]
    if not rel_file:
        return None
    segments = [seg for seg in rel_file.split("/") if seg]
    if len(segments) <= 1:
        return []
    return segments[:-1]


def _parse_extra_json(raw: str | None) -> Any | None:
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return None


def _serialize_extra_json(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise ValueError(f"extra_json must be valid JSON: {exc}") from exc
        return json.dumps(parsed)
    try:
        return json.dumps(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"extra_json must be JSON-serializable: {exc}") from exc


def _row_to_meta(row: sqlite3.Row) -> FolderMetadataRecord:
    return FolderMetadataRecord(
        library_id=int(row["library_id"]),
        root_folder_id=int(row["root_folder_id"]),
        relative_path=str(row["relative_path"]),
        display_name=str(row["display_name"]) if row["display_name"] is not None else None,
        sort_order=int(row["sort_order"]) if row["sort_order"] is not None else None,
        cover_video_id=int(row["cover_video_id"]) if row["cover_video_id"] is not None else None,
        node_type=str(row["node_type"]),
        extra_json=_parse_extra_json(row["extra_json"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def _is_default_meta(
    *,
    display_name: str | None,
    sort_order: int | None,
    cover_video_id: int | None,
    node_type: str,
    extra_json_text: str | None,
) -> bool:
    return (
        display_name is None
        and sort_order is None
        and cover_video_id is None
        and node_type == "folder"
        and extra_json_text is None
    )


def _verify_library_exists(conn: sqlite3.Connection, library_id: int) -> str:
    row = conn.execute(
        "SELECT name FROM libraries WHERE id = ?",
        (library_id,),
    ).fetchone()
    if row is None:
        raise LibraryNotFoundError(f"Library {library_id} not found")
    return str(row["name"])


def _verify_root_folder(
    conn: sqlite3.Connection, library_id: int, root_folder_id: int
) -> str:
    row = conn.execute(
        "SELECT path FROM library_folders WHERE library_id = ? AND id = ?",
        (library_id, root_folder_id),
    ).fetchone()
    if row is None:
        raise FolderNotFoundError(
            f"Root folder {root_folder_id} not found in library {library_id}"
        )
    return str(row["path"])


def _verify_video_in_library(
    conn: sqlite3.Connection, library_id: int, video_id: int
) -> None:
    row = conn.execute(
        "SELECT 1 FROM videos WHERE library_id = ? AND id = ?",
        (library_id, video_id),
    ).fetchone()
    if row is None:
        raise InvalidCoverVideoError(
            f"Cover video {video_id} not found in library {library_id}"
        )


def _upsert_meta_row(
    conn: sqlite3.Connection,
    *,
    library_id: int,
    root_folder_id: int,
    relative_path: str,
    display_name: object = UNSET,
    sort_order: object = UNSET,
    cover_video_id: object = UNSET,
    node_type: object = UNSET,
    extra_json: object = UNSET,
) -> FolderMetadataRecord:
    norm_path = normalize_relative_path(relative_path)
    if not norm_path:
        raise ValueError("relative_path cannot be empty")

    current = conn.execute(
        """
        SELECT library_id, root_folder_id, relative_path, display_name,
               sort_order, cover_video_id, node_type, extra_json,
               created_at, updated_at
        FROM folder_metadata
        WHERE library_id = ? AND root_folder_id = ? AND relative_path = ?
        """,
        (library_id, root_folder_id, norm_path),
    ).fetchone()

    new_display_name: str | None = (
        str(current["display_name"])
        if current is not None and current["display_name"] is not None
        else None
    )
    if display_name is not UNSET:
        if display_name is None:
            new_display_name = None
        elif isinstance(display_name, str):
            stripped = display_name.strip()
            new_display_name = stripped if stripped else None
        else:
            raise ValueError("display_name must be a string or null")

    new_sort_order: int | None = (
        int(current["sort_order"])
        if current is not None and current["sort_order"] is not None
        else None
    )
    if sort_order is not UNSET:
        if sort_order is None:
            new_sort_order = None
        elif isinstance(sort_order, bool) or not isinstance(sort_order, int):
            raise ValueError(f"Invalid sort_order: {sort_order!r}")
        else:
            new_sort_order = sort_order

    new_cover_video_id: int | None = (
        int(current["cover_video_id"])
        if current is not None and current["cover_video_id"] is not None
        else None
    )
    if cover_video_id is not UNSET:
        if cover_video_id is None:
            new_cover_video_id = None
        elif isinstance(cover_video_id, bool) or not isinstance(cover_video_id, int):
            raise ValueError(f"Invalid cover_video_id: {cover_video_id!r}")
        else:
            _verify_video_in_library(conn, library_id, cover_video_id)
            new_cover_video_id = cover_video_id

    new_node_type = str(current["node_type"]) if current is not None else "folder"
    if node_type is not UNSET:
        if node_type is None or (isinstance(node_type, str) and not node_type.strip()):
            new_node_type = "folder"
        elif isinstance(node_type, str):
            cleaned_type = node_type.strip().lower()
            if cleaned_type not in VALID_NODE_TYPES:
                raise ValueError(
                    f"Invalid node_type {node_type!r}; expected one of {sorted(VALID_NODE_TYPES)}"
                )
            new_node_type = cleaned_type
        else:
            raise ValueError("node_type must be a string or null")

    new_extra_json_text: str | None = (
        str(current["extra_json"])
        if current is not None and current["extra_json"] is not None
        else None
    )
    if extra_json is not UNSET:
        new_extra_json_text = _serialize_extra_json(extra_json)

    if _is_default_meta(
        display_name=new_display_name,
        sort_order=new_sort_order,
        cover_video_id=new_cover_video_id,
        node_type=new_node_type,
        extra_json_text=new_extra_json_text,
    ):
        if current is not None:
            conn.execute(
                """
                DELETE FROM folder_metadata
                WHERE library_id = ? AND root_folder_id = ? AND relative_path = ?
                """,
                (library_id, root_folder_id, norm_path),
            )
        return FolderMetadataRecord(
            library_id=library_id,
            root_folder_id=root_folder_id,
            relative_path=str(current["relative_path"]) if current is not None else norm_path,
            display_name=None,
            sort_order=None,
            cover_video_id=None,
            node_type="folder",
            extra_json=None,
        )

    now = _now_iso()
    created_at = str(current["created_at"]) if current is not None else now
    stored_path = str(current["relative_path"]) if current is not None else norm_path
    conn.execute(
        """
        INSERT INTO folder_metadata (
            library_id, root_folder_id, relative_path,
            display_name, sort_order, cover_video_id,
            node_type, extra_json, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(library_id, root_folder_id, relative_path) DO UPDATE SET
            display_name = excluded.display_name,
            sort_order = excluded.sort_order,
            cover_video_id = excluded.cover_video_id,
            node_type = excluded.node_type,
            extra_json = excluded.extra_json,
            updated_at = excluded.updated_at
        """,
        (
            library_id,
            root_folder_id,
            stored_path,
            new_display_name,
            new_sort_order,
            new_cover_video_id,
            new_node_type,
            new_extra_json_text,
            created_at,
            now,
        ),
    )
    return FolderMetadataRecord(
        library_id=library_id,
        root_folder_id=root_folder_id,
        relative_path=stored_path,
        display_name=new_display_name,
        sort_order=new_sort_order,
        cover_video_id=new_cover_video_id,
        node_type=new_node_type,
        extra_json=_parse_extra_json(new_extra_json_text),
        created_at=created_at,
        updated_at=now,
    )


def upsert_folder_metadata(
    db_path: Path,
    library_id: int,
    root_folder_id: int,
    relative_path: str,
    *,
    display_name: object = UNSET,
    sort_order: object = UNSET,
    cover_video_id: object = UNSET,
    node_type: object = UNSET,
    extra_json: object = UNSET,
) -> FolderMetadataRecord:
    conn = connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            _verify_library_exists(conn, library_id)
            _verify_root_folder(conn, library_id, root_folder_id)
            record = _upsert_meta_row(
                conn,
                library_id=library_id,
                root_folder_id=root_folder_id,
                relative_path=relative_path,
                display_name=display_name,
                sort_order=sort_order,
                cover_video_id=cover_video_id,
                node_type=node_type,
                extra_json=extra_json,
            )
            conn.commit()
            return record
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise
    finally:
        conn.close()


def _parent_rel_path(norm_path: str) -> str:
    idx = norm_path.rfind("/")
    return "" if idx == -1 else norm_path[:idx]


def reorder_folders(
    db_path: Path,
    library_id: int,
    root_folder_id: int,
    *,
    ordered_paths: list[str] | tuple[str, ...] | None = None,
    items: list[tuple[str, int | None]] | None = None,
    reset: bool = False,
    parent_path: str = "",
) -> list[FolderMetadataRecord]:
    """Bulk-set or reset folder_metadata.sort_order for sibling folders."""
    modes = sum(
        1
        for active in (ordered_paths is not None, items is not None, bool(reset))
        if active
    )
    if modes != 1:
        raise ValueError(
            "Provide exactly one of ordered_paths, items, or reset=True"
        )

    conn = connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            _verify_library_exists(conn, library_id)
            _verify_root_folder(conn, library_id, root_folder_id)
            results: list[FolderMetadataRecord] = []

            if ordered_paths is not None:
                if not ordered_paths:
                    raise ValueError("ordered_paths cannot be empty")
                seen: set[str] = set()
                idx = 0
                for raw_path in ordered_paths:
                    norm = normalize_relative_path(raw_path)
                    if not norm:
                        raise ValueError("relative_path cannot be empty")
                    key = norm.casefold()
                    if key in seen:
                        continue
                    seen.add(key)
                    results.append(
                        _upsert_meta_row(
                            conn,
                            library_id=library_id,
                            root_folder_id=root_folder_id,
                            relative_path=norm,
                            sort_order=idx,
                        )
                    )
                    idx += 1
            elif items is not None:
                if not items:
                    raise ValueError("items cannot be empty")
                seen = set()
                for raw_path, order in items:
                    norm = normalize_relative_path(raw_path)
                    if not norm:
                        raise ValueError("relative_path cannot be empty")
                    key = norm.casefold()
                    if key in seen:
                        continue
                    seen.add(key)
                    results.append(
                        _upsert_meta_row(
                            conn,
                            library_id=library_id,
                            root_folder_id=root_folder_id,
                            relative_path=norm,
                            sort_order=order,
                        )
                    )
            else:
                norm_parent = normalize_relative_path(parent_path).casefold()
                rows = conn.execute(
                    """
                    SELECT relative_path
                    FROM folder_metadata
                    WHERE library_id = ? AND root_folder_id = ?
                    """,
                    (library_id, root_folder_id),
                ).fetchall()
                for row in rows:
                    row_path = normalize_relative_path(str(row["relative_path"]))
                    if _parent_rel_path(row_path).casefold() == norm_parent:
                        results.append(
                            _upsert_meta_row(
                                conn,
                                library_id=library_id,
                                root_folder_id=root_folder_id,
                                relative_path=row_path,
                                sort_order=None,
                            )
                        )

            conn.commit()
            return results
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise
    finally:
        conn.close()


def _media_urls_from_video(
    video: VideoRecord,
    *,
    require_ready_preview: bool,
) -> tuple[str | None, str | None, int | None]:
    thumb_url = (
        f"/cache/{video.thumb_path}?v={video.thumb_version}"
        if video.thumb_path
        else None
    )
    has_preview = bool(video.preview_path) and (
        not require_ready_preview or video.preview_status == "ready"
    )
    preview_url = (
        f"/cache/{video.preview_path}?v={video.preview_version}"
        if has_preview
        else None
    )
    preview_version = video.preview_version if has_preview else None
    return thumb_url, preview_url, preview_version


def _video_path_sort_key(
    *,
    root_folder_id: int,
    child_parts: list[str],
    video: VideoRecord,
    meta_by_key: dict[tuple[int, str], FolderMetadataRecord],
) -> tuple[Any, ...]:
    folder_keys: list[tuple[Any, ...]] = []
    for i in range(1, len(child_parts) + 1):
        prefix = "/".join(child_parts[:i])
        meta = meta_by_key.get((root_folder_id, prefix.casefold()))
        disp = meta.display_name if (meta and meta.display_name) else child_parts[i - 1]
        order = meta.sort_order if meta else None
        folder_keys.append(
            (
                order is None,
                order if order is not None else 0,
                natural_sort_key(disp),
                disp.casefold(),
            )
        )
    return (
        video.is_missing,
        tuple(folder_keys),
        video.sort_order is None,
        video.sort_order if video.sort_order is not None else 0,
        natural_sort_key(video.title),
        natural_sort_key(video.filename),
        video.id,
    )


def browse_library(
    db_path: Path,
    library_id: int,
    *,
    path: str = "",
    root_folder_id: int | None = None,
    search: str | None = None,
) -> BrowseResult:
    """Return immediate child folders and direct videos at `path`, purely from SQLite."""
    norm_path = normalize_relative_path(path)
    target_parts = norm_path.split("/") if norm_path else []
    target_parts_cf = [part.casefold() for part in target_parts]
    target_depth = len(target_parts)

    conn = connect(db_path)
    try:
        library_name = _verify_library_exists(conn, library_id)
        if root_folder_id is not None:
            _verify_root_folder(conn, library_id, root_folder_id)

        folder_rows = conn.execute(
            """
            SELECT id, path
            FROM library_folders
            WHERE library_id = ?
            ORDER BY id ASC
            """,
            (library_id,),
        ).fetchall()
        root_paths: dict[int, str] = {
            int(row["id"]): str(row["path"]) for row in folder_rows
        }

        meta_rows = conn.execute(
            """
            SELECT library_id, root_folder_id, relative_path, display_name,
                   sort_order, cover_video_id, node_type, extra_json,
                   created_at, updated_at
            FROM folder_metadata
            WHERE library_id = ?
            """,
            (library_id,),
        ).fetchall()
        meta_by_key: dict[tuple[int, str], FolderMetadataRecord] = {}
        for row in meta_rows:
            rec = _row_to_meta(row)
            meta_by_key[(rec.root_folder_id, rec.relative_path.casefold())] = rec
    finally:
        conn.close()

    all_videos = list_videos(db_path, library_id, VideoQuery())
    videos_by_id: dict[int, VideoRecord] = {v.id: v for v in all_videos}

    cleaned_search = search.strip() if search is not None else ""
    matching_video_ids: set[int] | None = None
    search_cf = cleaned_search.casefold()
    if cleaned_search:
        matched = list_videos(db_path, library_id, VideoQuery(search=cleaned_search))
        matching_video_ids = {v.id for v in matched}

    # Immediate child folder buckets keyed by (root_folder_id, child_rel_path.casefold())
    child_buckets: dict[tuple[int, str], dict[str, Any]] = {}
    direct_videos: list[VideoRecord] = []
    matched_roots_for_path: set[int] = set()
    # Preserve disk casing for breadcrumb segments when available
    crumb_raw_by_depth: dict[int, str] = {}

    for video in all_videos:
        vid_root_id = video.folder_id
        if vid_root_id is None or vid_root_id not in root_paths:
            continue
        if root_folder_id is not None and vid_root_id != root_folder_id:
            continue
        dir_parts = _extract_relative_dir_parts(video.file_path, root_paths[vid_root_id])
        if dir_parts is None:
            continue
        if len(dir_parts) < target_depth:
            continue
        if [part.casefold() for part in dir_parts[:target_depth]] != target_parts_cf:
            continue

        matched_roots_for_path.add(vid_root_id)
        for depth in range(target_depth):
            crumb_raw_by_depth.setdefault(depth, dir_parts[depth])

        if len(dir_parts) == target_depth:
            if matching_video_ids is None or video.id in matching_video_ids:
                direct_videos.append(video)
        else:
            child_rel_parts = dir_parts[: target_depth + 1]
            child_rel_path = "/".join(child_rel_parts)
            child_raw_name = child_rel_parts[-1]
            bucket_key = (vid_root_id, child_rel_path.casefold())
            bucket = child_buckets.get(bucket_key)
            if bucket is None:
                bucket = {
                    "root_folder_id": vid_root_id,
                    "relative_path": child_rel_path,
                    "raw_name": child_raw_name,
                    "entries": [],
                }
                child_buckets[bucket_key] = bucket
            bucket["entries"].append((video, dir_parts))

    # Build breadcrumbs
    resolved_root_id = root_folder_id
    if resolved_root_id is None and target_parts and len(matched_roots_for_path) == 1:
        resolved_root_id = next(iter(matched_roots_for_path))

    breadcrumbs: list[BreadcrumbItem] = [
        BreadcrumbItem(
            name=library_name,
            raw_name="",
            relative_path="",
            root_folder_id=None,
        )
    ]
    accumulated_parts: list[str] = []
    for idx, part in enumerate(target_parts):
        raw_seg = crumb_raw_by_depth.get(idx, part)
        accumulated_parts.append(raw_seg)
        crumb_rel = "/".join(accumulated_parts)
        crumb_meta: FolderMetadataRecord | None = None
        if resolved_root_id is not None:
            crumb_meta = meta_by_key.get((resolved_root_id, crumb_rel.casefold()))
        crumb_name = (
            crumb_meta.display_name
            if (crumb_meta is not None and crumb_meta.display_name)
            else raw_seg
        )
        breadcrumbs.append(
            BreadcrumbItem(
                name=crumb_name,
                raw_name=raw_seg,
                relative_path=crumb_rel,
                root_folder_id=resolved_root_id,
            )
        )

    # Assemble child folder summaries
    folder_items: list[BrowseFolderItem] = []
    for bucket_key, bucket in child_buckets.items():
        b_root_id: int = bucket["root_folder_id"]
        b_rel_path: str = bucket["relative_path"]
        b_raw_name: str = bucket["raw_name"]
        meta = meta_by_key.get(bucket_key)

        display_name = (
            meta.display_name
            if (meta is not None and meta.display_name)
            else b_raw_name
        )
        sort_order = meta.sort_order if meta is not None else None
        node_type = meta.node_type if meta is not None else "folder"
        extra_json = meta.extra_json if meta is not None else None
        pinned_cover_id = meta.cover_video_id if meta is not None else None

        entries: list[tuple[VideoRecord, list[str]]] = bucket["entries"]
        if matching_video_ids is not None:
            folder_name_hit = (
                search_cf in display_name.casefold()
                or search_cf in b_raw_name.casefold()
            )
            if folder_name_hit:
                effective_entries = entries
            else:
                effective_entries = [
                    pair for pair in entries if pair[0].id in matching_video_ids
                ]
                if not effective_entries:
                    continue
        else:
            effective_entries = entries

        video_count = sum(1 for v, _ in effective_entries if not v.is_missing)
        watched_count = sum(
            1
            for v, _ in effective_entries
            if not v.is_missing and v.watch_status == "watched"
        )
        missing_count = sum(1 for v, _ in effective_entries if v.is_missing)

        cover_video_id: int | None = None
        thumbnail_url: str | None = None
        preview_url: str | None = None
        preview_version: int | None = None

        if pinned_cover_id is not None and pinned_cover_id in videos_by_id:
            pinned = videos_by_id[pinned_cover_id]
            cover_video_id = pinned.id
            thumbnail_url, preview_url, preview_version = _media_urls_from_video(
                pinned, require_ready_preview=False
            )
        else:
            sorted_entries = sorted(
                effective_entries,
                key=lambda pair: _video_path_sort_key(
                    root_folder_id=b_root_id,
                    child_parts=pair[1],
                    video=pair[0],
                    meta_by_key=meta_by_key,
                ),
            )
            for candidate, _ in sorted_entries:
                has_thumb = bool(candidate.thumb_path)
                has_preview = (
                    bool(candidate.preview_path)
                    and candidate.preview_status == "ready"
                )
                if has_thumb or has_preview:
                    cover_video_id = candidate.id
                    thumbnail_url, preview_url, preview_version = (
                        _media_urls_from_video(
                            candidate, require_ready_preview=True
                        )
                    )
                    break

        folder_items.append(
            BrowseFolderItem(
                library_id=library_id,
                root_folder_id=b_root_id,
                relative_path=b_rel_path,
                raw_name=b_raw_name,
                display_name=display_name,
                sort_order=sort_order,
                node_type=node_type,
                extra_json=extra_json,
                video_count=video_count,
                watched_count=watched_count,
                missing_count=missing_count,
                pinned_cover_video_id=pinned_cover_id,
                cover_video_id=cover_video_id,
                thumbnail_url=thumbnail_url,
                preview_url=preview_url,
                preview_version=preview_version,
            )
        )

    folder_items.sort(
        key=lambda f: (
            f.sort_order is None,
            f.sort_order if f.sort_order is not None else 0,
            natural_sort_key(f.display_name),
            f.display_name.casefold(),
            f.relative_path.casefold(),
            f.root_folder_id,
        )
    )

    direct_videos.sort(
        key=lambda v: (
            v.is_missing,
            v.sort_order is None,
            v.sort_order if v.sort_order is not None else 0,
            natural_sort_key(v.title),
            natural_sort_key(v.filename),
            v.id,
        )
    )

    canonical_path = "/".join(
        crumb_raw_by_depth.get(idx, part) for idx, part in enumerate(target_parts)
    )
    return BrowseResult(
        library_id=library_id,
        root_folder_id=resolved_root_id,
        path=canonical_path,
        breadcrumbs=breadcrumbs,
        folders=folder_items,
        videos=direct_videos,
    )
