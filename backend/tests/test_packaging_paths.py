"""Tests for PyInstaller frozen-app path resolution and launcher CLI parsing."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app.core import config
from app.main import _resolve_frontend_dist
import launcher


def test_dev_mode_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    monkeypatch.delenv("LANGHAR_DATA_DIR", raising=False)
    monkeypatch.delenv("LANGHAR_DB_PATH", raising=False)
    monkeypatch.delenv("META_DB_PATH", raising=False)
    monkeypatch.delenv("LANGHAR_FRONTEND_DIST", raising=False)

    assert config.is_frozen() is False
    assert config.bundle_dir() == Path(__file__).resolve().parents[1]
    assert config.data_dir() == config.bundle_dir() / "data"
    assert config.db_path() == config.bundle_dir() / "data" / "langhar.db"
    assert _resolve_frontend_dist() == (
        Path(__file__).resolve().parents[2] / "frontend" / "dist" / "frontend" / "browser"
    )


def test_frozen_mode_windows_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    meipass = tmp_path / "_MEIPASS"
    local_app_data = tmp_path / "LocalAppData"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(meipass), raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(local_app_data))
    monkeypatch.delenv("LANGHAR_DATA_DIR", raising=False)
    monkeypatch.delenv("LANGHAR_DB_PATH", raising=False)
    monkeypatch.delenv("META_DB_PATH", raising=False)
    monkeypatch.delenv("LANGHAR_FRONTEND_DIST", raising=False)

    assert config.is_frozen() is True
    assert config.bundle_dir() == meipass
    assert config.data_dir() == local_app_data / "Langhar"
    assert config.db_path() == local_app_data / "Langhar" / "langhar.db"
    assert _resolve_frontend_dist() == meipass / "frontend_dist"


def test_langhar_data_dir_override(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    custom = tmp_path / "custom-data"
    monkeypatch.setenv("LANGHAR_DATA_DIR", str(custom))
    monkeypatch.delenv("LANGHAR_DB_PATH", raising=False)
    monkeypatch.delenv("META_DB_PATH", raising=False)

    assert config.data_dir() == custom
    assert config.db_path() == custom / "langhar.db"


def test_launcher_parse_args() -> None:
    args = launcher.parse_args(["--host", "0.0.0.0", "--port", "9090", "--no-browser"])
    assert args.host == "0.0.0.0"
    assert args.port == 9090
    assert args.no_browser is True
    assert args.browser is False

    browser_args = launcher.parse_args(["--browser"])
    assert browser_args.browser is True


def test_configure_webview_enables_downloads() -> None:
    class DummyWebview:
        settings = {"ALLOW_DOWNLOADS": False}

    launcher._configure_webview(DummyWebview)
    assert DummyWebview.settings["ALLOW_DOWNLOADS"] is True


def test_run_with_webview_starts_window_and_stops_server(monkeypatch: pytest.MonkeyPatch) -> None:
    import types

    calls: list[tuple[str, object]] = []

    fake_webview = types.SimpleNamespace(
        settings={"ALLOW_DOWNLOADS": False},
        create_window=lambda title, url, min_size=None: calls.append(("create_window", (title, url, min_size))),
        start=lambda **kwargs: calls.append(("start", kwargs)),
    )
    monkeypatch.setitem(sys.modules, "webview", fake_webview)
    monkeypatch.setattr(launcher, "_wait_for_server", lambda server, host, port: True)

    class DummyServer:
        should_exit = False

        def run(self) -> None:
            calls.append(("server_run", None))

    server = DummyServer()
    launcher._run_with_webview(server, "127.0.0.1", 8000)

    assert fake_webview.settings["ALLOW_DOWNLOADS"] is True
    assert server.should_exit is True
    assert ("create_window", ("Langhar", "http://127.0.0.1:8000/", (1024, 700))) in calls
    assert any(name == "start" for name, _ in calls)
