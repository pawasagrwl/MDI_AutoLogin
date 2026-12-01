"""Tests for events.py: the persisted Recent activity list."""
import threading
from datetime import datetime

from events import EventStore


def _ts(y, mo, d, h, mi):
    return datetime(y, mo, d, h, mi).timestamp()


def test_add_and_recent_newest_first(tmp_path):
    st = EventStore(tmp_path / "events.json")
    st.add("ok", "Logged in", ts=1.0)
    st.add("warn", "Retrying", ts=2.0)
    assert [e.text for e in st.recent()] == ["Retrying", "Logged in"]


def test_persists_across_instances(tmp_path):
    p = tmp_path / "events.json"
    EventStore(p).add("ok", "Logged in", duration_s=1.7, login=True, ts=5.0)
    e = EventStore(p).recent()[0]
    assert (e.kind, e.text, e.duration_s, e.login, e.ts) == ("ok", "Logged in", 1.7, True, 5.0)


def test_caps_at_max_events(tmp_path):
    st = EventStore(tmp_path / "events.json", max_events=5)
    for i in range(12):
        st.add("info", f"e{i}", ts=float(i))
    assert [e.text for e in st.recent(10)] == ["e11", "e10", "e9", "e8", "e7"]
    assert len(EventStore(tmp_path / "events.json", max_events=5).recent(10)) == 5


def test_today_counts_ignore_yesterday(tmp_path):
    st = EventStore(tmp_path / "events.json")
    st.add("ok", "Logged in", login=True, ts=_ts(2026, 12, 1, 23, 59))
    st.add("error", "Wrong password", login=True, ts=_ts(2026, 12, 1, 23, 58))
    st.add("ok", "Logged in", login=True, ts=_ts(2026, 12, 2, 0, 1))
    st.add("warn", "Portal not reachable, retrying", login=True, ts=_ts(2026, 12, 2, 0, 2))
    st.add("info", "Left MDI Wi-Fi", ts=_ts(2026, 12, 2, 0, 3))
    assert st.today_counts(now=_ts(2026, 12, 2, 9, 0)) == (1, 1)


def test_last_login_skips_non_login_ok(tmp_path):
    st = EventStore(tmp_path / "events.json")
    st.add("ok", "Logged in", login=True, duration_s=1.2, ts=1.0)
    st.add("ok", "Already online", ts=2.0)
    assert st.last_login().ts == 1.0
    assert EventStore(tmp_path / "other.json").last_login() is None


def test_corrupt_file_starts_empty(tmp_path):
    p = tmp_path / "events.json"
    p.write_text('{"not": "a list"', encoding="utf-8")
    st = EventStore(p)
    assert st.recent() == []
    st.add("info", "x", ts=1.0)
    assert len(EventStore(p).recent()) == 1


def test_concurrent_adds_are_all_kept(tmp_path):
    st = EventStore(tmp_path / "events.json", max_events=500)

    def worker(n):
        for i in range(25):
            st.add("info", f"{n}-{i}")

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(st.recent(1000)) == 200
    assert len(EventStore(tmp_path / "events.json", max_events=500).recent(1000)) == 200


def test_subscriber_called_and_exception_isolated(tmp_path):
    st = EventStore(tmp_path / "events.json")
    seen = []

    def boom(_e):
        raise RuntimeError("subscriber bug")

    st.subscribe(boom)
    unsub = st.subscribe(seen.append)
    st.add("ok", "Logged in")
    assert [e.text for e in seen] == ["Logged in"]
    unsub()
    st.add("ok", "Again")
    assert len(seen) == 1
