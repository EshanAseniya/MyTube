from __future__ import annotations

import os
import stat
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

from backend.db.videos_repo import CacheReferenceSnapshot, DeletedVideoCacheRef

_FILE_ATTRIBUTE_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)


@dataclass(frozen=True)
class OrphanCacheStats:
    orphan_file_count: int
    orphan_library_dir_count: int
    reclaimable_bytes: int
    skipped_active_libraries: tuple[int, ...] = ()


@dataclass(frozen=True)
class OrphanCacheCleanupResult:
    deleted_file_count: int
    deleted_dir_count: int
    freed_bytes: int
    skipped_locked_count: int
    skipped_active_libraries: tuple[int, ...] = ()


@dataclass(frozen=True)
class _OrphanScanPlan:
    orphan_files: list[tuple[Path, int]]
    orphan_dirs: list[Path]
    orphan_library_dir_count: int
    skipped_active_libraries: tuple[int, ...]


def _is_link_or_reparse(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode):
            return True
        attrs = getattr(st, "st_file_attributes", 0)
        return bool(attrs & _FILE_ATTRIBUTE_REPARSE_POINT)
    except OSError:
        return True


def _is_strictly_inside(target: Path, root: Path) -> bool:
    try:
        resolved_root = root.resolve()
        resolved_target = target.resolve(strict=False)
        return resolved_target != resolved_root and resolved_target.is_relative_to(
            resolved_root
        )
    except (OSError, ValueError):
        return False


def _is_numeric_library_dir_name(name: str) -> bool:
    if not name or not name.isascii() or not name.isdigit():
        return False
    val = int(name)
    return val > 0 and str(val) == name


def _normalize_rel_key(rel_posix: str) -> str:
    cleaned = rel_posix.replace("\\", "/").lstrip("/")
    return cleaned.lower() if os.name == "nt" else cleaned


def _safe_unlink(path: Path, root: Path) -> bool:
    if _is_link_or_reparse(path):
        return False
    if not _is_strictly_inside(path, root):
        return False
    try:
        if path.is_file():
            path.unlink()
            return True
    except OSError:
        return False
    return False


def _safe_rmdir(path: Path, root: Path) -> bool:
    if _is_link_or_reparse(path):
        return False
    if not _is_strictly_inside(path, root):
        return False
    try:
        if path.is_dir():
            path.rmdir()
            return True
    except OSError:
        return False
    return False


def _safe_remove_tree(target: Path, root: Path) -> None:
    if _is_link_or_reparse(target) or not _is_strictly_inside(target, root):
        return
    if not target.is_dir():
        return
    for dirpath, dirnames, filenames in os.walk(
        target, topdown=False, followlinks=False
    ):
        cur_dir = Path(dirpath)
        if _is_link_or_reparse(cur_dir) or not _is_strictly_inside(cur_dir, root):
            continue
        for filename in filenames:
            _safe_unlink(cur_dir / filename, root)
        for dirname in dirnames:
            sub = cur_dir / dirname
            if not _is_link_or_reparse(sub):
                _safe_rmdir(sub, root)
    _safe_rmdir(target, root)


def remove_library_cache_dir(cache_dir: Path, library_id: int) -> None:
    """Safely remove .cache/<library_id>/ strictly bounded inside cache_dir.

    Tolerates transient Windows PermissionError/OSError locks without raising.
    """
    if not isinstance(library_id, int) or library_id <= 0:
        return
    if not cache_dir.exists():
        return
    cache_root = cache_dir.resolve()
    target = cache_root / str(library_id)
    if _is_link_or_reparse(target) or not _is_strictly_inside(target, cache_root):
        return
    if not target.is_dir():
        return
    _safe_remove_tree(target, cache_root)


def _is_video_sibling_artifact(filename: str, video_id: int) -> bool:
    prefix = f"{video_id}."
    if not filename.startswith(prefix):
        return False
    suffix = filename[len(prefix) :].lower()
    if suffix in {"jpg", "jpeg", "png", "webp", "mp4", "webm", "tmp", "part"}:
        return True
    if suffix.startswith("tmp.") or suffix.endswith(".tmp") or suffix.endswith(".part"):
        return True
    return False


def remove_video_cache_files(
    cache_dir: Path,
    library_id: int,
    ref: DeletedVideoCacheRef,
) -> None:
    """Remove cached thumbnail, previews, candidate frames, and temp files for a video."""
    if not isinstance(library_id, int) or library_id <= 0:
        return
    if not cache_dir.exists():
        return
    cache_root = cache_dir.resolve()
    lib_dir = cache_root / str(library_id)

    for rel in (ref.thumb_path, ref.preview_path):
        if not rel:
            continue
        candidate = cache_root / rel
        if _is_strictly_inside(candidate, cache_root):
            _safe_unlink(candidate, cache_root)

    if _is_link_or_reparse(lib_dir) or not _is_strictly_inside(lib_dir, cache_root):
        return

    for sub_name in ("thumbs", "previews"):
        sub_dir = lib_dir / sub_name
        if (
            not sub_dir.is_dir()
            or _is_link_or_reparse(sub_dir)
            or not _is_strictly_inside(sub_dir, cache_root)
        ):
            continue
        try:
            with os.scandir(sub_dir) as entries:
                for entry in entries:
                    if not _is_video_sibling_artifact(entry.name, ref.video_id):
                        continue
                    entry_path = sub_dir / entry.name
                    if entry.is_file(follow_symlinks=False):
                        _safe_unlink(entry_path, cache_root)
        except OSError:
            pass

    candidates_dir = lib_dir / "thumbs" / "candidates" / str(ref.video_id)
    if (
        candidates_dir.is_dir()
        and not _is_link_or_reparse(candidates_dir)
        and _is_strictly_inside(candidates_dir, cache_root)
    ):
        _safe_remove_tree(candidates_dir, cache_root)


def _scan_orphaned_cache(
    cache_dir: Path,
    snapshot: CacheReferenceSnapshot,
    active_library_ids: Collection[int],
) -> _OrphanScanPlan:
    if not cache_dir.exists() or _is_link_or_reparse(cache_dir):
        return _OrphanScanPlan(
            orphan_files=[],
            orphan_dirs=[],
            orphan_library_dir_count=0,
            skipped_active_libraries=(),
        )

    cache_root = cache_dir.resolve()
    active_set = {int(lid) for lid in active_library_ids}

    orphan_files: list[tuple[Path, int]] = []
    orphan_dirs: list[Path] = []
    orphan_library_dir_count = 0
    skipped_active: list[int] = []

    try:
        entries = sorted(os.scandir(cache_root), key=lambda e: e.name)
    except OSError:
        return _OrphanScanPlan(
            orphan_files=[],
            orphan_dirs=[],
            orphan_library_dir_count=0,
            skipped_active_libraries=(),
        )

    for entry in entries:
        if not _is_numeric_library_dir_name(entry.name):
            continue
        entry_path = cache_root / entry.name
        if _is_link_or_reparse(entry_path):
            continue
        try:
            if not entry.is_dir(follow_symlinks=False):
                continue
        except OSError:
            continue
        if not _is_strictly_inside(entry_path, cache_root):
            continue

        lid = int(entry.name)
        if lid in active_set:
            skipped_active.append(lid)
            continue

        if lid not in snapshot.library_ids:
            orphan_library_dir_count += 1
            for dirpath, dirnames, filenames in os.walk(
                entry_path, topdown=False, followlinks=False
            ):
                cur_dir = Path(dirpath)
                if _is_link_or_reparse(cur_dir) or not _is_strictly_inside(
                    cur_dir, cache_root
                ):
                    dirnames[:] = []
                    continue
                for filename in filenames:
                    file_path = cur_dir / filename
                    if _is_link_or_reparse(file_path) or not _is_strictly_inside(
                        file_path, entry_path
                    ):
                        continue
                    try:
                        st = os.lstat(file_path)
                        if stat.S_ISREG(st.st_mode):
                            orphan_files.append((file_path, int(st.st_size)))
                    except OSError:
                        continue
                orphan_dirs.append(cur_dir)
        else:
            referenced = snapshot.refs_by_library.get(lid, frozenset())
            for dirpath, dirnames, filenames in os.walk(
                entry_path, topdown=False, followlinks=False
            ):
                cur_dir = Path(dirpath)
                if _is_link_or_reparse(cur_dir) or not _is_strictly_inside(
                    cur_dir, cache_root
                ):
                    dirnames[:] = []
                    continue
                for filename in filenames:
                    file_path = cur_dir / filename
                    if _is_link_or_reparse(file_path) or not _is_strictly_inside(
                        file_path, entry_path
                    ):
                        continue
                    try:
                        rel_posix = file_path.relative_to(cache_root).as_posix()
                    except ValueError:
                        continue
                    if _normalize_rel_key(rel_posix) in referenced:
                        continue
                    try:
                        st = os.lstat(file_path)
                        if stat.S_ISREG(st.st_mode):
                            orphan_files.append((file_path, int(st.st_size)))
                    except OSError:
                        continue

    return _OrphanScanPlan(
        orphan_files=orphan_files,
        orphan_dirs=orphan_dirs,
        orphan_library_dir_count=orphan_library_dir_count,
        skipped_active_libraries=tuple(sorted(skipped_active)),
    )


def scan_orphaned_cache(
    cache_dir: Path,
    snapshot: CacheReferenceSnapshot,
    active_library_ids: Collection[int] = (),
) -> OrphanCacheStats:
    """Inspect .cache/<library_id>/ against SQLite references without deleting anything."""
    plan = _scan_orphaned_cache(cache_dir, snapshot, active_library_ids)
    reclaimable_bytes = sum(size for _, size in plan.orphan_files)
    return OrphanCacheStats(
        orphan_file_count=len(plan.orphan_files),
        orphan_library_dir_count=plan.orphan_library_dir_count,
        reclaimable_bytes=reclaimable_bytes,
        skipped_active_libraries=plan.skipped_active_libraries,
    )


def cleanup_orphaned_cache(
    cache_dir: Path,
    snapshot: CacheReferenceSnapshot,
    active_library_ids: Collection[int] = (),
) -> OrphanCacheCleanupResult:
    """Delete DB-verified orphaned files and empty orphaned directories inside cache_dir."""
    if not cache_dir.exists() or _is_link_or_reparse(cache_dir):
        return OrphanCacheCleanupResult(
            deleted_file_count=0,
            deleted_dir_count=0,
            freed_bytes=0,
            skipped_locked_count=0,
            skipped_active_libraries=(),
        )

    cache_root = cache_dir.resolve()
    plan = _scan_orphaned_cache(cache_root, snapshot, active_library_ids)

    deleted_file_count = 0
    freed_bytes = 0
    skipped_locked_count = 0
    deleted_dir_count = 0

    for file_path, file_size in plan.orphan_files:
        if _is_link_or_reparse(file_path) or not _is_strictly_inside(
            file_path, cache_root
        ):
            continue
        try:
            file_path.unlink()
            deleted_file_count += 1
            freed_bytes += file_size
        except FileNotFoundError:
            continue
        except OSError:
            skipped_locked_count += 1

    # Remove empty orphaned library dirs (plan.orphan_dirs is already bottom-up)
    for dir_path in plan.orphan_dirs:
        if _is_link_or_reparse(dir_path) or not _is_strictly_inside(
            dir_path, cache_root
        ):
            continue
        try:
            if dir_path.is_dir():
                dir_path.rmdir()
                deleted_dir_count += 1
        except FileNotFoundError:
            continue
        except OSError:
            # May be non-empty due to a locked file inside or transient lock.
            if dir_path.exists():
                try:
                    if not any(os.scandir(dir_path)):
                        skipped_locked_count += 1
                except OSError:
                    skipped_locked_count += 1

    # Prune empty subdirs left inside active (non-skipped) library cache dirs
    active_set = set(plan.skipped_active_libraries)
    for lid in snapshot.library_ids:
        if lid in active_set:
            continue
        lib_dir = cache_root / str(lid)
        if (
            not lib_dir.exists()
            or _is_link_or_reparse(lib_dir)
            or not lib_dir.is_dir()
            or not _is_strictly_inside(lib_dir, cache_root)
        ):
            continue
        for dirpath, _dirnames, _filenames in os.walk(
            lib_dir, topdown=False, followlinks=False
        ):
            cur_dir = Path(dirpath)
            if cur_dir == lib_dir:
                continue
            if _is_link_or_reparse(cur_dir) or not _is_strictly_inside(
                cur_dir, lib_dir
            ):
                continue
            try:
                if not any(os.scandir(cur_dir)):
                    cur_dir.rmdir()
                    deleted_dir_count += 1
            except OSError:
                continue

    return OrphanCacheCleanupResult(
        deleted_file_count=deleted_file_count,
        deleted_dir_count=deleted_dir_count,
        freed_bytes=freed_bytes,
        skipped_locked_count=skipped_locked_count,
        skipped_active_libraries=plan.skipped_active_libraries,
    )
