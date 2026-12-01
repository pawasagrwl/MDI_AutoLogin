"""Settings edits the active account's login; Reset forgets every account's password."""
from unittest.mock import MagicMock, patch

import pytest

import config
from accounts import Account, add_account, list_accounts

ctk = pytest.importorskip("customtkinter")
SVC = config.SERVICE_NAME


@pytest.fixture(scope="module")
def root():
    from tests.conftest import make_ctk_root
    r = make_ctk_root()
    yield r
    r.destroy()


def _settings(root):
    from ui.settings_window import SettingsWindow
    with patch("startup.startup_status", return_value=False):
        w = SettingsWindow(root)
    w.withdraw()
    return w


def _set(entry, text):
    entry.delete(0, "end")
    entry.insert(0, text)


def test_settings_username_change_renames_entry(root, temp_config_dir, mock_keyring):
    cfg = config.load_config()
    cfg.update({"username": "a", "first_run": False})
    config.save_config(cfg)
    mock_keyring[(SVC, "a")] = "pw-a"
    add_account("Test", "b", "pw-b")
    w = _settings(root)
    try:
        _set(w.ent_user, "a2")
        _set(w.ent_pwd, "pw-a2")
        assert w.save_credentials() is True
    finally:
        w.destroy()
    assert list_accounts() == [Account("Main", "a2"), Account("Test", "b")]
    assert config.load_config()["username"] == "a2"
    assert (SVC, "a") not in mock_keyring and mock_keyring[(SVC, "a2")] == "pw-a2"
    assert mock_keyring[(SVC, "b")] == "pw-b"


def test_settings_first_save_creates_main(root, temp_config_dir, mock_keyring):
    w = _settings(root)
    try:
        _set(w.ent_user, "z")
        _set(w.ent_pwd, "pw-z")
        assert w.save_credentials() is True
    finally:
        if w.winfo_exists():
            w.destroy()
    assert list_accounts() == [Account("Main", "z")]


def test_reset_deletes_every_account_password(tmp_path, temp_config_dir, mock_keyring):
    from events import EventStore
    from ui.tray import TrayApp
    cfg = config.load_config()
    cfg.update({"username": "a", "first_run": False})
    config.save_config(cfg)
    mock_keyring[(SVC, "a")] = "pw-a"
    add_account("Test", "b", "pw-b")
    with patch("ui.tray.pystray.Icon"):
        app = TrayApp(MagicMock(), events=EventStore(tmp_path / "events.json"))
    with patch("ui.tray.msg_info"):
        app.reset_settings()
    assert (SVC, "a") not in mock_keyring and (SVC, "b") not in mock_keyring
    assert list_accounts() == []
