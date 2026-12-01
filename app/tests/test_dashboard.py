"""Tests for the compact dashboard window (real CustomTkinter widgets, window hidden)."""
import time
from unittest.mock import MagicMock

import pytest

ctk = pytest.importorskip("customtkinter")

from events import Event
from status import Status
from ui.theme import LEVEL_COLORS
from usage import Usage, UsageRow


@pytest.fixture(scope="module")
def root():
    from tests.conftest import make_ctk_root
    r = make_ctk_root()
    yield r
    r.destroy()


@pytest.fixture
def dash(root):
    from ui.dashboard import Dashboard
    cbs = {k: MagicMock() for k in ("on_toggle_autologin", "on_login_now", "on_refresh_data",
                                     "on_toggle_theme", "on_open_settings", "on_menu_action")}
    d = Dashboard(root, **cbs)
    d.withdraw()
    d.cbs = cbs
    yield d
    if d.winfo_exists():
        d.destroy()


def test_show_status_sets_title_and_fill_color(dash):
    dash.show_status(Status("red", "Wrong password"), "MDI", "student_main", autologin_on=True)
    assert dash.status_title.cget("text").endswith("Wrong password")
    assert dash.status_bar.cget("fg_color") == LEVEL_COLORS["red"]["fill"]
    assert dash.status_sub.cget("text") == "MDI · student_main"


def test_pill_shows_paused_in_amber(dash):
    dash.show_status(Status("green", "Online"), "MDI", "u", autologin_on=False)
    assert dash.pill.cget("text").endswith("Auto-login paused")
    assert dash.pill.cget("border_color") == LEVEL_COLORS["amber"]["bar"]
    dash.show_status(Status("green", "Online"), "MDI", "u", autologin_on=True)
    assert dash.pill.cget("text").endswith("Auto-login on")


def test_pill_click_calls_toggle(dash):
    dash.pill.invoke()
    dash.cbs["on_toggle_autologin"].assert_called_once()


def test_show_usage_amber_at_49_percent(dash):
    u = Usage(download=UsageRow(15360.0, 7792.64, 7567.36), upload=UsageRow(15360.0, 968.61, 14387.2),
              fetched_at=time.time())
    dash.show_usage(u, unavailable=False)
    assert dash.down_value.cget("text") == "7.4 GB"
    assert dash.down_bar.cget("progress_color") == LEVEL_COLORS["amber"]["bar"]
    assert dash.down_of.cget("text") == "of 15.0 GB"
    assert dash.up_bar.cget("progress_color") == LEVEL_COLORS["green"]["bar"]
    assert dash.data_when.cget("text").startswith("as of ")


def test_show_usage_unavailable_shows_dashes_and_grey_header(dash):
    dash.show_usage(None, unavailable=True)
    assert dash.down_value.cget("text") == "–"
    assert dash.up_value.cget("text") == "–"
    assert dash.data_when.cget("text") == "Data unavailable"


def test_show_activity_limits_rows_newest_first(dash):
    from ui.dashboard import MAX_ROWS
    events = [Event(ts=float(1_764_560_000 + i * 60), kind="ok", text=f"e{i}") for i in range(MAX_ROWS + 4)]
    newest_first = list(reversed(events))
    dash.show_activity(newest_first, last_login=events[-1], today=(3, 1))
    shown = [r.cget("text") for r in dash.activity_rows if r.winfo_manager()]
    assert len(shown) == MAX_ROWS
    assert shown[0].endswith(f"e{MAX_ROWS + 3}")
    assert dash.today_value.cget("text") == "3 logins"
    assert dash.today_sub.cget("text") == "1 failed"


def test_last_login_tile_shows_time_and_duration(dash):
    ev = Event(ts=1_764_560_000.0, kind="ok", text="Logged in", duration_s=1.7, login=True)
    dash.show_activity([ev], last_login=ev, today=(1, 0))
    assert dash.last_sub.cget("text") == "took 1.7 s"
    dash.show_activity([], last_login=None, today=(0, 0))
    assert dash.last_value.cget("text") == "–"


def test_footer_buttons_call_callbacks(dash):
    dash.login_btn.invoke()
    dash.theme_btn.invoke()
    dash.settings_btn.invoke()
    dash.refresh_btn.invoke()
    for k in ("on_login_now", "on_toggle_theme", "on_open_settings", "on_refresh_data"):
        dash.cbs[k].assert_called_once()


def test_close_withdraws_not_destroys(dash):
    dash.deiconify()
    dash._on_close()
    assert dash.winfo_exists()
    assert dash.state() == "withdrawn"


def test_long_username_is_ellipsized(dash):
    dash.show_status(Status("green", "Online"), "MDI", "x" * 40, autologin_on=True)
    text = dash.status_sub.cget("text")
    assert len(text) <= 32 and text.endswith("…")
