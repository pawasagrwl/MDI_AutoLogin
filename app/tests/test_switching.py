"""begin_switch: make the target active first, then log the laptop out of the old account."""
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest

import config
from accounts import add_account
from portal import PortalError
from switching import begin_switch, display_name, restore_active

SVC = config.SERVICE_NAME


@pytest.fixture
def two(temp_config_dir, mock_keyring):
    cfg = config.load_config()
    cfg.update({"username": "a", "first_run": False})
    config.save_config(cfg)
    mock_keyring[(SVC, "a")] = "pw-a"
    add_account("Test", "b", "pw-b")


@contextmanager
def portal(on_mdi=True, who="a", logout=True, waited=True):
    with patch("switching.target_network_available", return_value=on_mdi), \
         patch("switching.portal_logged_in_user",
               side_effect=who if isinstance(who, Exception) else None, return_value=who) as w, \
         patch("switching.portal_logout", side_effect=logout if isinstance(logout, Exception) else None,
               return_value=logout) as lo, \
         patch("switching.wait_logged_out", return_value=waited) as wait:
        yield w, lo, wait


def active():
    return config.load_config()["username"]


def test_active_changes_before_logout(two):
    seen = {}
    with portal() as (_w, lo, _wait):
        lo.side_effect = lambda *a, **k: seen.setdefault("active", active()) and True
        r = begin_switch("b")
    assert r.ok and r.old == "a"
    assert seen["active"] == "b"  # auto-login can't log the old account back in
    assert active() == "b"


def test_off_mdi_only_changes_active(two):
    with portal(on_mdi=False) as (w, lo, _):
        r = begin_switch("b")
    assert r.ok and active() == "b"
    w.assert_not_called()
    lo.assert_not_called()


def test_already_on_target_no_logout(two):
    with portal(who="B") as (_w, lo, _):
        r = begin_switch("b")
    assert r.ok
    lo.assert_not_called()


def test_unreadable_portal_still_logs_out(two):
    with portal(who=PortalError("x")) as (_w, lo, _):
        assert begin_switch("b").ok
    lo.assert_called_once()


def test_logout_failure_restores_old(two):
    with portal(logout=PortalError("down")):
        r = begin_switch("b")
    assert not r.ok and r.message == "Couldn't log out of Main"
    assert active() == "a"


def test_wait_timeout_restores_old(two):
    with portal(waited=False):
        r = begin_switch("b")
    assert not r.ok and active() == "a"


def test_nobody_logged_in_needs_no_wait(two):
    with portal(who=None) as (_w, lo, wait):
        assert begin_switch("b").ok
    lo.assert_not_called()
    wait.assert_not_called()


def test_restore_and_display_name(two):
    with portal(on_mdi=False):
        begin_switch("b")
    restore_active("a")
    assert active() == "a"
    assert display_name("b") == "Test" and display_name("zz") == "zz"
