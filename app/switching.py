# switching.py
"""Move this laptop's internet session to another saved account.

Order matters: the running auto-login re-logs whoever is *active* within ~2 s of seeing
the captive portal, so the active account changes first, and only then is the laptop
logged out. If the logout can't be done, the old account is made active again and the
laptop is left as it was.
"""
import logging
from dataclasses import dataclass

from accounts import list_accounts
from config import load_config, save_config
from net import target_network_available
from portal import PortalError, portal_logged_in_user, portal_logout, wait_logged_out

log = logging.getLogger("mdi.switch")


@dataclass(frozen=True)
class SwitchResult:
    ok: bool
    old: str
    message: str = ""
    logged_out: bool = False  # the old session was logged out (so "online" right after is still the old one)


def display_name(username: str) -> str:
    low = (username or "").lower()
    return next((a.name for a in list_accounts() if a.username.lower() == low), username)


def _set_active(username: str) -> None:
    cfg = load_config()
    cfg["username"] = username
    save_config(cfg)


def restore_active(username: str) -> None:
    _set_active(username)
    log.info("↩️ Active account back to %s", username)


def begin_switch(target: str) -> SwitchResult:
    cfg = load_config()
    old = cfg.get("username", "")
    _set_active(target)  # first: auto-login must log in the new account, not the old one
    log.info("🔀 Switching %s → %s", old, target)
    if not target_network_available(cfg):
        return SwitchResult(True, old)  # off campus: the next login on MDI uses the new account
    try:
        who = portal_logged_in_user()
    except PortalError:
        who = ""  # unknown: log out anyway
    if who is None or (who and who.lower() == target.lower()):
        return SwitchResult(True, old)  # nobody to log out, or already on the target
    try:
        portal_logout()
        if wait_logged_out():
            return SwitchResult(True, old, logged_out=True)
        log.info("Logout didn't take effect in time")
    except PortalError as e:
        log.info("Logout failed: %s", e)
    restore_active(old)
    return SwitchResult(False, old, f"Couldn't log out of {display_name(old)}")
