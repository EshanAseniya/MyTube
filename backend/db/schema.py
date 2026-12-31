from __future__ import annotations

import os
import shutil
import sqlite3
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from backend.config import get_backups_dir, get_db_path

SCHEMA_VERSION = 8
MAX_MIGRATION_BACKUPS = 5


class DatabaseTooNewError(RuntimeError):
    """Raised when opening a database whose schema version exceeds SCHEMA_VERSION."""

    def __init__(self, db_version: int, supported_version: int) -> None:
        self.db_version = db_version
        self.supported_version = supported_version
        super().__init__(
            f"Database schema version {db_version} is newer than supported version "
            f"{supported_version}. Please upgrade MyTube before opening this database."
        )


@dataclass(frozen=True)
class Migration:
    from_version: int
    to_version: int
    name: str
    apply: Callable[[sqlite3.Connection], None]
    disable_foreign_keys: bool = False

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


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {
        str(row["name"])
        for row in conn.execute(f"PRAGMA table_info({table});").fetchall()
    }


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?;",
            (table,),
        ).fetchone()
        is not None
    )


def _migrate_v1_to_v2(conn: sqlite3.Connection) -> None:
    cols = _table_columns(conn, "videos")
    if "thumb_version" not in cols:
        conn.execute(
            "ALTER TABLE videos ADD COLUMN thumb_version INTEGER NOT NULL DEFAULT 1;"
        )


def _migrate_v2_to_v3(conn: sqlite3.Connection) -> None:
    cols = _table_columns(conn, "videos")
    if "preview_version" not in cols:
        conn.execute(
            "ALTER TABLE videos ADD COLUMN preview_version INTEGER NOT NULL DEFAULT 1;"
        )


def _migrate_v3_to_v4(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS app_settings (
            key TEXT PRIMARY KEY,
            value_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )


def _migrate_v4_to_v5(conn: sqlite3.Connection) -> None:
    lib_cols = _table_columns(conn, "libraries")
    if "view_mode" not in lib_cols:
        conn.execute(
            "ALTER TABLE libraries ADD COLUMN view_mode TEXT NOT NULL DEFAULT 'flat';"
        )
    vid_cols = _table_columns(conn, "videos")
    if "sort_order" not in vid_cols:
        conn.execute("ALTER TABLE videos ADD COLUMN sort_order INTEGER;")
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


def _migrate_v5_to_v6(conn: sqlite3.Connection) -> None:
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
    vid_cols = _table_columns(conn, "videos")
    if "category_id" in vid_cols and _table_exists(conn, "categories"):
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


def _migrate_v6_to_v7(conn: sqlite3.Connection) -> None:
    lib_cols = _table_columns(conn, "libraries")
    if "sort_order" not in lib_cols:
        conn.execute("ALTER TABLE libraries ADD COLUMN sort_order INTEGER;")


def _migrate_v7_to_v8(conn: sqlite3.Connection) -> None:
    lib_cols = _table_columns(conn, "libraries")
    if "auto_seed_channel" not in lib_cols:
        conn.execute(
            "ALTER TABLE libraries ADD COLUMN auto_seed_channel INTEGER NOT NULL DEFAULT 0;"
        )
    if "auto_seed_category" not in lib_cols:
        conn.execute(
            "ALTER TABLE libraries ADD COLUMN auto_seed_category INTEGER NOT NULL DEFAULT 0;"
        )


MIGRATIONS: tuple[Migration, ...] = (
    Migration(1, 2, "add_thumb_version", _migrate_v1_to_v2),
    Migration(2, 3, "add_preview_version", _migrate_v2_to_v3),
    Migration(3, 4, "add_app_settings", _migrate_v3_to_v4),
    Migration(4, 5, "add_folder_browsing", _migrate_v4_to_v5),
    Migration(5, 6, "add_video_categories", _migrate_v5_to_v6),
    Migration(6, 7, "add_library_sort_order", _migrate_v6_to_v7),
    Migration(7, 8, "add_library_auto_seed_columns", _migrate_v7_to_v8),
)


def prune_migration_backups(
    backups_dir: Path,
    *,
    max_backups: int = MAX_MIGRATION_BACKUPS,
) -> list[Path]:
    """Delete oldest migration backups beyond max_backups. Returns removed paths."""
    if max_backups < 0 or not backups_dir.is_dir():
        return []
    candidates = [
        p for p in backups_dir.glob("mytube-v*.db") if p.is_file() and not p.is_symlink()
    ]
    candidates.sort(
        key=lambda p: (p.stat().st_mtime_ns, p.name),
        reverse=True,
    )
    removed: list[Path] = []
    for stale in candidates[max_backups:]:
        try:
            stale.unlink()
            removed.append(stale)
        except OSError:
            continue
    return removed


def create_pre_migration_backup(
    src_conn: sqlite3.Connection,
    old_version: int,
    backups_dir: Path,
    *,
    max_backups: int = MAX_MIGRATION_BACKUPS,
) -> Path:
    """Create an atomic WAL-safe SQLite backup and prune backups beyond max_backups."""
    backups_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    backup_path = backups_dir / f"mytube-v{old_version}-{timestamp}.db"
    tmp_path = backups_dir / f".mytube-v{old_version}-{timestamp}.{uuid.uuid4().hex[:8]}.tmp"

    dst_conn = sqlite3.connect(str(tmp_path))
    try:
        src_conn.backup(dst_conn)
    except Exception:
        dst_conn.close()
        tmp_path.unlink(missing_ok=True)
        raise
    else:
        dst_conn.close()

    os.replace(tmp_path, backup_path)
    prune_migration_backups(backups_dir, max_backups=max_backups)
    return backup_path


def _restore_backup(db_path: Path, backup_path: Path) -> None:
    """Atomically restore db_path from backup_path, removing stale WAL/SHM sidecars."""
    for suffix in ("-wal", "-shm"):
        Path(f"{db_path}{suffix}").unlink(missing_ok=True)
    tmp_restore = db_path.parent / f".{db_path.name}.restore.{uuid.uuid4().hex[:8]}.tmp"
    try:
        shutil.copy2(backup_path, tmp_restore)
        os.replace(tmp_restore, db_path)
    except Exception:
        tmp_restore.unlink(missing_ok=True)
        raise


def _resolve_migration_chain(
    current_version: int,
    target_version: int,
    migrations: Sequence[Migration],
) -> list[Migration]:
    by_from: dict[int, Migration] = {}
    for mig in migrations:
        if mig.from_version in by_from:
            raise ValueError(
                f"Duplicate migration registered for version {mig.from_version}"
            )
        if mig.to_version <= mig.from_version:
            raise ValueError(
                f"Migration {mig.name!r} must advance version "
                f"({mig.from_version} -> {mig.to_version})"
            )
        by_from[mig.from_version] = mig

    chain: list[Migration] = []
    ver = current_version
    while ver < target_version:
        step = by_from.get(ver)
        if step is None:
            raise RuntimeError(
                f"No migration path from schema version {ver} to {target_version}"
            )
        chain.append(step)
        ver = step.to_version
    if ver != target_version:
        raise RuntimeError(
            f"Migration chain overshot target version {target_version} (landed on {ver})"
        )
    return chain


def _read_existing_user_version(db_path: Path) -> int | None:
    if not db_path.is_file():
        return None
    try:
        if db_path.stat().st_size == 0:
            return 0
    except OSError:
        return None
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute("PRAGMA user_version;").fetchone()
        return int(row[0]) if row is not None else 0
    finally:
        conn.close()


def _resolve_backups_dir(db_path: Path, backups_dir: Path | None) -> Path:
    if backups_dir is not None:
        return backups_dir
    try:
        if db_path.resolve() == get_db_path().resolve():
            return get_backups_dir()
    except OSError:
        pass
    return db_path.parent / "backups"


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


def init_connection(
    conn: sqlite3.Connection,
    *,
    migrations: Sequence[Migration] | None = None,
    target_version: int | None = None,
) -> None:
    conn.execute("PRAGMA foreign_keys = ON;")
    resolved_target = SCHEMA_VERSION if target_version is None else target_version
    version = int(conn.execute("PRAGMA user_version;").fetchone()[0])

    if version > resolved_target:
        raise DatabaseTooNewError(version, resolved_target)

    if version == 0:
        conn.executescript(SCHEMA_SQL)
        conn.execute(f"PRAGMA user_version = {resolved_target};")
        conn.commit()
        return

    if version == resolved_target:
        return

    active_migrations = MIGRATIONS if migrations is None else migrations
    chain = _resolve_migration_chain(version, resolved_target, active_migrations)

    prev_isolation = conn.isolation_level
    if conn.in_transaction:
        conn.commit()
    conn.isolation_level = None
    try:
        for step in chain:
            if step.disable_foreign_keys:
                conn.execute("PRAGMA foreign_keys = OFF;")
            conn.execute("BEGIN IMMEDIATE;")
            try:
                step.apply(conn)
                if step.disable_foreign_keys:
                    violations = conn.execute("PRAGMA foreign_key_check;").fetchall()
                    if violations:
                        raise sqlite3.IntegrityError(
                            f"Foreign key violation after migration {step.name!r}: "
                            f"{tuple(violations[0])}"
                        )
                conn.execute(f"PRAGMA user_version = {step.to_version};")
                conn.execute("COMMIT;")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK;")
                raise
            finally:
                if step.disable_foreign_keys:
                    conn.execute("PRAGMA foreign_keys = ON;")
    finally:
        conn.isolation_level = prev_isolation
        conn.execute("PRAGMA foreign_keys = ON;")


def init_db(
    db_path: Path,
    *,
    backups_dir: Path | None = None,
    migrations: Sequence[Migration] | None = None,
    target_version: int | None = None,
    max_backups: int = MAX_MIGRATION_BACKUPS,
) -> None:
    resolved_target = SCHEMA_VERSION if target_version is None else target_version
    existing_version = _read_existing_user_version(db_path)
    if existing_version is not None and existing_version > resolved_target:
        raise DatabaseTooNewError(existing_version, resolved_target)

    conn = connect(db_path)
    backup_path: Path | None = None
    closed = False
    try:
        version = int(conn.execute("PRAGMA user_version;").fetchone()[0])
        if version > resolved_target:
            raise DatabaseTooNewError(version, resolved_target)
        if 0 < version < resolved_target and existing_version is not None and existing_version > 0:
            resolved_backups = _resolve_backups_dir(db_path, backups_dir)
            backup_path = create_pre_migration_backup(
                conn,
                version,
                resolved_backups,
                max_backups=max_backups,
            )
        init_connection(
            conn,
            migrations=migrations,
            target_version=resolved_target,
        )
    except Exception:
        conn.close()
        closed = True
        if backup_path is not None and backup_path.is_file():
            _restore_backup(db_path, backup_path)
        raise
    finally:
        if not closed:
            conn.close()
