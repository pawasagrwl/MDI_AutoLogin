"""Regression tests for the account-switching final-review findings."""
from unittest.mock import MagicMock, patch

import pytest
import requests

import config
from accounts import add_account
from events import EventStore
from portal import PortalError, portal_logged_in_user
from switching import SwitchResult

SVC = config.SERVICE_NAME


@pytest.fixture
def three(temp_config_dir, mock_keyring):
    cfg = config.load_config()
    cfg.update({"username": "a", "first_run": False})
    config.save_config(cfg)
    mock_keyring[(SVC, "a")] = "pw-a"
    add_account("Test", "b", "pw-b")
    add_account("Two", "c", "pw-c")
    return mock_keyring


@pytest.fixture
def worker(three, tmp_path):
    from ui.worker import AutoLoginWorker
    with patch("ui.worker.get_event_bus"):
        w = AutoLoginWorker(MagicMock(), events=EventStore(tmp_path / "e.json"))
    return w


def _switch_to(target, logged_out):
    def fake(t):
        cfg = config.load_config()
        old = cfg["username"]
        cfg["username"] = t
        config.save_config(cfg)
        return SwitchResult(True, old, logged_out=logged_out)
    return fake


# 1: pausing mid-switch must release the Use buttons
def test_pause_before_queued_switch_runs_reports_done(worker):
    done = MagicMock()
    worker.request_switch("b", on_done=done)
    worker.stop_event.set()
    worker.run()
    done.assert_called_once_with(False)
    assert worker.request_switch("c") is True  # nothing left half-pending


def test_pause_while_waiting_for_first_login_reports_done(worker):
    done = MagicMock()
    worker._switch_done_cb = done
    worker.stop_event.set()
    worker.run()
    done.assert_called_once_with(False)


# 2a: a broken portal page is "unknown", never "nobody logged in"
@pytest.mark.parametrize("status,text", [(503, "<form><input name='x'></form>"), (200, "<html>partial")])
def test_portal_bad_page_is_error(status, text):
    with patch("portal.requests.get", return_value=MagicMock(status_code=status, text=text)):
        with pytest.raises(PortalError):
            portal_logged_in_user()


def test_portal_logged_out_page_is_none():
    page = "<form name='clientloginform'><input type='text' name='username' value=''></form>"
    with patch("portal.requests.get", return_value=MagicMock(status_code=200, text=page)):
        assert portal_logged_in_user() is None


# 2b: after a logout, "still online" is the OLD session, not success
def _one_pass(worker, online):
    def probe():
        worker.stop_event.set()
        return (online, not online)
    with patch("ui.worker.check_network_status", side_effect=probe), \
         patch("ui.worker.target_network_available", return_value=True), \
         patch("ui.worker.login_with_diagnostics") as login:
        worker.run()
    return login


def test_online_right_after_logout_is_not_success(worker):
    done = MagicMock()
    worker.request_switch("b", on_done=done)
    with patch("ui.worker.begin_switch", side_effect=_switch_to("b", logged_out=True)), \
         patch("ui.worker.target_network_available", return_value=True):
        worker._run_pending_switch()
    _one_pass(worker, online=True)
    assert worker.switch_from == "a"  # a refusal can still go back
    assert all(c.args != (True,) for c in done.call_args_list)


def test_online_without_logout_is_success(worker):
    done = MagicMock()
    worker.request_switch("b", on_done=done)
    with patch("ui.worker.begin_switch", side_effect=_switch_to("b", logged_out=False)), \
         patch("ui.worker.target_network_available", return_value=True):
        worker._run_pending_switch()
    _one_pass(worker, online=True)
    done.assert_called_once_with(True)
    assert worker.switch_from is None


# 5: a later account change elsewhere forgets the old switch
def test_switch_from_cleared_when_active_changes_elsewhere(worker):
    worker.switch_from = "a"
    worker._switch_target = "b"
    cfg = config.load_config()
    cfg["username"] = "c"
    config.save_config(cfg)
    worker._cfg_mtime = 0  # force a reload
    worker._refresh_config_if_needed()
    assert worker.switch_from is None


# 3: Settings opened before a switch must not undo it or delete a password
def test_stale_settings_window_refuses_to_save(three):
    ctk = pytest.importorskip("customtkinter")  # noqa: F841
    from tests.conftest import make_ctk_root
    from ui.settings_window import SettingsWindow
    root = make_ctk_root()
    try:
        with patch("startup.startup_status", return_value=False):
            w = SettingsWindow(root)
        w.withdraw()
        cfg = config.load_config()
        cfg["username"] = "b"  # a switch happened meanwhile
        config.save_config(cfg)
        w.ent_user.delete(0, "end")
        w.ent_user.insert(0, "zz")
        assert w.save_credentials() is False
        assert "changed" in w.error_label.cget("text")
        assert config.load_config()["username"] == "b" and three[(SVC, "b")] == "pw-b"
    finally:
        root.destroy()


# 4: reopening the Accounts window mid-switch shows the switch
def test_reopened_accounts_window_shows_running_switch(three, tmp_path):
    from ui.tray import TrayApp
    with patch("ui.tray.pystray.Icon"):
        app = TrayApp(MagicMock(), events=EventStore(tmp_path / "events.json"))
    app.switching_to = "b"
    app.refresh_accounts = MagicMock()
    with patch("ui.tray.AccountsWindow") as W:
        W.return_value.winfo_exists.return_value = True
        app.open_accounts()
        app._drain_queue()
    W.return_value.show_switching.assert_called_with("b")
