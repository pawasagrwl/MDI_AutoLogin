# accounts.py
"""Saved MDI accounts.

The list (display name + username, in display order) lives in config.json under
"accounts"; each password lives in Windows Credential Manager (keyring), as the single
login always has. cfg["username"] stays the *active* account: the one auto-login uses.
"""
import logging
from dataclasses import dataclass
from typing import Iterable, List, Optional, Tuple

import keyring

from config import SERVICE_NAME, load_config, save_config, set_password

log = logging.getLogger("mdi.accounts")


@dataclass(frozen=True)
class Account:
    name: str
    username: str


class AccountError(Exception):
    """Adding/removing an account was refused. The message is safe to show the user."""


def _entries(cfg: dict) -> List[dict]:
    return [dict(e) for e in cfg.get("accounts") or [] if isinstance(e, dict) and e.get("username")]


def list_accounts(cfg: Optional[dict] = None) -> List[Account]:
    cfg = load_config() if cfg is None else cfg
    return [Account(e.get("name") or e["username"], e["username"]) for e in _entries(cfg)]


def _find(entries: List[dict], username: str) -> Optional[int]:
    low = username.lower()
    return next((i for i, e in enumerate(entries) if e["username"].lower() == low), None)


def _delete_password(username: str) -> None:
    try:
        keyring.delete_password(SERVICE_NAME, username)
    except Exception:
        pass  # already gone


def add_account(name: str, username: str, password: str) -> Account:
    name, username = (name or "").strip(), (username or "").strip()
    if not username or not password:
        raise AccountError("Enter a username and password.")
    cfg = load_config()
    entries = _entries(cfg)
    if _find(entries, username) is not None:
        raise AccountError("That account is already saved.")
    set_password(username, password)  # before config, as Settings does
    entries.append({"name": name or username, "username": username})
    cfg["accounts"] = entries
    save_config(cfg)
    log.info("➕ Account added: %s", username)
    return Account(name or username, username)


def remove_account(username: str) -> None:
    cfg = load_config()
    if username.lower() == (cfg.get("username") or "").lower():
        raise AccountError("Switch to another account before removing this one.")
    entries = _entries(cfg)
    i = _find(entries, username)
    if i is None:
        return
    entries.pop(i)
    cfg["accounts"] = entries
    save_config(cfg)
    _delete_password(username)
    log.info("➖ Account removed: %s", username)


def upsert_accounts(rows: Iterable[Tuple[str, str, str]]) -> Tuple[List[str], List[str]]:
    """Add new accounts / update passwords of saved ones (names kept). Returns (added, updated)."""
    cfg = load_config()
    entries = _entries(cfg)
    added, updated = [], []
    for name, username, password in rows:
        name, username = (name or "").strip(), (username or "").strip()
        if not username or not password:
            continue
        i = _find(entries, username)
        # keyring matches usernames case-sensitively: store under the saved spelling
        set_password(username if i is None else entries[i]["username"], password)
        if i is None:
            entries.append({"name": name or username, "username": username})
            added.append(username)
        else:
            updated.append(entries[i]["username"])
    cfg["accounts"] = entries
    save_config(cfg)
    log.info("📥 Accounts imported: %d added, %d updated", len(added), len(updated))
    return added, updated


def rename_active(old: str, new: str) -> None:
    """Settings edits the active account's login: its entry changes username in place."""
    cfg = load_config()
    entries = _entries(cfg)
    i = _find(entries, old) if old else None
    j = _find(entries, new)
    if j is not None and j != i:
        return  # another saved account just becomes the active one; nothing is renamed or deleted
    if i is None:
        if _find(entries, new) is None:
            entries.insert(0, {"name": "Main", "username": new})
    else:
        entries[i]["username"] = new
    cfg["accounts"] = entries
    save_config(cfg)
    if old and old != new:
        _delete_password(old)


def delete_all_passwords() -> None:
    cfg = load_config()
    names = {e["username"] for e in _entries(cfg)}
    if cfg.get("username"):
        names.add(cfg["username"])
    for username in names:
        _delete_password(username)
