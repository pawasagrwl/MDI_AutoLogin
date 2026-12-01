"""Which account the 24online portal says this laptop is logged in as."""
from unittest.mock import MagicMock, patch

import pytest
import requests

from portal import PortalError, parse_logged_in_user, portal_logged_in_user


@pytest.mark.parametrize("html,expected", [
    ('<input type="hidden" name="loggedinuser" value="user_a" />', "user_a"),
    ("<input type=hidden name=loggedinuser value='user_b'>", "user_b"),
    ('<INPUT TYPE="hidden" NAME="loggedinuser" VALUE="user_c">', "user_c"),
    ('<input type="hidden" name="loggedinuser" value="" />', None),
    ('<form><input type="text" name="username" value=""></form>', None),
    ("", None),
])
def test_parse_logged_in_user(html, expected):
    assert parse_logged_in_user(html) == expected


def test_portal_logged_in_user_reads_client_page():
    resp = MagicMock(status_code=200, text='<form><input type="hidden" name="loggedinuser" value="me"></form>')
    with patch("portal.requests.get", return_value=resp) as get:
        assert portal_logged_in_user() == "me"
    assert get.call_args.kwargs["verify"] is False


def test_network_error_is_portal_error():
    with patch("portal.requests.get", side_effect=requests.ConnectionError("down")):
        with pytest.raises(PortalError):
            portal_logged_in_user()
