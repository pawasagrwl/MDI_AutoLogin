"""Tests for usage.py: reading today's data limits from the 24online account page."""
import pytest
import requests

import usage
from usage import Usage, UsageError, fetch_usage, parse_size_mb, parse_usage


def _page(header, rows):
    """Account status page shaped like the real one (layout table wrapping data tables)."""
    head = "".join(f"<td>{h}</td>" for h in header)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return (
        "<html><body><table><tr><td>"
        "<table><tr><td>Account No</td><td>A1</td></tr></table>"
        f"<table><tr>{head}</tr>{body}</table>"
        "</td></tr></table></body></html>"
    )


STD_HEADER = ["Resource", "Allotted", "Used [Accountwise]", "Remaining"]
OWNER_PAGE = _page(STD_HEADER, [
    ["Cycle Time (HH:mm)", "N.A", "N.A", "N.A"],
    ["Cycle Upload Data Transfer", "15.00 GB", "968.61 MB", "14.05 GB"],
    ["Cycle Download Data Transfer", "15.00 GB", "7.61 GB", "7.39 GB"],
    ["Cycle Total Data Transfer", "N.A", "N.A", "N.A"],
])


def test_parse_size_variants():
    assert parse_size_mb("15.00 GB") == pytest.approx(15360.0)
    assert parse_size_mb("968.61 MB") == pytest.approx(968.61)
    assert parse_size_mb("512 KB") == pytest.approx(0.5)
    assert parse_size_mb("7.39GB") == pytest.approx(7567.36)
    assert parse_size_mb("N.A") is None
    assert parse_size_mb("Unlimited") is None
    assert parse_size_mb("") is None


def test_parse_usage_real_numbers():
    u = parse_usage(OWNER_PAGE)
    assert u.download.allotted_mb == pytest.approx(15360.0)
    assert u.download.used_mb == pytest.approx(7792.64)
    assert u.download.remaining_mb == pytest.approx(7567.36)
    assert u.upload.used_mb == pytest.approx(968.61)
    assert u.upload.remaining_mb == pytest.approx(14387.2)


def test_parse_usage_finds_columns_by_header():
    page = _page(["Resource", "Used", "Remaining", "Allotted"], [
        ["Cycle Download Data Transfer", "7.61 GB", "7.39 GB", "15.00 GB"],
    ])
    d = parse_usage(page).download
    assert d.allotted_mb == pytest.approx(15360.0)
    assert d.used_mb == pytest.approx(7792.64)
    assert d.remaining_mb == pytest.approx(7567.36)


def test_parse_usage_missing_upload_row():
    page = _page(STD_HEADER, [["Cycle Download Data Transfer", "15.00 GB", "7.61 GB", "7.39 GB"]])
    u = parse_usage(page)
    assert u.download is not None
    assert u.upload is None


def test_parse_usage_no_table_returns_none():
    assert parse_usage("<html><body>Please login</body></html>") is None
    assert parse_usage("") is None


class _Resp:
    def __init__(self, text, status=200):
        self.text, self.status_code = text, status


class _FakeSession:
    def __init__(self, login_text="<html>ok</html>", status_text=OWNER_PAGE, exc=None):
        self.headers = {}
        self.login_text, self.status_text, self.exc = login_text, status_text, exc
        self.gets, self.posts = [], []

    def get(self, url, **kw):
        self.gets.append(url)
        if self.exc:
            raise self.exc
        return _Resp(self.status_text if "redirectaccountstatus" in url else "<html>login</html>")

    def post(self, url, data=None, **kw):
        self.posts.append((url, data))
        return _Resp(self.login_text)

    def close(self):
        pass


def _use(monkeypatch, *sessions):
    it = iter(sessions)
    monkeypatch.setattr(usage.requests, "Session", lambda: next(it))
    monkeypatch.setattr(usage.time, "sleep", lambda s: None)


def test_fetch_usage_returns_usage(monkeypatch):
    s = _FakeSession()
    _use(monkeypatch, s)
    u = fetch_usage("alice", "pw")
    assert isinstance(u, Usage)
    assert u.download.remaining_mb == pytest.approx(7567.36)
    assert s.posts[0][1]["username"] == "alice"


def test_fetch_usage_rejected_login_raises_without_password(monkeypatch):
    bad = _FakeSession(
        login_text="<script>alert('Invalid username or password for secret-pw');</script>",
        status_text="<html>Session expired</html>",
    )
    _use(monkeypatch, bad)
    with pytest.raises(UsageError) as e:
        fetch_usage("alice", "secret-pw")
    assert "Invalid username or password" in str(e.value)
    assert "secret-pw" not in str(e.value)


def test_fetch_usage_timeout_raises_usage_error(monkeypatch):
    a = _FakeSession(exc=requests.Timeout("slow"))
    b = _FakeSession(exc=requests.Timeout("slow"))
    _use(monkeypatch, a, b)
    with pytest.raises(UsageError):
        fetch_usage("alice", "pw")
    assert a.gets and b.gets  # retried once with a fresh session


def test_logout_only_follows_myaccount_links(monkeypatch):
    page = OWNER_PAGE.replace(
        "</body>",
        '<a href="/24online/servlet/E24onlineHTTPClient?mode=193">Logout</a>'
        '<a href="/24online/myaccount/logout.do">Logout</a></body>',
    )
    s = _FakeSession(status_text=page)
    _use(monkeypatch, s)
    fetch_usage("alice", "pw")
    assert any("/myaccount/logout.do" in u for u in s.gets)
    assert not any("E24onlineHTTPClient" in u for u in s.gets)
