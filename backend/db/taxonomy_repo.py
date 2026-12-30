from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from backend.db.schema import connect
from backend.db.videos_repo import sync_video_fts

TaxonomyKind = Literal["tags", "people", "channels", "categories"]

_TAXONOMY_SPECS: dict[TaxonomyKind, tuple[str, str | None, str]] = {
    "tags": ("tags", "video_tags", "tag_id"),
    "people": ("people", "video_people", "person_id"),
    "channels": ("channels", None, "channel_id"),
    "categories": ("categories", "video_categories", "category_id"),
}


class TaxonomyNotFoundError(Exception):
    pass


class TaxonomyConflictError(Exception):
    pass


@dataclass(frozen=True)
class TaxonomyItemRecord:
    id: int
    library_id: int
    name: str
    video_count: int
    created_at: str


@dataclass(frozen=True)
class LibraryTaxonomyRecord:
    tags: list[TaxonomyItemRecord]
    people: list[TaxonomyItemRecord]
    channels: list[TaxonomyItemRecord]
    categories: list[TaxonomyItemRecord]


@dataclass(frozen=True)
class PruneUnusedResult:
    deleted_counts: dict[TaxonomyKind, int]
    total_deleted: int


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _spec_for(kind: TaxonomyKind) -> tuple[str, str | None, str]:
    if kind not in _TAXONOMY_SPECS:
        raise ValueError(f"Unsupported taxonomy kind: {kind}")
    return _TAXONOMY_SPECS[kind]


def _clean_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned:
        raise ValueError("Taxonomy name cannot be blank")
    return cleaned


def _list_items_on_conn(
    conn: sqlite3.Connection,
    library_id: int,
    kind: TaxonomyKind,
) -> list[TaxonomyItemRecord]:
    table, join_table, fk_col = _spec_for(kind)
    if join_table is not None:
        rows = conn.execute(
            f"""
            SELECT
                e.id,
                e.library_id,
                e.name,
                e.created_at,
                (
                    SELECT COUNT(*)
                    FROM {join_table} j
                    WHERE j.library_id = e.library_id AND j.{fk_col} = e.id
                ) AS video_count
            FROM {table} e
            WHERE e.library_id = ?
            ORDER BY e.name COLLATE NOCASE ASC, e.id ASC
            """,
            (library_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            f"""
            SELECT
                e.id,
                e.library_id,
                e.name,
                e.created_at,
                (
                    SELECT COUNT(*)
                    FROM videos v
                    WHERE v.library_id = e.library_id AND v.{fk_col} = e.id
                ) AS video_count
            FROM {table} e
            WHERE e.library_id = ?
            ORDER BY e.name COLLATE NOCASE ASC, e.id ASC
            """,
            (library_id,),
        ).fetchall()

    return [
        TaxonomyItemRecord(
            id=int(row["id"]),
            library_id=int(row["library_id"]),
            name=str(row["name"]),
            video_count=int(row["video_count"]),
            created_at=str(row["created_at"]),
        )
        for row in rows
    ]


def _fetch_item_on_conn(
    conn: sqlite3.Connection,
    library_id: int,
    kind: TaxonomyKind,
    item_id: int,
) -> TaxonomyItemRecord | None:
    table, join_table, fk_col = _spec_for(kind)
    if join_table is not None:
        row = conn.execute(
            f"""
            SELECT
                e.id,
                e.library_id,
                e.name,
                e.created_at,
                (
                    SELECT COUNT(*)
                    FROM {join_table} j
                    WHERE j.library_id = e.library_id AND j.{fk_col} = e.id
                ) AS video_count
            FROM {table} e
            WHERE e.library_id = ? AND e.id = ?
            """,
            (library_id, item_id),
        ).fetchone()
    else:
        row = conn.execute(
            f"""
            SELECT
                e.id,
                e.library_id,
                e.name,
                e.created_at,
                (
                    SELECT COUNT(*)
                    FROM videos v
                    WHERE v.library_id = e.library_id AND v.{fk_col} = e.id
                ) AS video_count
            FROM {table} e
            WHERE e.library_id = ? AND e.id = ?
            """,
            (library_id, item_id),
        ).fetchone()

    if row is None:
        return None
    return TaxonomyItemRecord(
        id=int(row["id"]),
        library_id=int(row["library_id"]),
        name=str(row["name"]),
        video_count=int(row["video_count"]),
        created_at=str(row["created_at"]),
    )


def _affected_video_ids(
    conn: sqlite3.Connection,
    library_id: int,
    kind: TaxonomyKind,
    item_id: int,
) -> list[int]:
    _, join_table, fk_col = _spec_for(kind)
    if join_table is not None:
        rows = conn.execute(
            f"""
            SELECT video_id
            FROM {join_table}
            WHERE library_id = ? AND {fk_col} = ?
            """,
            (library_id, item_id),
        ).fetchall()
        return [int(r["video_id"]) for r in rows]

    rows = conn.execute(
        f"""
        SELECT id AS video_id
        FROM videos
        WHERE library_id = ? AND {fk_col} = ?
        """,
        (library_id, item_id),
    ).fetchall()
    return [int(r["video_id"]) for r in rows]


def list_taxonomy_items(
    db_path: Path,
    library_id: int,
    kind: TaxonomyKind,
) -> list[TaxonomyItemRecord]:
    conn = connect(db_path)
    try:
        return _list_items_on_conn(conn, library_id, kind)
    finally:
        conn.close()


def get_library_taxonomy(
    db_path: Path,
    library_id: int,
) -> LibraryTaxonomyRecord:
    conn = connect(db_path)
    try:
        return LibraryTaxonomyRecord(
            tags=_list_items_on_conn(conn, library_id, "tags"),
            people=_list_items_on_conn(conn, library_id, "people"),
            channels=_list_items_on_conn(conn, library_id, "channels"),
            categories=_list_items_on_conn(conn, library_id, "categories"),
        )
    finally:
        conn.close()


def create_taxonomy_item(
    db_path: Path,
    library_id: int,
    kind: TaxonomyKind,
    name: str,
) -> TaxonomyItemRecord:
    table, _, _ = _spec_for(kind)
    cleaned = _clean_name(name)
    now = _now_iso()
    conn = connect(db_path)
    try:
        with conn:
            cursor = conn.execute(
                f"INSERT INTO {table} (library_id, name, created_at) VALUES (?, ?, ?)",
                (library_id, cleaned, now),
            )
            item_id = int(cursor.lastrowid)
        item = _fetch_item_on_conn(conn, library_id, kind, item_id)
        assert item is not None
        return item
    except sqlite3.IntegrityError as exc:
        raise TaxonomyConflictError(
            f"{kind[:-1].capitalize() if kind != 'people' else 'Person'} '{cleaned}' already exists in this library"
        ) from exc
    finally:
        conn.close()


def rename_taxonomy_item(
    db_path: Path,
    library_id: int,
    kind: TaxonomyKind,
    item_id: int,
    name: str,
) -> TaxonomyItemRecord:
    table, _, _ = _spec_for(kind)
    cleaned = _clean_name(name)
    conn = connect(db_path)
    try:
        with conn:
            exists = conn.execute(
                f"SELECT 1 FROM {table} WHERE library_id = ? AND id = ?",
                (library_id, item_id),
            ).fetchone()
            if exists is None:
                raise TaxonomyNotFoundError(
                    f"Item {item_id} not found in {kind} for library {library_id}"
                )
            conn.execute(
                f"UPDATE {table} SET name = ? WHERE library_id = ? AND id = ?",
                (cleaned, library_id, item_id),
            )
            for video_id in _affected_video_ids(conn, library_id, kind, item_id):
                sync_video_fts(conn, library_id, video_id)
        item = _fetch_item_on_conn(conn, library_id, kind, item_id)
        assert item is not None
        return item
    except sqlite3.IntegrityError as exc:
        raise TaxonomyConflictError(
            f"Name '{cleaned}' already exists in {kind} for this library"
        ) from exc
    finally:
        conn.close()


def delete_taxonomy_item(
    db_path: Path,
    library_id: int,
    kind: TaxonomyKind,
    item_id: int,
) -> bool:
    table, _, _ = _spec_for(kind)
    conn = connect(db_path)
    try:
        with conn:
            exists = conn.execute(
                f"SELECT 1 FROM {table} WHERE library_id = ? AND id = ?",
                (library_id, item_id),
            ).fetchone()
            if exists is None:
                return False
            affected = _affected_video_ids(conn, library_id, kind, item_id)
            conn.execute(
                f"DELETE FROM {table} WHERE library_id = ? AND id = ?",
                (library_id, item_id),
            )
            for video_id in affected:
                sync_video_fts(conn, library_id, video_id)
            return True
    finally:
        conn.close()


def prune_unused_taxonomy(
    db_path: Path,
    library_id: int,
    kind: TaxonomyKind | None = None,
) -> PruneUnusedResult:
    if kind is not None:
        _spec_for(kind)
        target_kinds: tuple[TaxonomyKind, ...] = (kind,)
    else:
        target_kinds = ("tags", "people", "channels", "categories")

    counts: dict[TaxonomyKind, int] = {
        "tags": 0,
        "people": 0,
        "channels": 0,
        "categories": 0,
    }
    conn = connect(db_path)
    try:
        with conn:
            for target_kind in target_kinds:
                table, join_table, fk_col = _spec_for(target_kind)
                if join_table is not None:
                    cursor = conn.execute(
                        f"""
                        DELETE FROM {table}
                        WHERE library_id = ?
                          AND NOT EXISTS (
                              SELECT 1
                              FROM {join_table} j
                              WHERE j.library_id = {table}.library_id
                                AND j.{fk_col} = {table}.id
                          )
                        """,
                        (library_id,),
                    )
                else:
                    cursor = conn.execute(
                        f"""
                        DELETE FROM {table}
                        WHERE library_id = ?
                          AND NOT EXISTS (
                              SELECT 1
                              FROM videos v
                              WHERE v.library_id = {table}.library_id
                                AND v.{fk_col} = {table}.id
                          )
                        """,
                        (library_id,),
                    )
                counts[target_kind] = max(0, int(cursor.rowcount or 0))
    finally:
        conn.close()

    return PruneUnusedResult(
        deleted_counts=counts,
        total_deleted=sum(counts.values()),
    )
