# usage.py
"""Today's data limits from the 24online "My Account" page.

Signs in to the account page (separate from the internet login), reads the
"Cycle Upload/Download Data Transfer" rows and signs out of the account page.
Columns are located by their header text, because the column layout differs
between accounts.
"""
import html
import logging
import re
import time
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Optional

import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
log = logging.getLogger("mdi.usage")

HOST = "https://172.16.16.16"
BASE = HOST + "/24online"
LOGIN_PAGE = BASE + "/myaccountloginpage/myaccountlogin.do?profileName=null"
LOGIN_POST = BASE + "/servlet/MyAccountManager"
STATUS_PAGE = BASE + "/myaccount/redirectaccountstatus.do?profileName=null"

DOWNLOAD_LABEL = "cycle download data transfer"
UPLOAD_LABEL = "cycle upload data transfer"
_UNITS = {"kb": 1 / 1024, "mb": 1.0, "gb": 1024.0, "tb": 1024.0 * 1024}


class UsageError(Exception):
    """Reading the account page failed. The message is safe to show the user."""


@dataclass(frozen=True)
class UsageRow:
    allotted_mb: Optional[float]
    used_mb: Optional[float]
    remaining_mb: Optional[float]


@dataclass(frozen=True)
class Usage:
    download: Optional[UsageRow]
    upload: Optional[UsageRow]
    fetched_at: float


def parse_size_mb(text: str) -> Optional[float]:
    m = re.fullmatch(r"\s*([\d,]*\.?\d+)\s*(kb|mb|gb|tb)\s*", text or "", re.I)
    if not m:
        return None
    return float(m.group(1).replace(",", "")) * _UNITS[m.group(2).lower()]


class _Rows(HTMLParser):
    """Every table row as a list of cell texts, in document order (nested tables ok)."""

    def __init__(self):
        super().__init__()
        self.rows = []
        self._stack = []  # open rows: [cells, current_cell_chunks_or_None]

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._stack.append([[], None])
        elif tag in ("td", "th") and self._stack:
            self._stack[-1][1] = []

    def handle_endtag(self, tag):
        if not self._stack:
            return
        top = self._stack[-1]
        if tag in ("td", "th") and top[1] is not None:
            top[0].append(re.sub(r"\s+", " ", "".join(top[1])).strip())
            top[1] = None
        elif tag == "tr":
            self._stack.pop()
            if any(top[0]):
                self.rows.append(top[0])

    def handle_data(self, data):
        if self._stack and self._stack[-1][1] is not None:
            self._stack[-1][1].append(data)


def _header_map(row) -> Optional[dict]:
    cols = {}
    for i, cell in enumerate(row):
        low = cell.strip().lower()
        for key in ("allotted", "used", "remaining"):
            if low.startswith(key) and key not in cols:
                cols[key] = i
    return cols if len(cols) == 3 else None


def _find_row(rows, label) -> Optional[UsageRow]:
    for idx, row in enumerate(rows):
        if not row or row[0].strip().lower() != label:
            continue
        for prev in reversed(rows[:idx]):
            cols = _header_map(prev)
            if cols:
                cell = lambda k: row[cols[k]] if cols[k] < len(row) else ""
                return UsageRow(
                    allotted_mb=parse_size_mb(cell("allotted")),
                    used_mb=parse_size_mb(cell("used")),
                    remaining_mb=parse_size_mb(cell("remaining")),
                )
        return None
    return None


def parse_usage(page: str) -> Optional[Usage]:
    p = _Rows()
    p.feed(page or "")
    download = _find_row(p.rows, DOWNLOAD_LABEL)
    upload = _find_row(p.rows, UPLOAD_LABEL)
    if download is None and upload is None:
        return None
    return Usage(download=download, upload=upload, fetched_at=time.time())


def page_message(page: str, limit: int = 160, redact: Optional[str] = None) -> str:
    """Short human-readable text of a portal page (alert messages first)."""
    if not page:
        return ""
    alerts = " ".join(m.group(2) for m in re.finditer(r"""alert\s*\(\s*(['"])(.*?)\1""", page, re.I | re.S))
    s = re.sub(r"(?is)<(script|style)\b.*?</\1\s*>", " ", page)
    s = re.sub(r"(?s)<!--.*?-->|<[^>]+>", " ", s)
    s = re.sub(r"\s+", " ", html.unescape(alerts + " " + s)).strip()
    if redact:
        s = s.replace(redact, "***")  # before shortening, so no partial secret survives
    return s[:limit] + ("…" if len(s) > limit else "")


def _logout(session, page: str, timeout: float):
    """Sign out of the account page only. Never follows the internet-portal logout."""
    for m in re.finditer(r"""(?:href|location(?:\.href)?)\s*=\s*['"]([^'"]*logout[^'"]*)['"]""", page, re.I):
        url = m.group(1)
        if "/myaccount/" not in url:
            continue
        if url.startswith("/"):
            url = HOST + url
        elif not url.startswith("http"):
            url = BASE + "/myaccount/" + url
        try:
            session.get(url, verify=False, timeout=timeout)
        except requests.RequestException:
            pass
        return


def fetch_usage(username: str, password: str, timeout: float = 10.0) -> Usage:
    """Sign in to the account page and read today's usage. Raises UsageError."""
    last_err = None
    for attempt in range(2):
        s = requests.Session()
        s.headers["User-Agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
        try:
            s.get(LOGIN_PAGE, verify=False, timeout=timeout)
            form = {
                "mode": "1", "logintype": "2", "nasip": "127.0.0.1",
                "ignorecaptiveportalprofile": "", "pageid": "173",
                "username": username, "password": password, "saveinfo": "",
                "loginotp": "false", "logincaptcha": "false",
                "registeruserotp": "false", "registercaptcha": "false",
            }
            r = s.post(LOGIN_POST, data=form, verify=False, timeout=timeout, allow_redirects=True)
            st = s.get(STATUS_PAGE, verify=False, timeout=timeout)
            result = parse_usage(st.text)
            if result is not None:
                _logout(s, st.text, timeout)
                return result
            reason = page_message(r.text, redact=password) or f"HTTP {r.status_code}, no usage table"
            raise UsageError(f"Account page login rejected: {reason}")
        except requests.RequestException as e:
            last_err = UsageError(f"Account page not reachable ({type(e).__name__})")
            if attempt == 0:
                time.sleep(2)
        finally:
            s.close()
    raise last_err
