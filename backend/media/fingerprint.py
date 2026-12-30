from __future__ import annotations

import hashlib
from pathlib import Path

CHUNK_SIZE = 65536  # 64 KiB


def compute_fingerprint(file_path: Path, chunk_size: int = CHUNK_SIZE) -> str:
    """Compute a partial SHA-256 fingerprint from file size + first/last 64 KiB.

    Strictly read-only. Never modifies the target file.
    """
    stat = file_path.stat()
    size = stat.st_size
    hasher = hashlib.sha256()
    hasher.update(f"size:{size}:".encode("ascii"))

    with file_path.open("rb") as fh:
        head = fh.read(chunk_size)
        hasher.update(b"head:")
        hasher.update(head)
        if size > chunk_size:
            tail_offset = max(0, size - chunk_size)
            fh.seek(tail_offset)
            tail = fh.read(chunk_size)
            hasher.update(b"tail:")
            hasher.update(tail)

    return hasher.hexdigest()
