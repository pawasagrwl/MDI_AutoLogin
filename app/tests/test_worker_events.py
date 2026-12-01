"""The worker reports what it does as plain-language activity events."""
from unittest.mock import MagicMock, patch

import pytest

from events import EventStore
from ui.worker import AutoLoginWorker


@pytest.fixture
def make_worker(temp_config_dir, sample_config, mock_keyring, tmp_path):
    def _make():
        store = EventStore(tmp_path / "events.json")
        with patch("ui.worker.load_config", return_value=sample_config), \
             patch("ui.worker.get_password", return_value="s3cret-pw"), \
             patch("ui.worker.get_event_bus"):
            w = AutoLoginWorker(MagicMock(), events=store)
        return w, store
    return _make


def _run_once(w, diag, settled=False):
    def post(*_a, **_k):
        w.stop_event.set()
        return diag

    with patch("ui.worker.check_network_status", return_value=(False, True)), \
         patch("ui.worker.target_network_available", return_value=True), \
         patch("ui.worker.login_with_diagnostics", side_effect=post), \
         patch("ui.worker.settle_until_online", return_value=settled):
        w.run()


def test_success_event_has_duration(make_worker):
    w, store = make_worker()
    _run_once(w, {"ok": True, "reason_code": "ok", "reason_text": "Login success"}, settled=True)
    e = store.recent()[0]
    assert (e.kind, e.text, e.login) == ("ok", "Logged in", True)
    assert e.duration_s is not None and e.duration_s >= 0
    assert w.last_reason is None


def test_network_error_event(make_worker):
    w, store = make_worker()
    _run_once(w, {"ok": False, "reason_code": "network_error", "reason_text": "unreachable"})
    e = store.recent()[0]
    assert (e.kind, e.text, e.login) == ("warn", "Portal not reachable, retrying", False)  # a retry, not a failed login
    assert w.last_reason == "network_error"


def test_fatal_reason_event_and_last_reason(make_worker):
    w, store = make_worker()
    _run_once(w, {"ok": False, "reason_code": "bad_credentials", "reason_text": "Bad Credentials"})
    e = store.recent()[0]
    assert (e.kind, e.text, e.login) == ("error", "Wrong password", True)
    assert w.last_reason == "bad_credentials"


def test_unknown_failure_event(make_worker):
    w, store = make_worker()
    _run_once(w, {"ok": False, "reason_code": "unknown", "reason_text": "Unrecognized response"})
    e = store.recent()[0]
    assert (e.kind, e.text, e.login) == ("warn", "Login didn't go through, retrying", True)


def test_left_mdi_event_on_transition(make_worker):
    w, store = make_worker()
    w.last_reason = "network_error"
    w._log_once_per_state(True, False)    # online
    w._log_once_per_state(False, False)   # left the network
    w._log_once_per_state(False, False)   # still away: no duplicate
    texts = [e.text for e in store.recent()]
    assert texts == ["Left MDI Wi-Fi"]
    assert store.recent()[0].kind == "info"
    assert w.last_reason is None


def test_events_never_contain_password(make_worker):
    w, store = make_worker()
    _run_once(w, {"ok": False, "reason_code": "bad_credentials", "reason_text": "bad s3cret-pw"})
    assert all("s3cret-pw" not in e.text for e in store.recent(50))
