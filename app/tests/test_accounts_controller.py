"""Controller side of the Accounts window: background refresh, add/remove, CSV import."""
import threading
import time
from unittest.mock import MagicMock, patch

import pytest

import config
from accounts import add_account, list_accounts, remove_account
from events import EventStore
from usage import Usage, UsageError, UsageRow

SVC = config.SERVICE_NAME


def _usage(mb):
    return Usage(UsageRow(15360, 15360 - mb, mb), UsageRow(15360, 0, 15360), time.time())


@pytest.fixture
def app(tmp_path, temp_config_dir, mock_keyring):
    from ui.tray import TrayApp
    cfg = config.load_config()
    cfg.update({"username": "a", "first_run": False})
    config.save_config(cfg)
    mock_keyring[(SVC, "a")] = "pw-a"
    add_account("Test", "b", "pw-b")
    with patch("ui.tray.pystray.Icon"):
        a = TrayApp(MagicMock(), events=EventStore(tmp_path / "events.json"))
    a.accounts_win = MagicMock()
    a.accounts_win.winfo_exists.return_value = True
    return a


def _run(app, usernames=None):
    app._refresh_accounts_run(usernames)
    app._drain_queue()


def test_off_mdi_never_fetches(app):
    with patch("ui.tray.target_network_available", return_value=False), \
         patch("ui.tray.fetch_usage") as fetch, patch("ui.tray.portal_logged_in_user") as who:
        _run(app)
    fetch.assert_not_called()
    who.assert_not_called()
    assert "Not on MDI" in app.accounts_win.show_header.call_args.args[0]


def test_on_mdi_fetches_each_and_stores_states(app):
    def fetch(user, pwd):
        if user == "b":
            raise UsageError("Account page login rejected")
        return _usage(9000)

    with patch("ui.tray.target_network_available", return_value=True), \
         patch("ui.tray.fetch_usage", side_effect=fetch) as f, \
         patch("ui.tray.portal_logged_in_user", return_value="a"):
        _run(app)
    assert [c.args for c in f.call_args_list] == [("a", "pw-a"), ("b", "pw-b")]
    assert app.account_usage["a"][1] == "ok" and app.account_usage["b"][1] == "failed"
    app.accounts_win.show_laptop_user.assert_called_with("a")
    assert app.usage is app.account_usage["a"][0]  # the active account also feeds the dashboard
    assert app.accounts_win.show_header.call_args.args[0].startswith("Today's data · as of")


def test_portal_error_means_no_laptop_marker(app):
    from portal import PortalError
    with patch("ui.tray.target_network_available", return_value=True), \
         patch("ui.tray.fetch_usage", return_value=_usage(9000)), \
         patch("ui.tray.portal_logged_in_user", side_effect=PortalError("x")):
        _run(app)
    app.accounts_win.show_laptop_user.assert_called_with(None)


def test_account_removed_during_refresh_is_dropped(app):
    def fetch(user, pwd):
        if user == "a":
            remove_account("b")
        return _usage(9000)

    with patch("ui.tray.target_network_available", return_value=True), \
         patch("ui.tray.fetch_usage", side_effect=fetch) as f, \
         patch("ui.tray.portal_logged_in_user", return_value=None):
        _run(app)
    assert [c.args[0] for c in f.call_args_list] == ["a"]
    assert "b" not in app.account_usage


def test_second_refresh_while_running_starts_no_thread_but_runs_after(app):
    gate, calls = threading.Event(), []

    def fetch(user, pwd):
        calls.append(user)
        gate.wait(5)
        return _usage(9000)

    with patch("ui.tray.target_network_available", return_value=True), \
         patch("ui.tray.fetch_usage", side_effect=fetch), \
         patch("ui.tray.portal_logged_in_user", return_value=None):
        assert app.refresh_accounts(["a"]) is True
        time.sleep(0.2)
        assert app.refresh_accounts(["b"]) is False  # queued, no second thread
        assert sum(t.name == "accounts" for t in threading.enumerate()) == 1
        gate.set()
        for _ in range(50):
            if not app._acc_busy:
                break
            time.sleep(0.05)
    assert calls == ["a", "b"]


def test_add_from_window_returns_error_text(app):
    assert app.add_account_from_window("X", "B", "pw") == "That account is already saved."


def test_add_from_window_refreshes_new_account(app):
    app.refresh_accounts = MagicMock()
    assert app.add_account_from_window("C", "c", "pw-c") is None
    app.refresh_accounts.assert_called_once_with(["c"])
    assert [a.username for a in list_accounts()] == ["a", "b", "c"]


def test_remove_active_shows_reason(app):
    app.remove_account_from_window("a")
    assert "Switch to another account" in app.accounts_win.show_summary.call_args.args[0]


def test_import_summary_text():
    from ui.tray import import_summary
    assert import_summary(2, 1, []) == "Added 2 · updated 1"
    assert import_summary(0, 0, [(4, "username or password is empty")]) == \
        "Skipped 1 (line 4: username or password is empty)"
    many = [(i, "duplicate username") for i in range(2, 7)]
    assert import_summary(1, 0, many).endswith("line 4: duplicate username; …)")
    assert import_summary(0, 0, []) == "No accounts found in that file"


@pytest.mark.parametrize("delete", [True, False])
def test_import_csv_adds_updates_and_deletes_only_on_yes(app, tmp_path, mock_keyring, delete):
    p = tmp_path / "acc.csv"
    p.write_text("name,username,password\nNew,c,pw-c\nX,b,pw-b2\nBad,d,\n", encoding="utf-8")
    app.refresh_accounts = MagicMock()
    with patch("ui.tray.filedialog.askopenfilename", return_value=str(p)), \
         patch("ui.tray.ask_yes_no", return_value=delete) as ask:
        app.import_csv_from_window()
    assert [a.username for a in list_accounts()] == ["a", "b", "c"]
    assert mock_keyring[(SVC, "b")] == "pw-b2" and mock_keyring[(SVC, "c")] == "pw-c"
    summary = app.accounts_win.show_summary.call_args_list[0].args[0]
    assert summary == "Added 1 · updated 1 · skipped 1 (line 4: username or password is empty)"
    assert "pw-" not in repr(app.accounts_win.show_summary.call_args_list)
    app.refresh_accounts.assert_called_once_with(["c", "b"])
    assert "acc.csv" in ask.call_args.args[1]
    assert p.exists() is (not delete)


def test_import_cancelled_does_nothing(app):
    with patch("ui.tray.filedialog.askopenfilename", return_value=""):
        app.import_csv_from_window()
    app.accounts_win.show_summary.assert_not_called()


def test_dashboard_has_accounts_button():
    ctk = pytest.importorskip("customtkinter")  # noqa: F841
    from tests.conftest import make_ctk_root
    from ui.dashboard import Dashboard
    root = make_ctk_root()
    try:
        cbs = {k: MagicMock() for k in ("on_toggle_autologin", "on_login_now", "on_refresh_data",
                                         "on_toggle_theme", "on_open_settings", "on_menu_action",
                                         "on_open_accounts")}
        d = Dashboard(root, **cbs)
        d.accounts_btn.invoke()
        cbs["on_open_accounts"].assert_called_once()
    finally:
        root.destroy()
