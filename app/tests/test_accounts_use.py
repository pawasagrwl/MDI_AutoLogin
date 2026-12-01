"""Use button on Accounts cards."""
from unittest.mock import MagicMock

import pytest

from accounts import Account

ctk = pytest.importorskip("customtkinter")


@pytest.fixture
def win():
    from tests.conftest import make_ctk_root
    from ui.accounts_window import AccountsWindow
    root = make_ctk_root()
    cb = {k: MagicMock(return_value=None) for k in ("on_refresh", "on_add", "on_remove", "on_import", "on_use")}
    w = AccountsWindow(root, **cb)
    w.show_accounts([Account("Main", "a"), Account("Test", "b"), Account("Two", "c")], active="a")
    w.cb = cb
    yield w
    root.destroy()


def shown(btn):
    return bool(btn.winfo_manager())


def test_use_hidden_on_laptop_account(win):
    win.show_laptop_user("b")
    assert not shown(win.cards["b"].use_btn)
    assert shown(win.cards["a"].use_btn) and shown(win.cards["c"].use_btn)


def test_unknown_laptop_hides_use_on_active(win):
    win.show_laptop_user(None)
    assert not shown(win.cards["a"].use_btn)
    assert shown(win.cards["b"].use_btn)


def test_use_click_calls_controller(win):
    win.show_laptop_user("a")
    win.cards["c"].use_btn.invoke()
    win.cb["on_use"].assert_called_once_with("c")


def test_switching_disables_all_and_labels_card(win):
    win.show_laptop_user("a")
    win.show_switching("b")
    assert all(c.use_btn.cget("state") == "disabled" for c in win.cards.values())
    assert win.cards["b"].state_label.cget("text") == "Switching…"
    assert win.header_label.cget("text") == "Switching to Test…"
    win.show_switching(None)
    assert win.cards["c"].use_btn.cget("state") == "normal"
    assert win.cards["b"].state_label.cget("text") == ""


def test_rebuild_keeps_switching_state(win):
    win.show_laptop_user("a")
    win.show_switching("b")
    win.show_accounts([Account("Main", "a"), Account("Test", "b")], active="b")
    assert win.cards["a"].use_btn.cget("state") == "disabled"


def test_use_buttons_are_easy_to_hit(win):
    b = win.cards["b"].use_btn
    assert b.cget("height") >= 28
