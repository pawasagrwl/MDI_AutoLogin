"""Accounts window: one card per account, colored like the dashboard."""
import time
from unittest.mock import MagicMock, patch

import pytest

from accounts import Account
from ui.theme import LEVEL_COLORS
from usage import Usage, UsageRow

ctk = pytest.importorskip("customtkinter")

ACCOUNTS = [Account("Main", "a"), Account("Test 1", "b"), Account("Test 2", "c")]


@pytest.fixture
def win():
    from tests.conftest import make_ctk_root
    from ui.accounts_window import AccountsWindow
    root = make_ctk_root()
    cb = {k: MagicMock(return_value=None) for k in ("on_refresh", "on_add", "on_remove", "on_import")}
    w = AccountsWindow(root, **cb)
    w.show_accounts(ACCOUNTS, active="a")
    w.update_idletasks()
    w.cb = cb
    yield w
    root.destroy()


def _usage(remaining_mb, allotted_mb=15360):
    return Usage(UsageRow(allotted_mb, allotted_mb - remaining_mb, remaining_mb), UsageRow(15360, 100, 15260), time.time())


def test_cards_in_order_with_names(win):
    assert list(win.cards) == ["a", "b", "c"]
    assert win.cards["b"].name_label.cget("text") == "Test 1"
    assert "b" in win.cards["b"].user_label.cget("text")


def test_active_account_cannot_be_removed(win):
    assert win.cards["a"].remove_btn.cget("state") == "disabled"
    assert not win.cards["a"].remove_btn.winfo_manager()  # hidden, not just greyed out
    assert win.cards["b"].remove_btn.cget("state") == "normal"
    assert win.cards["b"].remove_btn.winfo_manager()


@pytest.mark.parametrize("remaining,level", [(12000, "green"), (5000, "amber"), (1000, "red")])
def test_card_value_and_bar_color_follow_level(win, remaining, level):
    win.show_card("b", _usage(remaining), "ok")
    card = win.cards["b"]
    assert card.down_value.cget("text") == f"{remaining / 1024:.1f} GB"
    assert card.down_bar.cget("progress_color") == LEVEL_COLORS[level]["bar"]
    assert "of 15.0 GB" in card.down_of.cget("text")
    assert card.up_value.cget("text").startswith("↑ 14.9 GB")


def test_failed_and_checking_states(win):
    win.show_card("b", None, "failed")
    assert win.cards["b"].state_label.cget("text") == "Sign-in failed"
    win.show_card("c", None, "checking")
    assert win.cards["c"].state_label.cget("text") == "Checking…"
    win.show_card("c", _usage(9000), "ok")
    assert win.cards["c"].state_label.cget("text") == ""


def test_failed_keeps_last_numbers(win):
    win.show_card("b", _usage(9000), "ok")
    win.show_card("b", None, "failed")
    assert win.cards["b"].down_value.cget("text") == "8.8 GB"


def test_laptop_pill_only_on_that_account(win):
    win.show_laptop_user("b")
    assert win.cards["b"].laptop_pill.winfo_manager() and not win.cards["a"].laptop_pill.winfo_manager()
    win.show_laptop_user(None)
    assert not any(c.laptop_pill.winfo_manager() for c in win.cards.values())


def test_add_form_requires_fields(win):
    win.open_add_form()
    win._submit_add()
    win.cb["on_add"].assert_not_called()
    assert win.form_error.cget("text") == "Enter a username and password."


def test_add_form_shows_error_from_controller(win):
    win.cb["on_add"].return_value = "That account is already saved."
    win.open_add_form()
    win.ent_name.insert(0, "X")
    win.ent_user.insert(0, "b")
    win.ent_pwd.insert(0, "pw")
    win._submit_add()
    win.cb["on_add"].assert_called_once_with("X", "b", "pw")
    assert win.form_error.cget("text") == "That account is already saved."
    assert win.add_form.winfo_manager()


def test_add_form_success_clears_and_hides(win):
    win.open_add_form()
    win.ent_user.insert(0, "d")
    win.ent_pwd.insert(0, "pw")
    win._submit_add()
    assert not win.add_form.winfo_manager()
    assert win.ent_user.get() == "" and win.ent_pwd.get() == ""


def test_password_entry_is_masked(win):
    win.open_add_form()
    win.ent_pwd.insert(0, "secret")  # the placeholder shows unmasked; typed text is masked
    assert win.ent_pwd._entry.cget("show") == "•"


def test_remove_asks_first(win):
    with patch("ui.accounts_window.ask_yes_no", return_value=False):
        win.cards["b"].remove_btn.invoke()
    win.cb["on_remove"].assert_not_called()
    with patch("ui.accounts_window.ask_yes_no", return_value=True) as ask:
        win.cards["b"].remove_btn.invoke()
    win.cb["on_remove"].assert_called_once_with("b")
    assert "Test 1" in ask.call_args.args[1]


def test_summary_and_header(win):
    win.show_summary("Added 2 · skipped 1 (line 4: username or password is empty)")
    assert win.summary_label.winfo_manager()
    win.show_summary("")
    assert not win.summary_label.winfo_manager()
    win.show_header("Not on MDI Wi-Fi")
    assert win.header_label.cget("text") == "Not on MDI Wi-Fi"


def test_buttons_call_controller(win):
    win.refresh_btn.invoke()
    win.import_btn.invoke()
    win.cb["on_refresh"].assert_called_once()
    win.cb["on_import"].assert_called_once()


def test_resizable(win):
    assert win.resizable() == (True, True)


def test_show_accounts_rebuild_drops_removed(win):
    from ui.accounts_window import AccountsWindow  # noqa: F401
    win.show_accounts(ACCOUNTS[:2], active="a")
    assert list(win.cards) == ["a", "b"]
    win.show_card("c", _usage(9000), "ok")  # late result for a removed account: ignored
    assert "c" not in win.cards
