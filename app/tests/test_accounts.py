"""Saved accounts: list in config, passwords in keyring."""
import pytest

import config
from accounts import (Account, AccountError, add_account, delete_all_passwords, list_accounts,
                      remove_account, rename_active, upsert_accounts)

SVC = config.SERVICE_NAME


@pytest.fixture
def active_a(temp_config_dir, mock_keyring):
    cfg = config.load_config()
    cfg["username"] = "a"
    config.save_config(cfg)
    mock_keyring[(SVC, "a")] = "pw-a"
    return mock_keyring


def test_migrates_single_username_to_main(active_a):
    assert config.load_config()["accounts"] == [{"name": "Main", "username": "a"}]
    assert list_accounts() == [Account("Main", "a")]


def test_no_accounts_when_nothing_configured(temp_config_dir, mock_keyring):
    assert list_accounts() == []


def test_add_then_list_keeps_order_and_password(active_a):
    add_account(" Test 1 ", " b ", "pw-b")
    add_account("", "c", "pw-c")
    assert list_accounts() == [Account("Main", "a"), Account("Test 1", "b"), Account("c", "c")]
    assert active_a[(SVC, "b")] == "pw-b"
    assert config.load_config()["username"] == "a"  # adding never changes the active account


def test_add_duplicate_case_insensitive_rejected(active_a):
    with pytest.raises(AccountError, match="already saved"):
        add_account("x", "A", "pw")


@pytest.mark.parametrize("user,pwd", [("", "pw"), ("b", ""), ("  ", "pw")])
def test_add_requires_username_and_password(active_a, user, pwd):
    with pytest.raises(AccountError, match="username and password"):
        add_account("x", user, pwd)


def test_remove_deletes_password(active_a):
    add_account("T", "b", "pw-b")
    remove_account("b")
    assert list_accounts() == [Account("Main", "a")]
    assert (SVC, "b") not in active_a


def test_remove_active_rejected(active_a):
    with pytest.raises(AccountError, match="Switch to another account"):
        remove_account("a")
    assert list_accounts() == [Account("Main", "a")]


def test_upsert_adds_and_updates_keeping_name(active_a):
    added, updated = upsert_accounts([("New name", "a", "pw-a2"), ("Test", "b", "pw-b"), ("", "c", "pw-c")])
    assert added == ["b", "c"] and updated == ["a"]
    assert list_accounts() == [Account("Main", "a"), Account("Test", "b"), Account("c", "c")]
    assert active_a[(SVC, "a")] == "pw-a2"


def test_rename_active_replaces_entry_and_old_password(active_a):
    add_account("Test", "b", "pw-b")
    active_a[(SVC, "a2")] = "pw-new"  # Settings stores the new password first
    rename_active("a", "a2")
    assert list_accounts() == [Account("Main", "a2"), Account("Test", "b")]
    assert (SVC, "a") not in active_a and active_a[(SVC, "a2")] == "pw-new"


def test_rename_active_same_name_keeps_password(active_a):
    rename_active("a", "a")
    assert active_a[(SVC, "a")] == "pw-a"


def test_rename_active_creates_main_when_empty(temp_config_dir, mock_keyring):
    rename_active("", "z")
    assert list_accounts() == [Account("Main", "z")]


def test_delete_all_passwords(active_a):
    add_account("T", "b", "pw-b")
    delete_all_passwords()
    assert (SVC, "a") not in active_a and (SVC, "b") not in active_a
