from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import APP_NAME, BIN_DIR


def test_health_with_empty_bin_dir(tmp_path: Path) -> None:
    app = create_app(bin_dir=tmp_path, db_path=tmp_path / "test.db")
    client = TestClient(app)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["app_name"] == APP_NAME
    assert data["status"] == "ok"
    for name in ("ffmpeg", "ffprobe", "mpv"):
        assert data["binaries"][name]["available"] is False
        assert data["binaries"][name]["path"] is None


def test_health_with_populated_bin_dir(tmp_path: Path) -> None:
    (tmp_path / "ffmpeg.exe").write_bytes(b"stub")
    (tmp_path / "ffprobe.exe").write_bytes(b"stub")
    mpv_dir = tmp_path / "mpv"
    mpv_dir.mkdir()
    (mpv_dir / "mpv.exe").write_bytes(b"stub")

    app = create_app(bin_dir=tmp_path, db_path=tmp_path / "test.db")
    client = TestClient(app)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["binaries"]["ffmpeg"]["available"] is True
    assert data["binaries"]["ffprobe"]["available"] is True
    assert data["binaries"]["mpv"]["available"] is True
    assert data["binaries"]["mpv"]["path"] == str(mpv_dir / "mpv.exe")


def test_health_mpv_fallback_path(tmp_path: Path) -> None:
    (tmp_path / "mpv.exe").write_bytes(b"stub")
    app = create_app(bin_dir=tmp_path, db_path=tmp_path / "test.db")
    client = TestClient(app)
    data = client.get("/api/health").json()
    assert data["binaries"]["mpv"]["available"] is True
    assert data["binaries"]["mpv"]["path"] == str(tmp_path / "mpv.exe")
    assert data["binaries"]["ffmpeg"]["available"] is False


def test_health_real_bin_dir_matches_disk(tmp_path: Path) -> None:
    app = create_app(bin_dir=BIN_DIR, db_path=tmp_path / "test.db")
    client = TestClient(app)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["binaries"]["ffmpeg"]["available"] is (BIN_DIR / "ffmpeg.exe").is_file()
    assert data["binaries"]["ffprobe"]["available"] is (BIN_DIR / "ffprobe.exe").is_file()
    expected_mpv = (BIN_DIR / "mpv" / "mpv.exe").is_file() or (BIN_DIR / "mpv.exe").is_file()
    assert data["binaries"]["mpv"]["available"] is expected_mpv
