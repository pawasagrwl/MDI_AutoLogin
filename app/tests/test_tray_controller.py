"""Tests for the tray controller: scheduling, tray icon/menu, queue safety, actions."""
import tkinter as tk
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

import config
from events import EventStore
from ui import tray
from ui.tray import TRAY_MENU_LABELS, TrayApp, build_tray_icon, usage_due
from usage import UsageError


def _ts(d, h, m):
    return datetime(2026, 12, d, h, m).timestamp()


def test_usage_due_cases():
    now = _ts(1, 12, 0)
    assert usage_due(None, now, online_on_mdi=True) is True
    assert usage_due(now - 899, now, online_on_mdi=True) is False
    assert usage_due(now - 900, now, online_on_mdi=True) is True
    assert usage_due(None, now, online_on_mdi=False) is False
    assert usage_due(now - 5000, now, online_on_mdi=False) is False


def test_usage_due_after_midnight():
    assert usage_due(_ts(1, 23, 59), _ts(2, 0, 1), online_on_mdi=True) is True


def test_build_tray_icon_tint_differs_per_level():
    imgs = {lvl: build_tray_icon(lvl).tobytes() for lvl in ("green", "amber", "red", "grey")}
    assert len(set(imgs.values())) == 4


@pytest.fixture
def app(tmp_path):
    with patch("ui.tray.pystray.Icon"):
        a = TrayApp(MagicMock(), events=EventStore(tmp_path / "events.json"))
    return a


def test_menu_has_four_items(app):
    assert len(TRAY_MENU_LABELS) == 4
    assert len(app._build_menu().items) == 4


def test_drain_queue_after_dashboard_closed_is_noop(app):
    def boom():
        raise tk.TclError('invalid command name ".!dashboard"')

    ran = []
    app._post(boom)
    app._post(lambda: ran.append(1))
    app._drain_queue()  # must not raise, and must keep going
    assert ran == [1]


def test_usage_refresh_failure_posts_unavailable(app, temp_config_dir, mock_keyring):
    cfg = config.load_config()
    cfg["username"] = "u"
    config.save_config(cfg)
    mock_keyring[(config.SERVICE_NAME, "u")] = "pw"
    app.dashboard = MagicMock()
    with patch("ui.tray.fetch_usage", side_effect=UsageError("Account page not reachable (Timeout)")):
        app._refresh_usage_once()
    app._drain_queue()
    app.dashboard.show_usage.assert_called_with(None, unavailable=True)


def test_pause_and_resume_add_events(app):
    app.worker = MagicMock(running=True)
    app.stop_worker = MagicMock(side_effect=lambda *a: setattr(app, "worker", None))
    app.toggle_autologin()
    assert app.events.recent()[0].text == "Auto-login paused"
    assert app.events.recent()[0].kind == "warn"
    app.start_worker = MagicMock()
    app.toggle_autologin()
    app.start_worker.assert_called_once()
    assert app.events.recent()[0].text == "Auto-login resumed"


def test_theme_toggle_persists_dark_mode(app, temp_config_dir):
    cfg = config.load_config()
    cfg["dark_mode"] = False
    config.save_config(cfg)
    with patch("ui.tray.set_dark_mode") as sdm:
        app.toggle_theme()
    assert config.load_config()["dark_mode"] is True
    sdm.assert_called_with(True)


def test_first_run_opens_settings_before_dashboard(app):
    order = []
    no_creds = {"first_run": True, "username": "", "minimize_on_start": True, "dark_mode": True}
    with_creds = dict(no_creds, first_run=False, username="u")
    cfgs = iter([no_creds, with_creds, with_creds, with_creds])
    app.open_dashboard = MagicMock(side_effect=lambda *a: order.append("dashboard"))
    app.start_worker = MagicMock()
    with patch("ui.tray.load_config", side_effect=lambda: next(cfgs)), \
         patch("ui.tray.get_password", return_value="pw"), \
         patch("ui.tray.SettingsWindow", side_effect=lambda *a, **k: order.append(("settings", k.get("first_run")))), \
         patch("ui.tray.set_dark_mode"), \
         patch("ui.tray.threading.Thread"):
        app.run()
    assert order == [("settings", True), "dashboard"]
