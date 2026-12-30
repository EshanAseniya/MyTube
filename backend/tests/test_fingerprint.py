from __future__ import annotations

from pathlib import Path

from backend.media.fingerprint import CHUNK_SIZE, compute_fingerprint


def test_fingerprint_small_and_medium_files(tmp_path: Path) -> None:
    small = tmp_path / "small.mp4"
    small.write_bytes(b"hello world")
    stat_before = small.stat()
    fp1 = compute_fingerprint(small)
    fp2 = compute_fingerprint(small)
    assert fp1 == fp2
    assert len(fp1) == 64
    assert small.stat().st_mtime_ns == stat_before.st_mtime_ns
    assert small.stat().st_size == stat_before.st_size

    medium = tmp_path / "medium.mp4"
    medium.write_bytes(b"A" * (CHUNK_SIZE + 500))
    fp_med = compute_fingerprint(medium)
    assert fp_med != fp1


def test_fingerprint_uses_size_head_and_tail_only(tmp_path: Path) -> None:
    head = b"H" * CHUNK_SIZE
    middle_1 = b"1" * 10000
    middle_2 = b"2" * 10000
    tail = b"T" * CHUNK_SIZE

    file_a = tmp_path / "a.mkv"
    file_b = tmp_path / "b.mkv"
    file_c = tmp_path / "c.mkv"
    file_d = tmp_path / "d.mkv"
    file_e = tmp_path / "e.mkv"

    file_a.write_bytes(head + middle_1 + tail)
    file_b.write_bytes(head + middle_2 + tail)  # middle differs only
    file_c.write_bytes(b"X" + head[1:] + middle_1 + tail)  # head differs
    file_d.write_bytes(head + middle_1 + tail[:-1] + b"Z")  # tail differs
    file_e.write_bytes(head + middle_1 + b"!" + tail)  # size differs

    fp_a = compute_fingerprint(file_a)
    assert fp_a == compute_fingerprint(file_b)
    assert fp_a != compute_fingerprint(file_c)
    assert fp_a != compute_fingerprint(file_d)
    assert fp_a != compute_fingerprint(file_e)
