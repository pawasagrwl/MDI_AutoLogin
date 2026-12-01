# status.py
"""Turns network state and data usage into the dashboard's color levels and wording.

Color language (same everywhere): green = online/ok/> 50 % data left;
amber = logging in, retrying, paused, 20–50 %; red = known login failure, < 20 %;
grey = not on MDI, inactive, data unknown.
"""
from dataclasses import dataclass
from typing import Literal, Optional

from usage import UsageRow

Level = Literal["green", "amber", "red", "grey"]

REASON_TEXT = {
    "bad_credentials": "Wrong password",
    "quota_exceeded": "Data quota exceeded",
    "account_expired": "Account expired",
    "too_many_devices": "Too many devices logged in",
    "network_error": "Portal not reachable",
}
FATAL_REASONS = ("bad_credentials", "quota_exceeded", "account_expired", "too_many_devices")


@dataclass(frozen=True)
class Status:
    level: Level
    title: str


def derive_status(online: bool, on_target: bool, last_reason: Optional[str], autologin_on: bool = True) -> Status:
    if online:
        return Status("green", "Online")
    if not on_target:
        return Status("grey", "Not on MDI Wi-Fi")
    if not autologin_on:
        return Status("amber", "Not logged in")  # paused: nothing is logging in
    if last_reason in FATAL_REASONS:
        return Status("red", REASON_TEXT[last_reason])
    if last_reason == "network_error":
        return Status("amber", REASON_TEXT["network_error"])
    return Status("amber", "Logging in…")


def data_level(row: Optional[UsageRow]) -> Level:
    if row is None or not row.allotted_mb or row.remaining_mb is None:
        return "grey"
    pct = 100.0 * row.remaining_mb / row.allotted_mb
    if pct > 50:
        return "green"
    if pct >= 20:
        return "amber"
    return "red"


def format_gb(mb: Optional[float]) -> str:
    return "–" if mb is None else f"{mb / 1024:.1f} GB"
