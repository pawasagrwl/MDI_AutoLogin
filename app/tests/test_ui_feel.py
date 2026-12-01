"""The app answers clicks at once (Doherty), has easy targets (Fitts) and confirms fresh data (pulse)."""
import threading
import time
from unittest.mock import MagicMock, patch

import pytest

from events import EventStore
from status import Status
from usage import Usage, UsageRow

ctk = pytest.importorskip("customtkinter")

DASH_CBS = ("on_toggle_autologin", "on_login_now", "on_refresh_data", "on_toggle_theme",
            "on_open_settings", "on_menu_action", "on_open_accounts")


def _usage(ts=None):
    return Usage(UsageRow(15360, 6000, 9360), UsageRow(15360, 0, 15360), ts or time.time())


@pytest.fixture
def root():
    from tests.conftest import make_ctk_root
    r = make_ctk_root()
    yield r
    r.destroy()


@pytest.fixture
def dash(root):
    from ui.dashboard import Dashboard
    return Dashboard(root, **{k: MagicMock() for k in DASH_CBS})


@pytest.fixture
def app(tmp_path):
    from ui.tray import TrayApp
    with patch("ui.tray.pystray.Icon"):
        return TrayApp(MagicMock(), events=EventStore(tmp_path / "events.json"))


# ---- Doherty: respond within 400 ms ----

def test_pausing_does_not_wait_for_the_worker_thread(app):
    w = MagicMock(running=True)
    w.join.side_effect = lambda *_a, **_k: time.sleep(2)
    app.worker = w
    t0 = time.monotonic()
    app.toggle_autologin()
    assert time.monotonic() - t0 < 0.4
    assert app.autologin_on is False
    w.stop.assert_called_once()


def test_login_now_shows_busy_and_ignores_second_click(app):
    gate = threading.Event()
    calls = []

    def slow_login():
        calls.append(1)
        gate.wait(5)

    app._manual_login = slow_login
    app.dashboard = MagicMock()
    app.dashboard.winfo_exists.return_value = True
    app.login_now()
    app.login_now()  # double click
    app._drain_queue()
    app.dashboard.set_login_busy.assert_called_with(True)
    gate.set()
    for _ in range(50):
        if not app._login_busy:
            break
        time.sleep(0.02)
    app._drain_queue()
    assert calls == [1]
    app.dashboard.set_login_busy.assert_called_with(False)


def test_dashboard_login_busy_state(dash):
    dash.set_login_busy(True)
    assert dash.login_btn.cget("text") == "Logging in…" and dash.login_btn.cget("state") == "disabled"
    dash.set_login_busy(False)
    assert dash.login_btn.cget("text") == "Log in now" and dash.login_btn.cget("state") == "normal"


def test_refresh_says_refreshing_at_once(app):
    app.dashboard = MagicMock()
    app.dashboard.winfo_exists.return_value = True
    app.refresh_data_now()
    app._drain_queue()
    app.dashboard.show_refreshing.assert_called_once()


def test_dashboard_show_refreshing(dash):
    dash.show_refreshing()
    assert dash.data_when.cget("text") == "Refreshing…"


# ---- Fitts: targets big enough to hit ----

def test_small_buttons_are_at_least_28px(dash, root):
    from accounts import Account
    from ui.accounts_window import AccountsWindow
    for b in (dash.refresh_btn,):
        assert b.cget("width") >= 28 and b.cget("height") >= 28
    w = AccountsWindow(root, on_refresh=MagicMock(), on_add=MagicMock(), on_remove=MagicMock(), on_import=MagicMock())
    w.show_accounts([Account("A", "a"), Account("B", "b")], active="a")
    for b in (w.refresh_btn, w.cards["b"].remove_btn):
        assert b.cget("width") >= 28 and b.cget("height") >= 28


# ---- Pulse: new numbers flash their tile once ----

def _pump(root, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        root.update()
        time.sleep(0.02)


def test_new_data_pulses_tiles_then_settles(dash, root):
    from ui.motion import PULSE_MS
    dash.show_usage(_usage(), unavailable=False)
    assert dash.down_tile.cget("border_width") == 2 and dash.up_tile.cget("border_width") == 2
    _pump(root, PULSE_MS / 1000 + 0.3)
    assert dash.down_tile.cget("border_width") == 0


def test_same_data_again_does_not_pulse(dash, root):
    from ui.motion import PULSE_MS
    u = _usage()
    dash.show_usage(u, unavailable=False)
    _pump(root, PULSE_MS / 1000 + 0.3)
    dash.show_usage(u, unavailable=False)  # periodic re-render, nothing new
    assert dash.down_tile.cget("border_width") == 0


def test_account_card_pulses_on_fresh_numbers_only(root):
    from accounts import Account
    from ui.accounts_window import AccountsWindow
    w = AccountsWindow(root, on_refresh=MagicMock(), on_add=MagicMock(), on_remove=MagicMock(), on_import=MagicMock())
    w.show_accounts([Account("A", "a")], active="a")
    w.show_card("a", None, "checking")
    assert w.cards["a"].frame.cget("border_width") == 0
    w.show_card("a", _usage(), "ok")
    assert w.cards["a"].frame.cget("border_width") == 2
