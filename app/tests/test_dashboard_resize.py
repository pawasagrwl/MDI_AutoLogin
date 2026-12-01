"""The dashboard can be resized, and status changes never resize it on their own."""
from unittest.mock import MagicMock

import pytest

from events import Event
from status import Status

ctk = pytest.importorskip("customtkinter")

CALLBACKS = ("on_toggle_autologin", "on_login_now", "on_refresh_data",
             "on_toggle_theme", "on_open_settings", "on_menu_action")


@pytest.fixture
def dash():
    from tests.conftest import make_ctk_root
    from ui.dashboard import Dashboard
    root = make_ctk_root()
    d = Dashboard(root, **{k: MagicMock() for k in CALLBACKS})
    d.update_idletasks()
    yield d
    root.destroy()


def test_window_is_resizable(dash):
    assert dash.resizable() == (True, True)


def test_pill_width_is_the_same_on_and_paused(dash):
    dash.show_status(Status("green", "Online"), "MDI", "u", autologin_on=True)
    dash.update_idletasks()
    on = dash.pill.winfo_reqwidth()
    dash.show_status(Status("green", "Online"), "MDI", "u", autologin_on=False)
    dash.update_idletasks()
    assert dash.pill.winfo_reqwidth() == on


def test_long_status_title_does_not_widen_window(dash):
    from ui.dashboard import WIDTH
    dash.show_status(Status("red", "Too many devices logged in"), "MDI", "x" * 40, autologin_on=False)
    dash.update_idletasks()
    assert dash.winfo_reqwidth() / dash._get_window_scaling() <= WIDTH


def _shown_size(d):
    d.deiconify()
    for _ in range(5):
        d.update()
    return d.winfo_width(), d.winfo_height()


def test_window_size_does_not_follow_status_text(dash):
    """An explicit geometry stops Tk from resizing the window to fit each status text."""
    from ui.dashboard import HEIGHT, WIDTH
    s = dash._get_window_scaling()
    dash.show_status(Status("green", "Online"), "MDI", "u", autologin_on=True)
    first = _shown_size(dash)
    assert first == (round(WIDTH * s), round(HEIGHT * s))
    dash.show_status(Status("red", "Too many devices logged in"), "MDI", "u", autologin_on=False)
    assert _shown_size(dash) == first


@pytest.mark.parametrize("size", ["380x540", "320x420", "520x720"])
def test_activity_never_shows_a_half_cut_row(dash, size):
    from ui.dashboard import MAX_ROWS
    dash.show_status(Status("red", "Too many devices logged in"), "MDI", "u", autologin_on=False)
    dash.show_activity([Event(ts=1000.0 + i, kind="info", text=f"e{i}") for i in range(MAX_ROWS)],
                       last_login=None, today=(0, 0))
    dash.geometry(size)
    _shown_size(dash)
    shown = [r for r in dash.activity_rows if r.winfo_manager()]
    assert len(shown) >= 3, "even the smallest window shows a few rows"
    limit = dash._rows_frame.winfo_height()
    assert all(r.winfo_height() == r.winfo_reqheight() for r in shown)  # Tk squashes a clipped row
    assert all(r.winfo_y() + r.winfo_reqheight() <= limit for r in shown)


def test_activity_grows_and_footer_stays_pinned(dash):
    from ui.dashboard import MAX_ROWS
    assert dash.activity.pack_info()["expand"] in (1, True, "1")
    assert dash.activity.pack_info()["fill"] == "both"
    assert dash.footer.pack_info()["side"] == "bottom"
    assert MAX_ROWS >= 15  # a taller window shows more history
    evs = [Event(ts=1000.0 + i, kind="info", text=f"e{i}") for i in range(MAX_ROWS)]
    dash.show_activity(evs, last_login=None, today=(0, 0))
    assert sum(1 for r in dash.activity_rows if r.winfo_manager()) == MAX_ROWS
