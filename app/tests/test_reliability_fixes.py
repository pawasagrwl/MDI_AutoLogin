"""
Regression tests for the "random errors" fixes:

1. The app killed its own PyInstaller launcher process on every start.
2. A failed login POST could stall the worker for minutes in settle_until_online.
3. Portal responses were misread as "Account Expired" because the error patterns
   ran over raw HTML/JS and the saved patterns were overly broad.
4. config.json was written non-atomically, so a concurrent read fell back to
   defaults (empty username) and missing keys raised KeyError.
"""
import json
import os
import platform
from unittest.mock import MagicMock, patch

import pytest

import config
from config import DEFAULT_LOGIN_ERROR_PATTERNS, load_config, save_config
from net import _message_text, analyze_login_response, settle_until_online

CFG = {"login_error_patterns": DEFAULT_LOGIN_ERROR_PATTERNS}
PORTAL_URL = "https://172.16.16.16/24online/servlet/E24onlineHTTPClient"


# ---------- 1. single instance must not kill its own launcher ----------

@pytest.mark.skipif(platform.system() != "Windows", reason="Windows-only module")
def test_find_old_instances_skips_own_launcher_but_finds_real_old_instance(monkeypatch):
    from single_instance import _find_old_instances

    exe = "C:\\apps\\MDI AutoLogin.exe"
    launcher = MagicMock(pid=111)  # PyInstaller bootloader parent, same exe path
    launcher.exe.return_value = exe
    old = MagicMock(pid=222)  # a genuinely separate old instance
    old.exe.return_value = exe

    me = MagicMock()
    me.parents.return_value = [launcher]
    me.children.return_value = []

    fake = MagicMock()
    fake.Process.return_value = me
    fake.process_iter.return_value = [launcher, old]
    err = type("E", (Exception,), {})
    fake.NoSuchProcess = fake.AccessDenied = fake.ZombieProcess = err
    monkeypatch.setattr("single_instance.psutil", fake)

    assert [p.pid for p in _find_old_instances(exe)] == [222]


# ---------- 2. settle is bounded by wall-clock time ----------

def test_settle_until_online_respects_wall_clock_when_probes_are_slow():
    clock = {"t": 0.0}

    def slow_probe():
        clock["t"] += 5.0  # each probe hangs 5s (e.g. DNS while network comes up)
        return False

    with patch("net.online_now", side_effect=slow_probe) as probe, \
         patch("net.time.monotonic", side_effect=lambda: clock["t"]), \
         patch("net.time.sleep"):
        assert settle_until_online(max_s=10, step=0.5) is False

    # Old code made 20 probes here (~100s); now it stops once 10s have passed.
    assert probe.call_count <= 3


# ---------- 3. portal response classification ----------

def test_message_text_ignores_script_bodies_but_keeps_alerts():
    page = (
        "<html><head><style>.expired{color:red}</style>"
        "<script>var msg = 'Your account is blocked'; alert(\"Hello &amp; welcome\");</script>"
        "</head><body><p>Please&nbsp;wait</p><!-- account expired --></body></html>"
    )
    txt = _message_text(page)
    assert "blocked" not in txt and "expired" not in txt
    assert "please wait" in txt
    assert "hello & welcome" in txt


@pytest.mark.parametrize("page", [
    "<script>if (sessionExpired) { showLogin(); }</script><body>Login</body>",
    "<body>Your session has expired. Please login again.</body>",
    "<body>Blocked sites list</body>",
])
def test_not_misclassified_as_account_expired(page):
    code, _ = analyze_login_response(CFG, 200, PORTAL_URL, page)
    assert code != "account_expired"


@pytest.mark.parametrize("page,expected", [
    ("<body><p>Your account has expired.</p></body>", "account_expired"),
    ("<script>alert('Account Expired');</script>", "account_expired"),
    ("<body>User ID is blocked</body>", "account_expired"),
    ("<body>Invalid username or password</body>", "bad_credentials"),
    ("<body>Your data quota has been exceeded</body>", "quota_exceeded"),
    ("<body>You are already logged in</body>", "already_logged_in"),
    ("<body>You have successfully logged in</body>", "ok"),
])
def test_real_portal_messages_still_classified(page, expected):
    code, _ = analyze_login_response(CFG, 200, PORTAL_URL, page)
    assert code == expected


# ---------- 4. config robustness ----------

def test_load_config_fills_missing_keys_and_ignores_stale_patterns(temp_config_dir):
    stale = {
        "username": "someone",
        "retry": {"max_consecutive": 5},
        "login_error_patterns": {"account_expired": "(expired|inactive|blocked)"},
    }
    config.CONFIG_PATH.write_text(json.dumps(stale), encoding="utf-8")

    cfg = load_config()
    assert cfg["username"] == "someone"
    assert cfg["settle_max"] == 10  # filled from defaults, no KeyError
    assert cfg["retry"]["max_consecutive"] == 5
    assert cfg["retry"]["backoff_max_s"] == 10
    assert cfg["login_error_patterns"]["account_expired"] == DEFAULT_LOGIN_ERROR_PATTERNS["account_expired"]


def test_save_config_is_atomic_and_leaves_no_temp_files(temp_config_dir):
    cfg = load_config()
    cfg["username"] = "someone"
    save_config(cfg)
    cfg["dark_mode"] = True
    save_config(cfg)

    assert load_config()["dark_mode"] is True
    leftovers = [n for n in os.listdir(config.CONFIG_PATH.parent) if n.endswith(".tmp")]
    assert leftovers == []


def test_load_config_retries_a_half_written_file(temp_config_dir):
    good = json.dumps({"username": "someone"})
    reads = iter(['{"usern', good])  # first read races a writer

    with patch("pathlib.Path.read_text", side_effect=lambda *a, **k: next(reads)), \
         patch("config.time.sleep"):
        cfg = load_config()
    assert cfg["username"] == "someone"


# ---------- worker: unreachable portal means quick retry, not a long settle ----------

def test_worker_network_error_skips_settle_and_retries(temp_config_dir, sample_config, mock_keyring):
    from ui.worker import AutoLoginWorker

    with patch("ui.worker.load_config", return_value=sample_config), \
         patch("ui.worker.get_password", return_value="pw"), \
         patch("ui.worker.get_event_bus"):
        w = AutoLoginWorker(MagicMock())

    def failing_post(*_a, **_k):
        w.stop_event.set()  # end the loop after this iteration
        return {"ok": False, "reason_code": "network_error", "reason_text": "unreachable"}

    with patch("ui.worker.check_network_status", return_value=(False, True)), \
         patch("ui.worker.target_network_available", return_value=True), \
         patch("ui.worker.login_with_diagnostics", side_effect=failing_post) as post, \
         patch("ui.worker.settle_until_online") as settle:
        w.run()

    assert post.call_count == 1
    settle.assert_not_called()
    assert w.last_post_ts == 0.0  # next attempt is not held back by post_grace_s
    assert w.backoff_s == 2.0
