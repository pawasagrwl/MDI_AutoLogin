"""Regression tests for the final-review findings on the dashboard redesign."""
import time
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest

import config
from events import EventStore
from status import Status, derive_status
from usage import Usage, UsageRow, page_message


# ---- 1. Account-page fetch only on the MDI network (password must not leave campus) ----

@pytest.fixture
def app(tmp_path):
    from ui.tray import TrayApp
    with patch("ui.tray.pystray.Icon"):
        return TrayApp(MagicMock(), events=EventStore(tmp_path / "events.json"))


def test_usage_fetch_skipped_off_mdi(app, temp_config_dir, mock_keyring):
    cfg = config.load_config()
    cfg["username"] = "u"
    config.save_config(cfg)
    mock_keyring[(config.SERVICE_NAME, "u")] = "pw"
    with patch("ui.tray.target_network_available", return_value=False), \
         patch("ui.tray.fetch_usage") as fetch:
        app._refresh_usage_once()
    fetch.assert_not_called()


# ---- 2. Repeated retries merge instead of flooding the activity list ----

def test_consecutive_identical_events_merge(tmp_path):
    st = EventStore(tmp_path / "e.json")
    st.add("ok", "Logged in", login=True, ts=1.0)
    for i in range(50):
        st.add("error", "Wrong password", login=True, ts=10.0 + i)
    recent = st.recent(10)
    assert [e.text for e in recent] == ["Wrong password", "Logged in"]
    assert recent[0].count == 50 and recent[0].ts == 59.0
    assert EventStore(tmp_path / "e.json").recent(1)[0].count == 50


def test_today_counts_sum_merged_counts(tmp_path):
    st = EventStore(tmp_path / "e.json")
    now = time.time()
    st.add("error", "Wrong password", login=True, ts=now - 30)
    st.add("error", "Wrong password", login=True, ts=now - 20)
    st.add("ok", "Logged in", login=True, ts=now - 10)
    assert st.today_counts(now=now) == (1, 2)


def test_network_error_retry_is_not_a_failed_login(temp_config_dir, sample_config, mock_keyring, tmp_path):
    from ui.worker import AutoLoginWorker
    store = EventStore(tmp_path / "e.json")
    with patch("ui.worker.load_config", return_value=sample_config), \
         patch("ui.worker.get_password", return_value="pw"), \
         patch("ui.worker.get_event_bus"):
        w = AutoLoginWorker(MagicMock(), events=store)

    def post(*_a, **_k):
        w.stop_event.set()
        return {"ok": False, "reason_code": "network_error"}

    with patch("ui.worker.check_network_status", return_value=(False, True)), \
         patch("ui.worker.target_network_available", return_value=True), \
         patch("ui.worker.login_with_diagnostics", side_effect=post):
        w.run()
    assert store.recent()[0].login is False
    assert store.today_counts() == (0, 0)


def test_dashboard_shows_repeat_count():
    ctk = pytest.importorskip("customtkinter")
    from tests.conftest import make_ctk_root
    from events import Event
    from ui.dashboard import Dashboard
    root = make_ctk_root()
    try:
        d = Dashboard(root, **{k: MagicMock() for k in ("on_toggle_autologin", "on_login_now", "on_refresh_data",
                                                         "on_toggle_theme", "on_open_settings", "on_menu_action")})
        d.show_activity([Event(ts=time.time(), kind="error", text="Wrong password", login=True, count=12)],
                        last_login=None, today=(0, 12))
        assert d.activity_rows[0].cget("text").endswith("Wrong password ×12")
    finally:
        root.destroy()


# ---- 3. Tray menu reflects the real auto-login state ----

def test_toggle_refreshes_tray_menu(app):
    app.worker = MagicMock(running=True)
    app.stop_worker = MagicMock(side_effect=lambda *a: setattr(app, "worker", None))
    app.icon.update_menu.reset_mock()
    app.toggle_autologin()
    app.icon.update_menu.assert_called()


def test_start_worker_refreshes_tray_menu(app):
    with patch("ui.tray.AutoLoginWorker") as W:
        W.return_value.running = True
        app.icon.update_menu.reset_mock()
        app.start_worker()
    app.icon.update_menu.assert_called()


# ---- 4. Content fits the starting width (window itself is resizable) ----

def test_dashboard_logical_width_is_compact():
    pytest.importorskip("customtkinter")
    from tests.conftest import make_ctk_root
    from ui.dashboard import Dashboard
    root = make_ctk_root()
    try:
        d = Dashboard(root, **{k: MagicMock() for k in ("on_toggle_autologin", "on_login_now", "on_refresh_data",
                                                         "on_toggle_theme", "on_open_settings", "on_menu_action")})
        d.show_status(Status("green", "Online"), "MDI", "x" * 40, autologin_on=True)
        d.update_idletasks()
        from ui.dashboard import WIDTH
        assert d.winfo_reqwidth() / d._get_window_scaling() <= WIDTH
    finally:
        root.destroy()


# ---- 5. Yesterday's data is never shown as today's ----

def test_dashboard_treats_yesterdays_usage_as_missing():
    pytest.importorskip("customtkinter")
    from tests.conftest import make_ctk_root
    from ui.dashboard import Dashboard
    root = make_ctk_root()
    try:
        d = Dashboard(root, **{k: MagicMock() for k in ("on_toggle_autologin", "on_login_now", "on_refresh_data",
                                                         "on_toggle_theme", "on_open_settings", "on_menu_action")})
        yesterday = (datetime.now() - timedelta(days=1)).timestamp()
        d.show_usage(Usage(UsageRow(15360, 100, 15260), None, yesterday), unavailable=False)
        assert d.down_value.cget("text") == "–"
        assert "today" in d.data_when.cget("text").lower()
    finally:
        root.destroy()


def test_day_change_rerenders_everything(app):
    app._render_all = MagicMock()
    app._last_day = (datetime.now() - timedelta(days=1)).date()
    app._check_day_change()
    app._drain_queue()
    app._render_all.assert_called_once()


# ---- 6. Password redacted before the message is shortened ----

def test_page_message_redacts_before_truncating():
    secret = "hunter2-very-secret"
    page = "x " * 75 + "bad password " + secret + " end"
    msg = page_message(page, redact=secret)
    for i in range(4, len(secret) + 1):
        assert secret[:i] not in msg


# ---- 7. Paused on the captive portal is not "Logging in…" ----

def test_paused_on_captive_is_not_logging_in():
    assert derive_status(False, True, None, autologin_on=False) == Status("amber", "Not logged in")
    assert derive_status(False, True, None, autologin_on=True) == Status("amber", "Logging in…")
    assert derive_status(True, True, None, autologin_on=False) == Status("green", "Online")


def test_merge_never_crosses_midnight_or_long_gaps(tmp_path):
    st = EventStore(tmp_path / "e.json")
    st.add("ok", "Logged in", login=True, ts=datetime(2026, 12, 1, 23, 59).timestamp())
    st.add("ok", "Logged in", login=True, ts=datetime(2026, 12, 2, 0, 1).timestamp())
    st.add("ok", "Logged in", login=True, ts=datetime(2026, 12, 2, 9, 0).timestamp())
    assert [e.count for e in st.recent(5)] == [1, 1, 1]
