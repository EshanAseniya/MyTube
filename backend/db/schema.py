from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_VERSION = 8

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS libraries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    auto_seed_channel INTEGER NOT NULL DEFAULT 0,
    auto_seed_category INTEGER NOT NULL DEFAULT 0,
    view_mode TEXT NOT NULL DEFAULT 'flat',
    sort_order INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS library_folders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    library_id INTEGER NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(library_id, path),
    UNIQUE(id, library_id)
);

CREATE TABLE IF NOT EXISTS channels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    library_id INTEGER NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
    name TEXT NOT NULL COLLATE NOCASE,
    created_at TEXT NOT NULL,
    UNIQUE(library_id, name),
    UNIQUE(id, library_id)
);

CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    library_id INTEGER NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
    name TEXT NOT NULL COLLATE NOCASE,
    created_at TEXT NOT NULL,
    UNIQUE(library_id, name),
    UNIQUE(id, library_id)
);

CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    library_id INTEGER NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
    name TEXT NOT NULL COLLATE NOCASE,
    created_at TEXT NOT NULL,
    UNIQUE(library_id, name),
    UNIQUE(id, library_id)
);

CREATE TABLE IF NOT EXISTS people (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    library_id INTEGER NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
    name TEXT NOT NULL COLLATE NOCASE,
    created_at TEXT NOT NULL,
    UNIQUE(library_id, name),
    UNIQUE(id, library_id)
);

CREATE TABLE IF NOT EXISTS videos (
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
    watch_status TEXT NOT NULL DEFAULT 'unwatched'
        CHECK (watch_status IN ('unwatched', 'in_progress', 'watched')),
    last_watched_at TEXT,
    is_missing INTEGER NOT NULL DEFAULT 0,
    added_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(library_id, file_path),
    UNIQUE(id, library_id),
    FOREIGN KEY (folder_id, library_id)
        REFERENCES library_folders(id, library_id),
    FOREIGN KEY (channel_id, library_id)
        REFERENCES channels(id, library_id),
    FOREIGN KEY (category_id, library_id)
        REFERENCES categories(id, library_id)
);

CREATE TABLE IF NOT EXISTS video_tags (
    library_id INTEGER NOT NULL,
    video_id INTEGER NOT NULL,
    tag_id INTEGER NOT NULL,
    PRIMARY KEY (library_id, video_id, tag_id),
    FOREIGN KEY (video_id, library_id)
        REFERENCES videos(id, library_id) ON DELETE CASCADE,
    FOREIGN KEY (tag_id, library_id)
        REFERENCES tags(id, library_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS video_people (
    library_id INTEGER NOT NULL,
    video_id INTEGER NOT NULL,
    person_id INTEGER NOT NULL,
    PRIMARY KEY (library_id, video_id, person_id),
    FOREIGN KEY (video_id, library_id)
        REFERENCES videos(id, library_id) ON DELETE CASCADE,
    FOREIGN KEY (person_id, library_id)
        REFERENCES people(id, library_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS video_categories (
    library_id INTEGER NOT NULL,
    video_id INTEGER NOT NULL,
    category_id INTEGER NOT NULL,
    PRIMARY KEY (library_id, video_id, category_id),
    FOREIGN KEY (video_id, library_id)
        REFERENCES videos(id, library_id) ON DELETE CASCADE,
    FOREIGN KEY (category_id, library_id)
        REFERENCES categories(id, library_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS view_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    library_id INTEGER NOT NULL,
    video_id INTEGER NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    position_seconds REAL NOT NULL DEFAULT 0,
    duration_seconds REAL,
    FOREIGN KEY (video_id, library_id)
        REFERENCES videos(id, library_id) ON DELETE CASCADE
);

CREATE VIRTUAL TABLE IF NOT EXISTS videos_fts USING fts5(
    video_id UNINDEXED,
    library_id UNINDEXED,
    title,
    filename,
    tags_text,
    people_text,
    channel_name,
    category_name
);

CREATE TRIGGER IF NOT EXISTS trg_videos_fts_delete
AFTER DELETE ON videos
BEGIN
    DELETE FROM videos_fts
    WHERE library_id = OLD.library_id AND video_id = OLD.id;
END;

CREATE TRIGGER IF NOT EXISTS trg_library_folders_before_delete
BEFORE DELETE ON library_folders
BEGIN
    UPDATE videos
    SET folder_id = NULL
    WHERE library_id = OLD.library_id AND folder_id = OLD.id;
END;

CREATE TRIGGER IF NOT EXISTS trg_channels_before_delete
BEFORE DELETE ON channels
BEGIN
    UPDATE videos
    SET channel_id = NULL
    WHERE library_id = OLD.library_id AND channel_id = OLD.id;
END;

CREATE TRIGGER IF NOT EXISTS trg_categories_before_delete
BEFORE DELETE ON categories
BEGIN
    UPDATE videos
    SET category_id = NULL
    WHERE library_id = OLD.library_id AND category_id = OLD.id;
END;

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS folder_metadata (
    library_id INTEGER NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
    root_folder_id INTEGER NOT NULL,
    relative_path TEXT NOT NULL COLLATE NOCASE,
    display_name TEXT,
    sort_order INTEGER,
    cover_video_id INTEGER,
    node_type TEXT NOT NULL DEFAULT 'folder',
    extra_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (library_id, root_folder_id, relative_path),
    FOREIGN KEY (root_folder_id, library_id)
        REFERENCES library_folders(id, library_id) ON DELETE CASCADE,
    FOREIGN KEY (cover_video_id, library_id)
        REFERENCES videos(id, library_id)
);

CREATE TRIGGER IF NOT EXISTS trg_videos_before_delete_folder_cover
BEFORE DELETE ON videos
BEGIN
    UPDATE folder_metadata
    SET cover_video_id = NULL
    WHERE library_id = OLD.library_id AND cover_video_id = OLD.id;
END;

CREATE INDEX IF NOT EXISTS idx_library_folders_library
    ON library_folders(library_id);
CREATE INDEX IF NOT EXISTS idx_channels_library
    ON channels(library_id);
CREATE INDEX IF NOT EXISTS idx_categories_library
    ON categories(library_id);
CREATE INDEX IF NOT EXISTS idx_tags_library
    ON tags(library_id);
CREATE INDEX IF NOT EXISTS idx_people_library
    ON people(library_id);
CREATE INDEX IF NOT EXISTS idx_videos_library_fingerprint
    ON videos(library_id, fingerprint);
CREATE INDEX IF NOT EXISTS idx_videos_library_status
    ON videos(library_id, watch_status);
CREATE INDEX IF NOT EXISTS idx_videos_library_last_watched
    ON videos(library_id, last_watched_at);
CREATE INDEX IF NOT EXISTS idx_videos_library_added
    ON videos(library_id, added_at);
CREATE INDEX IF NOT EXISTS idx_video_tags_library_tag
    ON video_tags(library_id, tag_id);
CREATE INDEX IF NOT EXISTS idx_video_people_library_person
    ON video_people(library_id, person_id);
CREATE INDEX IF NOT EXISTS idx_video_categories_library_category
    ON video_categories(library_id, category_id);
CREATE INDEX IF NOT EXISTS idx_view_history_library_started
    ON view_history(library_id, started_at);
CREATE INDEX IF NOT EXISTS idx_folder_metadata_library_root
    ON folder_metadata(library_id, root_folder_id);
"""


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


def init_connection(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA foreign_keys = ON;")
    version = conn.execute("PRAGMA user_version;").fetchone()[0]
    if version == 0:
        conn.executescript(SCHEMA_SQL)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION};")
        conn.commit()
    elif version < SCHEMA_VERSION:
        lib_cols = {
            str(row["name"])
            for row in conn.execute("PRAGMA table_info(libraries);").fetchall()
        }
        if "auto_seed_channel" not in lib_cols:
            conn.execute(
                "ALTER TABLE libraries ADD COLUMN auto_seed_channel INTEGER NOT NULL DEFAULT 0;"
            )
        if "auto_seed_category" not in lib_cols:
            conn.execute(
                "ALTER TABLE libraries ADD COLUMN auto_seed_category INTEGER NOT NULL DEFAULT 0;"
            )
        if "view_mode" not in lib_cols:
            conn.execute(
                "ALTER TABLE libraries ADD COLUMN view_mode TEXT NOT NULL DEFAULT 'flat';"
            )
        if "sort_order" not in lib_cols:
            conn.execute(
                "ALTER TABLE libraries ADD COLUMN sort_order INTEGER;"
            )
        cols = {
            str(row["name"])
            for row in conn.execute("PRAGMA table_info(videos);").fetchall()
        }
        if "thumb_version" not in cols:
            conn.execute(
                "ALTER TABLE videos ADD COLUMN thumb_version INTEGER NOT NULL DEFAULT 1;"
            )
        if "preview_version" not in cols:
            conn.execute(
                "ALTER TABLE videos ADD COLUMN preview_version INTEGER NOT NULL DEFAULT 1;"
            )
        if "sort_order" not in cols:
            conn.execute(
                "ALTER TABLE videos ADD COLUMN sort_order INTEGER;"
            )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS folder_metadata (
                library_id INTEGER NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
                root_folder_id INTEGER NOT NULL,
                relative_path TEXT NOT NULL COLLATE NOCASE,
                display_name TEXT,
                sort_order INTEGER,
                cover_video_id INTEGER,
                node_type TEXT NOT NULL DEFAULT 'folder',
                extra_json TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (library_id, root_folder_id, relative_path),
                FOREIGN KEY (root_folder_id, library_id)
                    REFERENCES library_folders(id, library_id) ON DELETE CASCADE,
                FOREIGN KEY (cover_video_id, library_id)
                    REFERENCES videos(id, library_id)
            );
            """
        )
        conn.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_videos_before_delete_folder_cover
            BEFORE DELETE ON videos
            BEGIN
                UPDATE folder_metadata
                SET cover_video_id = NULL
                WHERE library_id = OLD.library_id AND cover_video_id = OLD.id;
            END;
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_folder_metadata_library_root
                ON folder_metadata(library_id, root_folder_id);
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS video_categories (
                library_id INTEGER NOT NULL,
                video_id INTEGER NOT NULL,
                category_id INTEGER NOT NULL,
                PRIMARY KEY (library_id, video_id, category_id),
                FOREIGN KEY (video_id, library_id)
                    REFERENCES videos(id, library_id) ON DELETE CASCADE,
                FOREIGN KEY (category_id, library_id)
                    REFERENCES categories(id, library_id) ON DELETE CASCADE
            );
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_video_categories_library_category
                ON video_categories(library_id, category_id);
            """
        )
        has_categories_table = (
            conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'categories';"
            ).fetchone()
            is not None
        )
        if "category_id" in cols and has_categories_table:
            conn.execute(
                """
                INSERT OR IGNORE INTO video_categories (library_id, video_id, category_id)
                SELECT library_id, id, category_id
                FROM videos
                WHERE category_id IS NOT NULL;
                """
            )
            conn.execute(
                """
                UPDATE videos
                SET category_id = NULL
                WHERE category_id IS NOT NULL;
                """
            )
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION};")
        conn.commit()


def init_db(db_path: Path) -> None:
    conn = connect(db_path)
    try:
        init_connection(conn)
    finally:
        conn.close()
