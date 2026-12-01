"""Tests for status.py: state -> color level and text."""
import pytest

from status import REASON_TEXT, Status, data_level, derive_status, format_gb
from usage import UsageRow


@pytest.mark.parametrize("online,on_target,reason,expected", [
    (True, True, "bad_credentials", Status("green", "Online")),
    (True, False, None, Status("green", "Online")),
    (False, False, "bad_credentials", Status("grey", "Not on MDI Wi-Fi")),
    (False, True, "bad_credentials", Status("red", "Wrong password")),
    (False, True, "quota_exceeded", Status("red", "Data quota exceeded")),
    (False, True, "account_expired", Status("red", "Account expired")),
    (False, True, "too_many_devices", Status("red", "Too many devices logged in")),
    (False, True, "network_error", Status("amber", "Portal not reachable")),
    (False, True, "unknown", Status("amber", "Logging in…")),
    (False, True, None, Status("amber", "Logging in…")),
])
def test_derive_status(online, on_target, reason, expected):
    assert derive_status(online, on_target, reason) == expected


def test_reason_text_covers_fatal_codes():
    for code in ("bad_credentials", "quota_exceeded", "account_expired", "too_many_devices", "network_error"):
        assert REASON_TEXT[code]


def _row(remaining_pct):
    return UsageRow(allotted_mb=1000.0, used_mb=1000.0 - remaining_pct * 10, remaining_mb=remaining_pct * 10)


def test_data_level_thresholds():
    assert data_level(_row(50.1)) == "green"
    assert data_level(_row(50)) == "amber"
    assert data_level(_row(20)) == "amber"
    assert data_level(_row(19.9)) == "red"


def test_data_level_unknown_allotted_is_grey():
    assert data_level(None) == "grey"
    assert data_level(UsageRow(None, 5.0, 10.0)) == "grey"
    assert data_level(UsageRow(1000.0, 5.0, None)) == "grey"
    assert data_level(UsageRow(0.0, 0.0, 0.0)) == "grey"


def test_format_gb():
    assert format_gb(None) == "–"
    assert format_gb(7567.36) == "7.4 GB"
    assert format_gb(15360.0) == "15.0 GB"
    assert format_gb(968.61) == "0.9 GB"
