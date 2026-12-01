# accounts_csv.py
"""Read accounts (name, username, password) from a CSV. Shared with data_probe.py.

Columns: name, username, password. A header row is optional; if present, columns are
matched by their header names, in any order. Headerless files: 3+ columns = name,
username, password; 2 columns = username, password. Delimiter: comma, tab or
semicolon. Blank lines and lines starting with # are skipped. An unquoted delimiter
inside a last-column password is glued back.

Skipped lines are reported as (line number, reason) — never with cell contents, so a
password can't end up on screen or in a log.
"""
import csv
import io
from pathlib import Path
from typing import List, Tuple

Row = Tuple[str, str, str]
Skip = Tuple[int, str]

NOT_ENOUGH_COLUMNS = "not enough columns"
EMPTY = "username or password is empty"
DUPLICATE = "duplicate username"

_USER_HEADERS = ("username", "userid", "user", "login", "loginid")


def _read_text(path: Path) -> str:
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "cp1252"):  # Excel may save CSV as either
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("utf-8", errors="replace")


def read_accounts_csv(path: Path) -> Tuple[List[Row], List[Skip]]:
    text = _read_text(path)
    first = next((ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")), "")
    delim = next((d for d in (",", "\t", ";") if d in first), ",")
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))

    cols = None  # (name_idx, user_idx, pwd_idx)
    accounts: List[Row] = []
    skipped: List[Skip] = []
    seen = set()
    for n, row in enumerate(rows, 1):
        row = [c.strip() for c in row]
        if not any(row) or row[0].startswith("#"):
            continue
        low = [c.lower() for c in row]
        if cols is None:
            user_i = next((i for i, c in enumerate(low) if c.replace(" ", "") in _USER_HEADERS), None)
            pwd_i = next((i for i, c in enumerate(low) if c.startswith(("pass", "pswd", "pwd"))), None)
            if user_i is not None and pwd_i is not None:  # header row
                name_i = next((i for i, c in enumerate(low) if c.startswith("name")), None)
                cols = (name_i, user_i, pwd_i)
                continue
            cols = (0, 1, 2) if len(row) >= 3 else (None, 0, 1)
        name_i, user_i, pwd_i = cols
        if len(row) <= max(user_i, pwd_i):
            skipped.append((n, NOT_ENOUGH_COLUMNS))
            continue
        user = row[user_i]
        pwd_is_last = pwd_i == max(i for i in cols if i is not None)
        pwd = delim.join(row[pwd_i:]) if pwd_is_last else row[pwd_i]
        name = row[name_i] if name_i is not None and name_i < len(row) else ""
        if not user or not pwd:
            skipped.append((n, EMPTY))
            continue
        if user.lower() in seen:
            skipped.append((n, DUPLICATE))
            continue
        seen.add(user.lower())
        accounts.append((name, user, pwd))
    return accounts, skipped
