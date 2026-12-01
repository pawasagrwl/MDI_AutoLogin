"""Start-with-Windows is its own switch; auto-login always starts at launch."""
from unittest.mock import MagicMock, patch

import pytest

from startup_choice import startup_action


@pytest.mark.parametrize("current,wanted,expected", [
    (False, False, "none"),
    (True, True, "none"),
    (False, True, "enable"),
    (True, False, "disable"),
])
def test_startup_action_table(current, wanted, expected):
    assert startup_action(current, wanted) == expected


def test_run_always_starts_worker():
    from ui.tray import TrayApp

    cfg = {"first_run": False, "username": "u", "auto_start_on_launch": False,
           "minimize_on_start": True, "dark_mode": True}
    with patch("ui.tray.pystray.Icon"):
        app = TrayApp(MagicMock())
    app.start_worker = MagicMock()
    with patch("ui.tray.load_config", return_value=cfg), \
         patch("ui.tray.get_password", return_value="pw"), \
         patch("ui.tray.threading.Thread"):
        app.run()
    app.start_worker.assert_called_once()
