from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.db.libraries_repo import create_library
from backend.db.schema import SCHEMA_VERSION, connect, init_db
from backend.db.videos_repo import insert_scanned_video


def _create_v5_db_with_legacy_categories(db_path: Path) -> tuple[int, int, int, int, int]:
    """Create a realistic v5 SQLite database with videos.category_id populated."""
    conn = connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE libraries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                auto_seed_channel INTEGER NOT NULL DEFAULT 0,
                auto_seed_category INTEGER NOT NULL DEFAULT 0,
                view_mode TEXT NOT NULL DEFAULT 'flat',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE library_folders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                library_id INTEGER NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
                path TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(library_id, path),
                UNIQUE(id, library_id)
            );
            CREATE TABLE channels (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                library_id INTEGER NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
                name TEXT NOT NULL COLLATE NOCASE,
                created_at TEXT NOT NULL,
                UNIQUE(library_id, name),
                UNIQUE(id, library_id)
            );
            CREATE TABLE categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                library_id INTEGER NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
                name TEXT NOT NULL COLLATE NOCASE,
                created_at TEXT NOT NULL,
                UNIQUE(library_id, name),
                UNIQUE(id, library_id)
            );
            CREATE TABLE tags (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                library_id INTEGER NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
                name TEXT NOT NULL COLLATE NOCASE,
                created_at TEXT NOT NULL,
                UNIQUE(library_id, name),
                UNIQUE(id, library_id)
            );
            CREATE TABLE people (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                library_id INTEGER NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
                name TEXT NOT NULL COLLATE NOCASE,
                created_at TEXT NOT NULL,
                UNIQUE(library_id, name),
                UNIQUE(id, library_id)
            );
            CREATE TABLE videos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                library_id INTEGER NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
                folder_id INTEGER,
                file_path TEXT NOT NULL,
                filename TEXT NOT NULL,
                title TEXT NOT NULL,
                fingerprint TEXT,
                file_size INTEGER NOT NULL DEFAULT 0,
                mtime REAL NOT NULL DEFAULT 0,
                duration REAL,
                width INTEGER,
                height INTEGER,
                video_codec TEXT,
                audio_codec TEXT,
                channel_id INTEGER,
                category_id INTEGER,
                thumb_path TEXT,
                thumb_version INTEGER NOT NULL DEFAULT 1,
                preview_path TEXT,
                preview_version INTEGER NOT NULL DEFAULT 1,
                preview_status TEXT NOT NULL DEFAULT 'pending',
                sort_order INTEGER,
                resume_position REAL NOT NULL DEFAULT 0,
                watch_count INTEGER NOT NULL DEFAULT 0,
                watch_status TEXT NOT NULL DEFAULT 'unwatched',
                last_watched_at TEXT,
                is_missing INTEGER NOT NULL DEFAULT 0,
                added_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(library_id, file_path),
                UNIQUE(id, library_id),
                FOREIGN KEY (folder_id, library_id) REFERENCES library_folders(id, library_id),
                FOREIGN KEY (channel_id, library_id) REFERENCES channels(id, library_id),
                FOREIGN KEY (category_id, library_id) REFERENCES categories(id, library_id)
            );
            CREATE TABLE video_tags (
                library_id INTEGER NOT NULL,
                video_id INTEGER NOT NULL,
                tag_id INTEGER NOT NULL,
                PRIMARY KEY (library_id, video_id, tag_id),
                FOREIGN KEY (video_id, library_id) REFERENCES videos(id, library_id) ON DELETE CASCADE,
                FOREIGN KEY (tag_id, library_id) REFERENCES tags(id, library_id) ON DELETE CASCADE
            );
            CREATE TABLE video_people (
                library_id INTEGER NOT NULL,
                video_id INTEGER NOT NULL,
                person_id INTEGER NOT NULL,
                PRIMARY KEY (library_id, video_id, person_id),
                FOREIGN KEY (video_id, library_id) REFERENCES videos(id, library_id) ON DELETE CASCADE,
                FOREIGN KEY (person_id, library_id) REFERENCES people(id, library_id) ON DELETE CASCADE
            );
            CREATE VIRTUAL TABLE videos_fts USING fts5(
                video_id UNINDEXED,
                library_id UNINDEXED,
                title,
                filename,
                tags_text,
                people_text,
                channel_name,
                category_name
            );
            PRAGMA user_version = 5;
            """
        )
        now = "2026-01-01T00:00:00+00:00"
        lib_id = int(
            conn.execute(
                "INSERT INTO libraries (name, created_at, updated_at) VALUES (?, ?, ?)",
                ("Legacy", now, now),
            ).lastrowid
        )
        cat_a = int(
            conn.execute(
                "INSERT INTO categories (library_id, name, created_at) VALUES (?, ?, ?)",
                (lib_id, "Action", now),
            ).lastrowid
        )
        cat_b = int(
            conn.execute(
                "INSERT INTO categories (library_id, name, created_at) VALUES (?, ?, ?)",
                (lib_id, "Drama", now),
            ).lastrowid
        )
        vid_with_cat = int(
            conn.execute(
                """
                INSERT INTO videos (library_id, file_path, filename, title, category_id, added_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (lib_id, r"D:\a.mp4", "a.mp4", "Alpha", cat_a, now, now),
            ).lastrowid
        )
        vid_without_cat = int(
            conn.execute(
                """
                INSERT INTO videos (library_id, file_path, filename, title, category_id, added_at, updated_at)
                VALUES (?, ?, ?, ?, NULL, ?, ?)
                """,
                (lib_id, r"D:\b.mp4", "b.mp4", "Beta", now, now),
            ).lastrowid
        )
        conn.commit()
        return lib_id, cat_a, cat_b, vid_with_cat, vid_without_cat
    finally:
        conn.close()


def test_v5_to_v6_migration_backfill_and_idempotency(tmp_path: Path) -> None:
    db_path = tmp_path / "mytube.db"
    lib_id, cat_a, _cat_b, vid_with_cat, vid_without_cat = _create_v5_db_with_legacy_categories(db_path)

    # First migration
    init_db(db_path)
    # Second migration (idempotency)
    init_db(db_path)

    conn = connect(db_path)
    try:
        assert conn.execute("PRAGMA user_version;").fetchone()[0] == SCHEMA_VERSION
        assert SCHEMA_VERSION >= 6

        rows = conn.execute(
            "SELECT library_id, video_id, category_id FROM video_categories ORDER BY video_id"
        ).fetchall()
        assert [(int(r["library_id"]), int(r["video_id"]), int(r["category_id"])) for r in rows] == [
            (lib_id, vid_with_cat, cat_a)
        ]

        # Legacy column cleared so there is no dual-state drift
        legacy_non_null = conn.execute(
            "SELECT COUNT(*) FROM videos WHERE category_id IS NOT NULL"
        ).fetchone()[0]
        assert legacy_non_null == 0

        # Cross-library FK rejection on video_categories
        other_lib = create_library(db_path, name="Other", folders=[r"E:\Other"])
        other_cat = int(
            conn.execute(
                "INSERT INTO categories (library_id, name, created_at) VALUES (?, 'OtherCat', '2026-01-01T00:00:00Z')",
                (other_lib.id,),
            ).lastrowid
        )
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO video_categories (library_id, video_id, category_id) VALUES (?, ?, ?)",
                (lib_id, vid_without_cat, other_cat),
            )
    finally:
        conn.close()


def test_multi_category_crud_fts_filter_and_bulk(tmp_path: Path) -> None:
    db_path = tmp_path / "mytube.db"
    cache_dir = tmp_path / ".cache"
    app = create_app(bin_dir=tmp_path / "empty_bin", cache_dir=cache_dir, db_path=db_path)
    client = TestClient(app)

    lib_a = client.post("/api/libraries", json={"name": "Films", "folders": []}).json()["id"]
    lib_b = client.post("/api/libraries", json={"name": "Games", "folders": []}).json()["id"]

    c_scifi = client.post(f"/api/libraries/{lib_a}/taxonomy/categories", json={"name": "SciFi"}).json()["id"]
    c_noir = client.post(f"/api/libraries/{lib_a}/taxonomy/categories", json={"name": "Noir"}).json()["id"]
    c_doc = client.post(f"/api/libraries/{lib_a}/taxonomy/categories", json={"name": "Docu"}).json()["id"]
    c_other = client.post(f"/api/libraries/{lib_b}/taxonomy/categories", json={"name": "RPG"}).json()["id"]
    t_fav = client.post(f"/api/libraries/{lib_a}/taxonomy/tags", json={"name": "Favorite"}).json()["id"]

    v1 = insert_scanned_video(
        db_path, library_id=lib_a, folder_id=None,
        file_path=r"D:\1.mp4", filename="1.mp4", title="Blade",
        fingerprint="1", file_size=100, mtime=1.0, duration=60.0,
        width=1920, height=1080, video_codec="h264", audio_codec="aac",
    )
    v2 = insert_scanned_video(
        db_path, library_id=lib_a, folder_id=None,
        file_path=r"D:\2.mp4", filename="2.mp4", title="Planet",
        fingerprint="2", file_size=100, mtime=2.0, duration=60.0,
        width=1920, height=1080, video_codec="h264", audio_codec="aac",
    )
    v3 = insert_scanned_video(
        db_path, library_id=lib_a, folder_id=None,
        file_path=r"D:\3.mp4", filename="3.mp4", title="Shadow",
        fingerprint="3", file_size=100, mtime=3.0, duration=60.0,
        width=1920, height=1080, video_codec="h264", audio_codec="aac",
    )

    # Reject explicit null and cross-library category_ids on PATCH
    assert client.patch(
        f"/api/libraries/{lib_a}/videos/{v1}", json={"category_ids": None}
    ).status_code == 400
    assert client.patch(
        f"/api/libraries/{lib_a}/videos/{v1}", json={"category_ids": [c_other]}
    ).status_code == 400

    # Assign multiple categories to v1, single to v2 and v3
    r1 = client.patch(
        f"/api/libraries/{lib_a}/videos/{v1}",
        json={"category_ids": [c_scifi, c_noir, c_scifi], "tag_ids": [t_fav]},
    )
    assert r1.status_code == 200
    assert [c["name"] for c in r1.json()["categories"]] == ["Noir", "SciFi"]

    client.patch(f"/api/libraries/{lib_a}/videos/{v2}", json={"category_ids": [c_doc]})
    client.patch(f"/api/libraries/{lib_a}/videos/{v3}", json={"category_ids": [c_noir]})

    # Taxonomy video_count reflects join table
    cats = {c["id"]: c["video_count"] for c in client.get(f"/api/libraries/{lib_a}/taxonomy/categories").json()}
    assert cats[c_scifi] == 1
    assert cats[c_noir] == 2
    assert cats[c_doc] == 1

    # FTS5 search matches all assigned categories
    assert [v["id"] for v in client.get(f"/api/libraries/{lib_a}/videos", params={"q": "SciFi"}).json()] == [v1]
    assert {v["id"] for v in client.get(f"/api/libraries/{lib_a}/videos", params={"q": "Noir"}).json()} == {v1, v3}

    # Multi-category filtering: AND vs OR
    assert [
        v["id"]
        for v in client.get(
            f"/api/libraries/{lib_a}/videos",
            params=[("category_ids", c_scifi), ("category_ids", c_noir), ("match_mode", "and")],
        ).json()
    ] == [v1]
    assert {
        v["id"]
        for v in client.get(
            f"/api/libraries/{lib_a}/videos",
            params=[("category_ids", c_scifi), ("category_ids", c_doc), ("match_mode", "or")],
        ).json()
    } == {v1, v2}
    # Combined with tags in AND mode
    assert [
        v["id"]
        for v in client.get(
            f"/api/libraries/{lib_a}/videos",
            params=[("category_ids", c_noir), ("tag_ids", t_fav), ("match_mode", "and")],
        ).json()
    ] == [v1]

    # Rename category -> FTS5 re-syncs
    assert client.patch(
        f"/api/libraries/{lib_a}/taxonomy/categories/{c_scifi}",
        json={"name": "Cyberpunk"},
    ).status_code == 200
    assert client.get(f"/api/libraries/{lib_a}/videos", params={"q": "SciFi"}).json() == []
    assert [v["id"] for v in client.get(f"/api/libraries/{lib_a}/videos", params={"q": "Cyberpunk"}).json()] == [v1]

    # Bulk add / remove / replace + FTS5 re-sync
    bulk_add = client.post(
        f"/api/libraries/{lib_a}/videos/bulk",
        json={"video_ids": [v2, v3], "categories": {"mode": "add", "ids": [c_scifi]}},
    )
    assert bulk_add.status_code == 200
    assert {v["id"] for v in client.get(f"/api/libraries/{lib_a}/videos", params={"q": "Cyberpunk"}).json()} == {v1, v2, v3}

    bulk_rm = client.post(
        f"/api/libraries/{lib_a}/videos/bulk",
        json={"video_ids": [v1, v3], "categories": {"mode": "remove", "ids": [c_noir]}},
    )
    assert bulk_rm.status_code == 200
    assert client.get(f"/api/libraries/{lib_a}/videos", params={"q": "Noir"}).json() == []

    # Bulk replace with empty list clears categories
    bulk_clear = client.post(
        f"/api/libraries/{lib_a}/videos/bulk",
        json={"video_ids": [v2], "categories": {"mode": "replace", "ids": []}},
    )
    assert bulk_clear.status_code == 200
    assert bulk_clear.json()["videos"][0]["categories"] == []

    # Atomic rollback on cross-library category ID in bulk
    bad_bulk = client.post(
        f"/api/libraries/{lib_a}/videos/bulk",
        json={"video_ids": [v1, v2], "categories": {"mode": "replace", "ids": [c_other]}},
    )
    assert bad_bulk.status_code == 400
    assert [c["id"] for c in client.get(f"/api/libraries/{lib_a}/videos/{v1}").json()["categories"]] == [c_scifi]

    # Delete category -> FTS5 re-syncs
    assert client.delete(f"/api/libraries/{lib_a}/taxonomy/categories/{c_scifi}").status_code == 204
    assert client.get(f"/api/libraries/{lib_a}/videos", params={"q": "Cyberpunk"}).json() == []
