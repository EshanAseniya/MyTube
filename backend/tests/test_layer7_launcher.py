from __future__ import annotations

import json
import logging
import re
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from uvicorn.config import LOGGING_CONFIG
from uvicorn.logging import AccessFormatter, DefaultFormatter

from backend.app import create_app
from backend.config import APP_NAME, ROOT_DIR
from backend.server import build_log_config
from scripts import launcher


def test_shutdown_endpoint_calls_callback(tmp_path: Path) -> None:
    called: list[bool] = []
    app = create_app(
        bin_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        db_path=tmp_path / "test.db",
        shutdown_callback=lambda: called.append(True),
    )
    client = TestClient(app)
    resp = client.post("/api/shutdown", json={})
    assert resp.status_code == 200
    assert resp.json() == {"app_name": APP_NAME, "status": "shutting_down"}
    assert called == [True]


def test_shutdown_endpoint_rejects_non_loopback(tmp_path: Path) -> None:
    called: list[bool] = []
    app = create_app(
        bin_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        db_path=tmp_path / "test.db",
        shutdown_callback=lambda: called.append(True),
    )
    client = TestClient(app, client=("192.168.1.50", 54321))
    resp = client.post("/api/shutdown", json={})
    assert resp.status_code == 403
    assert called == []


def test_favicon_served_from_dist(tmp_path: Path) -> None:
    public_dir = ROOT_DIR / "frontend" / "public"
    assert (public_dir / "favicon.svg").is_file()
    assert (public_dir / "favicon.ico").is_file()

    app = create_app(
        bin_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        dist_dir=public_dir,
        db_path=tmp_path / "test.db",
    )
    client = TestClient(app)
    assert client.get("/favicon.svg").status_code == 200
    ico_resp = client.get("/favicon.ico")
    assert ico_resp.status_code == 200
    assert ico_resp.content[:4] == b"\x00\x00\x01\x00"


def test_resolve_venv_python(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        launcher.resolve_venv_python(tmp_path)

    py_path = tmp_path / ".venv" / "Scripts" / "python.exe"
    py_path.parent.mkdir(parents=True)
    py_path.write_bytes(b"stub")
    assert launcher.resolve_venv_python(tmp_path) == py_path


def test_find_app_browser_order_and_fallback(tmp_path: Path) -> None:
    found = launcher.find_app_browser(
        which_fn=lambda name: r"C:\Edge\msedge.exe" if name == "msedge.exe" else None,
        env={},
    )
    assert found == r"C:\Edge\msedge.exe"

    chrome_rel = Path("Google") / "Chrome" / "Application" / "chrome.exe"
    chrome_full = tmp_path / chrome_rel
    chrome_full.parent.mkdir(parents=True)
    chrome_full.write_bytes(b"stub")
    assert (
        launcher.find_app_browser(which_fn=lambda _n: None, env={"PROGRAMFILES": str(tmp_path)})
        == str(chrome_full)
    )
    assert launcher.find_app_browser(which_fn=lambda _n: None, env={}) is None


def test_open_ui_app_mode_and_browser_fallback() -> None:
    calls: list[list[str]] = []
    mode = launcher.open_ui(
        "http://127.0.0.1:8765",
        browser_path=r"C:\Edge\msedge.exe",
        popen_fn=lambda cmd, **_kw: calls.append(cmd),
        webbrowser_open=lambda _url: pytest.fail("Should not fall back"),
    )
    assert mode == "app"
    assert calls == [[r"C:\Edge\msedge.exe", "--app=http://127.0.0.1:8765"]]

    opened: list[str] = []
    mode2 = launcher.open_ui(
        "http://127.0.0.1:8765",
        browser_path=None,
        resolve_browser=lambda: None,
        webbrowser_open=lambda url: opened.append(url),
    )
    assert mode2 == "browser"
    assert opened == ["http://127.0.0.1:8765"]

    sized_calls: list[list[str]] = []
    mode3 = launcher.open_ui(
        "http://127.0.0.1:8765",
        browser_path=r"C:\Edge\msedge.exe",
        window_size=(1440, 900),
        screen_bounds=(1920, 1040),
        popen_fn=lambda cmd, **_kw: sized_calls.append(cmd),
        webbrowser_open=lambda _url: pytest.fail("Should not fall back"),
    )
    assert mode3 == "app"
    assert sized_calls == [
        [
            r"C:\Edge\msedge.exe",
            "--app=http://127.0.0.1:8765",
            "--window-size=1440,900",
        ]
    ]


def test_clamp_window_size_min_max_and_screen_bounds() -> None:
    assert launcher.clamp_window_size(1280, 800, screen_bounds=(1920, 1040)) == (
        1280,
        800,
    )
    assert launcher.clamp_window_size(400, 200, screen_bounds=(1920, 1040)) == (
        760,
        480,
    )
    assert launcher.clamp_window_size(3840, 2160, screen_bounds=(1920, 1040)) == (
        1920,
        1040,
    )
    assert launcher.clamp_window_size(1200, 800, screen_bounds=(640, 400)) == (
        640,
        400,
    )
    assert launcher.clamp_window_size(99999, 99999, screen_bounds=None) == (
        7680,
        4320,
    )


def test_fetch_app_window_size_enabled_disabled_and_fallback() -> None:
    class _JsonResp:
        def __init__(self, body: dict[str, object]) -> None:
            self.status = 200
            self._raw = json.dumps(body).encode("utf-8")

        def __enter__(self) -> _JsonResp:
            return self

        def __exit__(self, *_a: object) -> None:
            return None

        def read(self) -> bytes:
            return self._raw

    with patch(
        "urllib.request.urlopen",
        return_value=_JsonResp(
            {
                "settings": {
                    "app.remember_window_size": True,
                    "app.window_width": 1360,
                    "app.window_height": 840,
                }
            }
        ),
    ):
        assert launcher.fetch_app_window_size("127.0.0.1", 8765) == (1360, 840)

    with patch(
        "urllib.request.urlopen",
        return_value=_JsonResp(
            {
                "settings": {
                    "app.remember_window_size": False,
                    "app.window_width": 1360,
                    "app.window_height": 840,
                }
            }
        ),
    ):
        assert launcher.fetch_app_window_size("127.0.0.1", 8765) is None

    with patch("urllib.request.urlopen", side_effect=OSError("timeout")):
        assert launcher.fetch_app_window_size("127.0.0.1", 8765) == (1280, 800)


def test_launch_passes_clamped_window_size_to_default_open_ui(tmp_path: Path) -> None:
    calls: list[list[str]] = []
    with (
        patch.object(launcher, "find_app_browser", return_value=r"C:\Edge\msedge.exe"),
        patch.object(launcher.subprocess, "Popen", side_effect=lambda cmd, **_kw: calls.append(cmd)),
    ):
        result = launcher.launch(
            "127.0.0.1",
            8765,
            root_dir=tmp_path,
            health_fn=lambda _h, _p: ("ok", {"app_name": APP_NAME, "status": "ok"}),
            window_size_fn=lambda _h, _p: (2400, 1400),
            screen_bounds_fn=lambda: (1920, 1040),
        )
    assert result == "reused"
    assert calls == [
        [
            r"C:\Edge\msedge.exe",
            "--app=http://127.0.0.1:8765",
            "--window-size=1920,1040",
        ]
    ]


def test_launch_reuses_existing_server_and_avoids_conflict(tmp_path: Path) -> None:
    started: list[int] = []
    opened: list[str] = []

    result = launcher.launch(
        "127.0.0.1",
        8765,
        root_dir=tmp_path,
        health_fn=lambda _h, _p: ("ok", {"app_name": APP_NAME, "status": "ok"}),
        start_fn=lambda *_a, **_kw: started.append(1),
        wait_fn=lambda *_a, **_kw: True,
        open_fn=lambda url: (opened.append(url), "app")[1],
    )
    assert result == "reused"
    assert started == []
    assert opened == ["http://127.0.0.1:8765"]

    with pytest.raises(RuntimeError, match="already in use"):
        launcher.launch(
            "127.0.0.1",
            8765,
            root_dir=tmp_path,
            health_fn=lambda _h, _p: ("port_conflict", None),
            start_fn=lambda *_a, **_kw: started.append(1),
            open_fn=lambda url: (opened.append(url), "app")[1],
        )
    assert started == []


def test_launch_starts_server_when_down(tmp_path: Path) -> None:
    events: list[str] = []

    result = launcher.launch(
        "127.0.0.1",
        8765,
        root_dir=tmp_path,
        health_fn=lambda _h, _p: ("down", None),
        start_fn=lambda *_a, **_kw: (events.append("start"), object())[1],
        wait_fn=lambda *_a, **_kw: (events.append("wait"), True)[1],
        open_fn=lambda _url: (events.append("open"), "app")[1],
    )
    assert result == "started"
    assert events == ["start", "wait", "open"]


def test_wait_for_health_handles_early_exit_and_conflict() -> None:
    class _ExitedProc:
        returncode = 2

        def poll(self) -> int:
            return 2

    with pytest.raises(RuntimeError, match="exited unexpectedly"):
        launcher.wait_for_health(
            "127.0.0.1",
            8765,
            timeout=2.0,
            process=_ExitedProc(),
            health_fn=lambda _h, _p: ("down", None),
            sleep_fn=lambda _s: None,
        )

    with pytest.raises(RuntimeError, match="Another application"):
        launcher.wait_for_health(
            "127.0.0.1",
            8765,
            timeout=2.0,
            health_fn=lambda _h, _p: ("port_conflict", None),
            sleep_fn=lambda _s: None,
        )


def test_stop_server_states() -> None:
    assert (
        launcher.stop_server(
            "127.0.0.1",
            8765,
            health_fn=lambda _h, _p: ("down", None),
            sleep_fn=lambda _s: None,
        )
        is False
    )

    with pytest.raises(RuntimeError, match="refusing to stop"):
        launcher.stop_server(
            "127.0.0.1",
            8765,
            health_fn=lambda _h, _p: ("port_conflict", None),
            sleep_fn=lambda _s: None,
        )

    states = iter([("ok", {"app_name": APP_NAME, "status": "ok"}), ("down", None)])

    class _FakeResp:
        status = 200

        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *_a: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps({"status": "shutting_down"}).encode("utf-8")

    with patch("urllib.request.urlopen", return_value=_FakeResp()) as mock_open:
        stopped = launcher.stop_server(
            "127.0.0.1",
            8765,
            health_fn=lambda _h, _p: next(states),
            sleep_fn=lambda _s: None,
        )
    assert stopped is True
    assert mock_open.call_count == 1
    req = mock_open.call_args.args[0]
    assert req.get_method() == "POST"
    assert req.full_url == "http://127.0.0.1:8765/api/shutdown"


def test_powershell_scripts_parse_and_shortcut_whatif_safe() -> None:
    shortcut_script = ROOT_DIR / "scripts" / "create_desktop_shortcut.ps1"
    stop_script = ROOT_DIR / "scripts" / "stop_mytube.ps1"
    assert shortcut_script.is_file()
    assert stop_script.is_file()

    parse_cmd = (
        "$errors = $null; "
        f"[System.Management.Automation.Language.Parser]::ParseFile('{shortcut_script}', [ref]$null, [ref]$errors) | Out-Null; "
        "if ($errors) { $errors | ForEach-Object { $_.ToString() }; exit 1 }; "
        f"[System.Management.Automation.Language.Parser]::ParseFile('{stop_script}', [ref]$null, [ref]$errors) | Out-Null; "
        "if ($errors) { $errors | ForEach-Object { $_.ToString() }; exit 1 }"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", parse_cmd],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout

    fake_shortcut = ROOT_DIR / ".pytest_temp_should_not_exist.lnk"
    whatif_proc = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(shortcut_script),
            "-ShortcutPath",
            str(fake_shortcut),
            "-WhatIf",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert whatif_proc.returncode == 0, whatif_proc.stderr or whatif_proc.stdout
    assert not fake_shortcut.exists()


def test_server_log_config_includes_timestamps() -> None:
    original_default_fmt = LOGGING_CONFIG["formatters"]["default"]["fmt"]
    original_access_fmt = LOGGING_CONFIG["formatters"]["access"]["fmt"]

    cfg = build_log_config()
    assert LOGGING_CONFIG["formatters"]["default"]["fmt"] == original_default_fmt
    assert LOGGING_CONFIG["formatters"]["access"]["fmt"] == original_access_fmt

    default_cfg = cfg["formatters"]["default"]
    default_fmt = DefaultFormatter(
        fmt=default_cfg["fmt"],
        datefmt=default_cfg["datefmt"],
        use_colors=default_cfg["use_colors"],
    )
    default_record = logging.LogRecord(
        name="uvicorn.error",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Started server process [1234]",
        args=(),
        exc_info=None,
    )
    default_line = default_fmt.format(default_record)
    assert re.match(
        r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} INFO:\s+Started server process \[1234\]$",
        default_line,
    ), default_line

    access_cfg = cfg["formatters"]["access"]
    access_fmt = AccessFormatter(
        fmt=access_cfg["fmt"],
        datefmt=access_cfg["datefmt"],
        use_colors=access_cfg["use_colors"],
    )
    access_record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='%s - "%s %s HTTP/%s" %d',
        args=("127.0.0.1:50000", "GET", "/api/health", "1.1", 200),
        exc_info=None,
    )
    access_line = access_fmt.format(access_record)
    assert re.match(
        r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} INFO:\s+127\.0\.0\.1:50000 - "GET /api/health HTTP/1\.1" 200 OK$',
        access_line,
    ), access_line
