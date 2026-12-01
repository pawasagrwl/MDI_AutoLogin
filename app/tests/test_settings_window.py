"""Settings window: credentials save without admin; UAC only when Start-with-Windows changes."""
import os
from unittest.mock import patch

import pytest

ctk = pytest.importorskip("customtkinter")

import config


@pytest.fixture(scope="module")
def root():
    from tests.conftest import make_ctk_root
    r = make_ctk_root()
    yield r
    r.destroy()


@pytest.fixture
def settings(root, temp_config_dir, mock_keyring):
    from ui.settings_window import SettingsWindow
    cfg = config.load_config()
    cfg.update({"username": "u", "first_run": False})
    config.save_config(cfg)
    mock_keyring[(config.SERVICE_NAME, "u")] = "oldpw"
    with patch("startup.startup_status", return_value=False):
        w = SettingsWindow(root)
    w.withdraw()
    yield w
    if w.winfo_exists():
        w.destroy()


def _set(entry, text):
    entry.delete(0, "end")
    entry.insert(0, text)


def test_save_credentials_rewrites_config_and_keyring(settings, mock_keyring):
    path = config.get_config_path()
    os.utime(path, (1_000_000, 1_000_000))
    _set(settings.ent_pwd, "newpw")  # password-only change
    with patch("startup.relaunch_as_admin") as elevate:
        assert settings.save_credentials() is True
    assert path.stat().st_mtime != 1_000_000  # worker reloads credentials on mtime change
    assert mock_keyring[(config.SERVICE_NAME, "u")] == "newpw"
    elevate.assert_not_called()


def test_save_credentials_never_requests_admin(settings):
    _set(settings.ent_user, "someone")
    _set(settings.ent_pwd, "pw")
    with patch("startup.relaunch_as_admin") as elevate, patch("startup.is_admin") as is_admin:
        assert settings.save_credentials() is True
    elevate.assert_not_called()
    is_admin.assert_not_called()
    assert config.load_config()["username"] == "someone"


def test_advanced_fields_saved(settings):
    _set(settings.ent_ssid, "MDI-Hostel")
    _set(settings.ent_url, "https://172.16.16.16/x")
    settings.save_credentials()
    cfg = config.load_config()
    assert (cfg["ssid"], cfg["login_url"]) == ("MDI-Hostel", "https://172.16.16.16/x")


def test_start_with_windows_unchanged_no_uac(settings):
    with patch("startup.startup_status", return_value=True), \
         patch("startup.enable_startup") as enable, \
         patch("startup.disable_startup") as disable, \
         patch("startup.relaunch_as_admin") as elevate:
        settings.set_start_with_windows(True)
    enable.assert_not_called()
    disable.assert_not_called()
    elevate.assert_not_called()


def test_start_with_windows_enable_non_admin_requests_elevation_once(settings):
    with patch("startup.startup_status", return_value=False), \
         patch("startup.is_admin", return_value=False), \
         patch("ui.settings_window.ask_yes_no", return_value=True), \
         patch("startup.relaunch_as_admin", return_value=True) as elevate, \
         patch("startup.enable_startup") as enable:
        settings.set_start_with_windows(True)
    elevate.assert_called_once()
    enable.assert_not_called()


def test_start_with_windows_enable_declined_falls_back_to_run_key(settings):
    with patch("startup.startup_status", return_value=False), \
         patch("startup.is_admin", return_value=False), \
         patch("ui.settings_window.ask_yes_no", return_value=False), \
         patch("startup.relaunch_as_admin") as elevate, \
         patch("startup.enable_startup", return_value=True) as enable:
        settings.set_start_with_windows(True)
    elevate.assert_not_called()
    enable.assert_called_once()
    assert config.load_config()["auto_start_on_launch"] is True


def test_start_minimized_saved_instantly(settings):
    settings.set_start_minimized(False)
    assert config.load_config()["minimize_on_start"] is False


def test_empty_username_shows_inline_error_not_saved(settings):
    _set(settings.ent_user, "")
    _set(settings.ent_pwd, "pw")
    with patch("ui.settings_window.save_config") as save:
        assert settings.save_credentials() is False
    save.assert_not_called()
    assert settings.error_label.cget("text")
