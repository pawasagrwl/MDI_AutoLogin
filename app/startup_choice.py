# startup_choice.py
"""Decide what (if anything) to change about Start-with-Windows.

Changing it can need administrator rights, so the app only touches the
registration when the user actually flips the switch.
"""
from typing import Literal


def startup_action(currently_enabled: bool, wanted: bool) -> Literal["none", "enable", "disable"]:
    if currently_enabled == wanted:
        return "none"
    return "enable" if wanted else "disable"
