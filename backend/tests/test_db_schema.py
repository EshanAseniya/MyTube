from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from backend.db.libraries_repo import create_library, delete_library
from backend.db.schema import connect, init_db


DOMAIN_TABLES_WITH_LIBRARY_ID = (
    "library_folders",
    "channels",
    "categories",
    "tags",
    "people",
    "videos",
    "video_tags",
    "video_people",
    "video_categories",
    "view_history",
    "videos_fts",
)


def test_all_tables_and_fts_exist_and_scoped_by_library_id(tmp_path: Path) -> None:
    db_path = tmp_path / "mytube.db"
    init_db(db_path)
    conn = connect(db_path)
    try:
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
            ).fetchall()
        }
        assert "libraries" in tables
        for table in DOMAIN_TABLES_WITH_LIBRARY_ID:
            assert table in tables, f"Missing table: {table}"
            cols = {
                row["name"]
                for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
            }
            assert "library_id" in cols, f"Table {table} missing library_id"
    finally:
        conn.close()


def test_cross_library_foreign_keys_are_rejected(tmp_path: Path) -> None:
    db_path = tmp_path / "mytube.db"
    init_db(db_path)
    lib_a = create_library(db_path, name="Films", folders=[r"D:\Films"])
    lib_b = create_library(db_path, name="Gaming", folders=[r"D:\Gaming"])

    conn = connect(db_path)
    try:
        now = "2026-01-01T00:00:00+00:00"
        ch_b = conn.execute(
            "INSERT INTO channels (library_id, name, created_at) VALUES (?, ?, ?)",
            (lib_b.id, "Studio B", now),
        ).lastrowid
        cat_b = conn.execute(
            "INSERT INTO categories (library_id, name, created_at) VALUES (?, ?, ?)",
            (lib_b.id, "RPG", now),
        ).lastrowid
        tag_b = conn.execute(
            "INSERT INTO tags (library_id, name, created_at) VALUES (?, ?, ?)",
            (lib_b.id, "boss-fight", now),
        ).lastrowid
        person_b = conn.execute(
            "INSERT INTO people (library_id, name, created_at) VALUES (?, ?, ?)",
            (lib_b.id, "Alex", now),
        ).lastrowid
        vid_a = conn.execute(
            """
            INSERT INTO videos (
                library_id, file_path, filename, title, added_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (lib_a.id, r"D:\Films\one.mp4", "one.mp4", "One", now, now),
        ).lastrowid
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO videos (
                    library_id, file_path, filename, title, channel_id, added_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (lib_a.id, r"D:\Films\two.mp4", "two.mp4", "Two", ch_b, now, now),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO videos (
                    library_id, file_path, filename, title, category_id, added_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (lib_a.id, r"D:\Films\three.mp4", "three.mp4", "Three", cat_b, now, now),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO video_categories (library_id, video_id, category_id) VALUES (?, ?, ?)",
                (lib_a.id, vid_a, cat_b),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO video_tags (library_id, video_id, tag_id) VALUES (?, ?, ?)",
                (lib_a.id, vid_a, tag_b),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO video_people (library_id, video_id, person_id) VALUES (?, ?, ?)",
                (lib_a.id, vid_a, person_b),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO view_history (library_id, video_id, started_at)
                VALUES (?, ?, ?)
                """,
                (lib_b.id, vid_a, now),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO videos (
                    library_id, folder_id, file_path, filename, title, added_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (lib_a.id, lib_b.folders[0].id, r"D:\Films\four.mp4", "four.mp4", "Four", now, now),
            )
    finally:
        conn.close()


def test_fts5_scoping_and_library_cascade_delete(tmp_path: Path) -> None:
    db_path = tmp_path / "mytube.db"
    init_db(db_path)
    lib_a = create_library(db_path, name="Films", folders=[r"D:\Films"])
    lib_b = create_library(db_path, name="Gaming", folders=[r"D:\Gaming"])

    conn = connect(db_path)
    try:
        now = "2026-01-01T00:00:00+00:00"
        for lib, title in ((lib_a, "Cosmic Adventure"), (lib_b, "Cosmic Speedrun")):
            vid = conn.execute(
                """
                INSERT INTO videos (library_id, file_path, filename, title, added_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (lib.id, rf"D:\{lib.name}\cosmic.mp4", "cosmic.mp4", title, now, now),
            ).lastrowid
            conn.execute(
                """
                INSERT INTO videos_fts (
                    video_id, library_id, title, filename, tags_text, people_text, channel_name, category_name
                ) VALUES (?, ?, ?, ?, '', '', '', '')
                """,
                (vid, lib.id, title, "cosmic.mp4"),
            )
            conn.execute(
                "INSERT INTO tags (library_id, name, created_at) VALUES (?, ?, ?)",
                (lib.id, "favorite", now),
            )
        conn.commit()

        rows_a = conn.execute(
            "SELECT title FROM videos_fts WHERE library_id = ? AND videos_fts MATCH ?",
            (lib_a.id, "cosmic"),
        ).fetchall()
        assert [r["title"] for r in rows_a] == ["Cosmic Adventure"]
    finally:
        conn.close()

    assert delete_library(db_path, lib_a.id) is True

    conn = connect(db_path)
    try:
        assert conn.execute(
            "SELECT COUNT(*) FROM videos WHERE library_id = ?", (lib_a.id,)
        ).fetchone()[0] == 0
        assert conn.execute(
            "SELECT COUNT(*) FROM videos_fts WHERE library_id = ?", (lib_a.id,)
        ).fetchone()[0] == 0
        assert conn.execute(
            "SELECT COUNT(*) FROM tags WHERE library_id = ?", (lib_a.id,)
        ).fetchone()[0] == 0
        assert conn.execute(
            "SELECT COUNT(*) FROM library_folders WHERE library_id = ?", (lib_a.id,)
        ).fetchone()[0] == 0

        assert conn.execute(
            "SELECT COUNT(*) FROM videos WHERE library_id = ?", (lib_b.id,)
        ).fetchone()[0] == 1
        assert conn.execute(
            "SELECT COUNT(*) FROM videos_fts WHERE library_id = ?", (lib_b.id,)
        ).fetchone()[0] == 1
        assert conn.execute(
            "SELECT COUNT(*) FROM tags WHERE library_id = ?", (lib_b.id,)
        ).fetchone()[0] == 1
    finally:
        conn.close()
