# portal.py
"""What the 24online captive portal says about this laptop.

The portal's client page carries <input type="hidden" name="loggedinuser" value="…">
while this device is logged in (verified 2026-12-01); the field is absent when not.
No credentials are sent.
"""
import time
from html.parser import HTMLParser
from typing import Callable, List, Optional, Tuple

import requests
import urllib3

from config import DEFAULT_LOGIN_URL

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

CLIENT_PAGE = "https://172.16.16.16/24online/webpages/client.jsp"
LOGIN_POST = DEFAULT_LOGIN_URL
_SKIP_TYPES = ("submit", "button", "checkbox", "radio", "password", "image", "reset", "file")


class PortalError(Exception):
    """The portal page could not be read."""


class _Inputs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.values = {}

    def handle_starttag(self, tag, attrs):
        if tag == "input":
            a = dict(attrs)
            if a.get("name"):
                self.values.setdefault(a["name"].lower(), a.get("value") or "")


def parse_logged_in_user(page: str) -> Optional[str]:
    p = _Inputs()
    p.feed(page or "")
    return p.values.get("loggedinuser", "").strip() or None


def portal_logged_in_user(timeout: float = 6.0) -> Optional[str]:
    try:
        r = requests.get(CLIENT_PAGE, verify=False, timeout=timeout)
    except requests.RequestException as e:
        raise PortalError(type(e).__name__) from e
    if not 200 <= r.status_code < 300 or "<form" not in (r.text or "").lower():
        # an error or truncated page is "unknown", never "nobody logged in"
        raise PortalError(f"unexpected page (HTTP {r.status_code})")
    return parse_logged_in_user(r.text)


class _FormPairs(HTMLParser):
    """Inputs from the first <form> on, in page order, as the browser submitted them in the verified
    logout (the logout button sits in a nested form, which browsers ignore)."""

    def __init__(self):
        super().__init__()
        self.pairs: List[Tuple[str, str]] = []
        self._in_form = False

    def handle_starttag(self, tag, attrs):
        if tag == "form":
            self._in_form = True
            return
        if tag != "input" or not self._in_form:
            return
        a = dict(attrs)
        name = a.get("name")
        if not name or (a.get("type") or "text").lower() in _SKIP_TYPES or "pass" in name.lower():
            return
        self.pairs.append((name, a.get("value") or ""))


def logout_form(page: str) -> List[Tuple[str, str]]:
    p = _FormPairs()
    p.feed(page or "")
    override = {"mode": "193", "checkClose": "1"}
    return [(k, override.get(k, v)) for k, v in p.pairs]


def portal_logout(timeout: float = 10.0) -> bool:
    """Log this laptop out of the internet. False if nobody was logged in. Never sends a password."""
    s = requests.Session()
    s.headers["User-Agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
    try:
        page = s.get(CLIENT_PAGE, verify=False, timeout=timeout).text
        if parse_logged_in_user(page) is None:
            return False
        r = s.post(LOGIN_POST, data=logout_form(page), verify=False, timeout=timeout, allow_redirects=True,
                   headers={"Referer": CLIENT_PAGE, "Origin": "https://172.16.16.16"})
        return 200 <= r.status_code < 300
    except requests.RequestException as e:
        raise PortalError(type(e).__name__) from e
    finally:
        s.close()


def wait_logged_out(timeout_s: float = 25.0, poll_s: float = 1.0,
                    sleep: Callable[[float], None] = time.sleep) -> bool:
    """Poll until the portal shows nobody logged in (the cut-off lands ~8-10 s after logout)."""
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            if portal_logged_in_user() is None:
                return True
        except PortalError:
            pass  # unknown: keep waiting
        if time.monotonic() >= deadline:
            return False
        sleep(poll_s)
