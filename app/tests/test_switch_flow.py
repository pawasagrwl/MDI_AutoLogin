"""The worker (auto-login on) and the controller (paused) carry out a switch."""
import time
from unittest.mock import MagicMock, patch

import pytest

import config
from accounts import add_account
from events import EventStore
from switching import SwitchResult

SVC = config.SERVICE_NAME


@pytest.fixture
def two(temp_config_dir, mock_keyring):
    cfg = config.load_config()
    cfg.update({"username": "a", "first_run": False})
    config.save_config(cfg)
    mock_keyring[(SVC, "a")] = "pw-a"
    add_account("Test", "b", "pw-b")


def _fake_begin(target):
    cfg = config.load_config()
    old = cfg["username"]
    cfg["username"] = target
    config.save_config(cfg)
    return SwitchResult(True, old)


@pytest.fixture
def worker(two, tmp_path):
    from ui.worker import AutoLoginWorker
    store = EventStore(tmp_path / "e.json")
    with patch("ui.worker.get_event_bus"):
        w = AutoLoginWorker(MagicMock(), events=store)
    w.store = store
    return w


def _run(w, results):
    """Run the worker loop on the captive portal; login_with_diagnostics returns `results` in turn."""
    calls = []
    results = list(results)

    def post(cfg, user, pwd):
        calls.append((user, pwd))
        if len(results) == 1:
            w.stop_event.set()
        return results.pop(0)

    with patch("ui.worker.check_network_status", return_value=(False, True)), \
         patch("ui.worker.target_network_available", return_value=True), \
         patch("ui.worker.login_with_diagnostics", side_effect=post), \
         patch("ui.worker.settle_until_online", return_value=False), \
         patch("ui.worker.begin_switch", side_effect=_fake_begin) as begin:
        w.run()
    return calls, begin


FATAL = {"ok": False, "reason_code": "bad_credentials", "reason_text": "Bad"}


def test_worker_switches_before_logging_in_target(worker):
    done = MagicMock()
    assert worker.request_switch("b", on_done=done) is True
    with patch("ui.worker.settle_until_online", return_value=True):
        calls = []

        def post(cfg, user, pwd):
            calls.append((user, pwd))
            worker.stop_event.set()
            return {"ok": True, "reason_code": "ok"}

        with patch("ui.worker.check_network_status", return_value=(False, True)), \
             patch("ui.worker.target_network_available", return_value=True), \
             patch("ui.worker.login_with_diagnostics", side_effect=post), \
             patch("ui.worker.begin_switch", side_effect=_fake_begin):
            worker.run()
    assert calls == [("b", "pw-b")]
    done.assert_called_once_with(True)
    assert worker.switch_from is None
    assert worker.store.recent(5)[-1].text == "Switching to Test…"


def test_refused_target_reverts_once(worker):
    done = MagicMock()
    worker.request_switch("b", on_done=done)
    with patch("ui.worker.restore_active", wraps=__import__("switching").restore_active) as restore:
        calls, _ = _run(worker, [FATAL, FATAL])
    assert calls == [("b", "pw-b"), ("a", "pw-a")]  # back to the old account, logged in again
    restore.assert_called_once_with("a")
    assert config.load_config()["username"] == "a"
    done.assert_called_once_with(False)
    texts = [e.text for e in worker.store.recent(10)]
    assert "Test: Wrong password — back to Main" in texts


def test_second_request_while_pending_refused(worker):
    assert worker.request_switch("b") is True
    assert worker.request_switch("a") is False


def test_failed_logout_reports_and_keeps_old(worker):
    done = MagicMock()
    worker.request_switch("b", on_done=done)

    def fail(target):
        return SwitchResult(False, "a", "Couldn't log out of Main")

    with patch("ui.worker.check_network_status", return_value=(True, False)), \
         patch("ui.worker.target_network_available", return_value=True), \
         patch("ui.worker.begin_switch", side_effect=fail), \
         patch("ui.worker.login_with_diagnostics") as login:
        worker.stop_event.set()  # one pass is enough: the switch runs before the stop check below
        worker._run_pending_switch()
    login.assert_not_called()
    done.assert_called_once_with(False)
    assert worker.store.recent(1)[0].text == "Couldn't log out of Main"


# ---- controller ----

@pytest.fixture
def app(two, tmp_path):
    from ui.tray import TrayApp
    with patch("ui.tray.pystray.Icon"):
        a = TrayApp(MagicMock(), events=EventStore(tmp_path / "events.json"))
    a.accounts_win = MagicMock()
    a.accounts_win.winfo_exists.return_value = True
    return a


def test_use_account_with_autologin_on_asks_worker(app):
    app.worker = MagicMock(running=True)
    app.worker.request_switch.return_value = True
    assert app.use_account("b") is True
    assert app.worker.request_switch.call_args.args[0] == "b"
    assert app.use_account("a") is False  # one switch at a time
    app._drain_queue()
    app.accounts_win.show_switching.assert_called_with("b")


def test_paused_switch_logs_in_new_account(app):
    app._manual_login = MagicMock(return_value="ok")
    with patch("ui.tray.begin_switch", side_effect=_fake_begin), \
         patch("ui.tray.target_network_available", return_value=True):
        app.switching_to = "b"
        app._switch_paused("b")
    app._manual_login.assert_called_once()
    assert config.load_config()["username"] == "b"


def test_paused_switch_refused_goes_back(app):
    app._manual_login = MagicMock(side_effect=["bad_credentials", "ok"])
    with patch("ui.tray.begin_switch", side_effect=_fake_begin), \
         patch("ui.tray.target_network_available", return_value=True):
        app.switching_to = "b"
        app._switch_paused("b")
    assert app._manual_login.call_count == 2
    assert config.load_config()["username"] == "a"
    assert "back to Main" in app.events.recent(1)[0].text


def test_switch_done_clears_and_rerenders(app):
    app.switching_to = "b"
    app.refresh_accounts = MagicMock()
    app._switch_paused_done = None
    app._switch_done()
    assert app.switching_to is None
    app.accounts_win.show_switching.assert_called_with(None)
    app.refresh_accounts.assert_called_once()
