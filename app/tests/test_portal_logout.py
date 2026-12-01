"""Internet logout through the 24online client page (verified on the real portal 2026-12-01)."""
from unittest.mock import MagicMock, patch

import pytest
import requests

import portal
from portal import PortalError, logout_form, portal_logout, wait_logged_out

PAGE = """
<form action="/24online/servlet/E24onlineHTTPClient" method="post" name="clientloginform">
<input type="hidden" name="mode" value="191" />
<input type="hidden" name="checkClose" value="0" />
<input type="text" name="username" value="">
<input type="password" name="password" value="">
<input type="hidden" name="loggedinuser" value="user_a" />
<input type=hidden name=username value='user_a'>
<form action="" method="post">
<input type='text' name='username1' value='user_a'>
<button onclick="validateLogout();" type="submit">logout</button>
</form>
<input type=hidden name=saveinfo>
<input type="checkbox" name="remember" value="1">
</form>
"""


def test_logout_form_matches_browser_submit():
    assert logout_form(PAGE) == [
        ("mode", "193"), ("checkClose", "1"), ("username", ""), ("loggedinuser", "user_a"),
        ("username", "user_a"), ("username1", "user_a"), ("saveinfo", ""),
    ]


def _session(page):
    s = MagicMock()
    s.get.return_value = MagicMock(text=page)
    s.post.return_value = MagicMock(status_code=200)
    return s


def test_logout_posts_form_without_password():
    s = _session(PAGE)
    with patch("portal.requests.Session", return_value=s):
        assert portal_logout() is True
    data = s.post.call_args.kwargs["data"]
    assert ("mode", "193") in data
    assert all("pass" not in k.lower() for k, _ in data)
    assert s.post.call_args.kwargs["headers"]["Referer"] == portal.CLIENT_PAGE


def test_logout_when_nobody_logged_in_does_nothing():
    s = _session("<form><input type='text' name='username' value=''></form>")
    with patch("portal.requests.Session", return_value=s):
        assert portal_logout() is False
    s.post.assert_not_called()


def test_logout_network_error():
    s = MagicMock()
    s.get.side_effect = requests.ConnectionError("down")
    with patch("portal.requests.Session", return_value=s):
        with pytest.raises(PortalError):
            portal_logout()


def test_wait_logged_out_true_once_portal_empty():
    with patch("portal.portal_logged_in_user", side_effect=["user_a", PortalError("x"), None]):
        assert wait_logged_out(timeout_s=10, poll_s=1, sleep=lambda _s: None) is True


def test_wait_logged_out_times_out():
    clock = iter(range(0, 100))
    with patch("portal.portal_logged_in_user", return_value="user_a"), \
         patch("portal.time.monotonic", side_effect=lambda: next(clock)):
        assert wait_logged_out(timeout_s=5, poll_s=1, sleep=lambda _s: None) is False
