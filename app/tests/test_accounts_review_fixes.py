"""Regression tests for the account manager's final-review findings."""
import time
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest

import config
from accounts import Account, add_account, list_accounts, rename_active, upsert_accounts
from events import EventStore
from usage import Usage, UsageRow

SVC = config.SERVICE_NAME


def _usage(mb, ts=None):
    return Usage(UsageRow(15360, 15360 - mb, mb), UsageRow(15360, 0, 15360), ts or time.time())


@pytest.fixture
def two(temp_config_dir, mock_keyring):
    cfg = config.load_config()
    cfg.update({"username": "a", "first_run": False})
    config.save_config(cfg)
    mock_keyring[(SVC, "a")] = "pw-a"
    add_account("Test", "b", "pw-b")
    return mock_keyring


@pytest.fixture
def app(tmp_path, two):
    from ui.tray import TrayApp
    with patch("ui.tray.pystray.Icon"):
        a = TrayApp(MagicMock(), events=EventStore(tmp_path / "events.json"))
    a.accounts_win = MagicMock()
    a.accounts_win.winfo_exists.return_value = True
    return a


# C1: typing another saved account into Settings must not destroy the current one
def test_rename_active_to_other_saved_account_keeps_both(two):
    rename_active("a", "B")
    assert list_accounts() == [Account("Main", "a"), Account("Test", "b")]
    assert two[(SVC, "a")] == "pw-a" and two[(SVC, "b")] == "pw-b"


# I1: the MDI check runs before every account's sign-in, not once per refresh
def test_leaving_mdi_mid_refresh_stops_sending_passwords(app):
    with patch("ui.tray.target_network_available", side_effect=[True, True, False]), \
         patch("ui.tray.fetch_usage", return_value=_usage(9000)) as fetch, \
         patch("ui.tray.portal_logged_in_user", return_value=None):
        app._refresh_accounts_run(None)
        app._drain_queue()
    assert [c.args[0] for c in fetch.call_args_list] == ["a"]
    assert "Not on MDI" in app.accounts_win.show_header.call_args.args[0]


# I2: a CSV spelling the username in other letter case updates the saved password
def test_upsert_case_difference_updates_saved_spelling(two):
    add_account("Caps", "UserA", "old")
    upsert_accounts([("", "usera", "new")])
    assert two[(SVC, "UserA")] == "new"
    assert (SVC, "usera") not in two


# M1 (re-graded): a file that isn't a CSV shows a message instead of silently failing
def test_import_unreadable_file_shows_message(app, tmp_path):
    bad = tmp_path / "book.xlsx"
    bad.write_bytes(b"PK\x03\x04\r\x00junk\rmore\"\n\x00")
    with patch("ui.tray.filedialog.askopenfilename", return_value=str(bad)), \
         patch("ui.tray.read_accounts_csv", side_effect=__import__("csv").Error("new-line character")):
        app.import_csv_from_window()
    app.accounts_win.show_summary.assert_called_with("Couldn't read that file")


# M3 (re-graded): yesterday's numbers never pass for today's; off campus shows their time
def test_yesterdays_account_numbers_are_dropped(app):
    yesterday = (datetime.now() - timedelta(days=1)).timestamp()
    app.account_usage = {"a": (_usage(9000, yesterday), "ok", yesterday)}
    with patch("ui.tray.load_config", wraps=config.load_config):
        app._render_accounts()
    shown = [c.args for c in app.accounts_win.show_card.call_args_list]
    assert all(args[1] is None for args in shown)
    assert "a" not in app.account_usage


def test_off_mdi_header_shows_time_of_last_numbers(app):
    ts = time.time() - 600
    app.account_usage = {"a": (_usage(9000, ts), "ok", ts)}
    with patch("ui.tray.target_network_available", return_value=False):
        app._refresh_accounts_run(None)
        app._drain_queue()
    header = app.accounts_win.show_header.call_args.args[0]
    assert header == "Not on MDI Wi-Fi · numbers from " + time.strftime("%H:%M", time.localtime(ts))
