# events.py
"""Recent activity: a small persisted list of plain-language events.

The worker and the tray controller add events; the dashboard shows the newest
ones and the "Today" login counts. Persisted so they survive an app restart.
"""
import json
import logging
import threading
import time
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Literal, Optional, Tuple

from config import app_dir, atomic_write_text

log = logging.getLogger("mdi.events")

Kind = Literal["ok", "warn", "error", "info"]
MERGE_WINDOW_S = 15 * 60  # retries closer than this merge into one "×N" line (same day only)


@dataclass(frozen=True)
class Event:
    ts: float
    kind: Kind
    text: str
    duration_s: Optional[float] = None
    login: bool = False  # True for a login attempt (counted in "Today")
    count: int = 1  # consecutive identical events are merged (retries)


class EventStore:
    def __init__(self, path: Path, max_events: int = 200):
        self.path = Path(path)
        self.max_events = max_events
        self._lock = threading.Lock()
        self._subs: List[Callable[[Event], None]] = []
        self._events: List[Event] = self._load()

    def _load(self) -> List[Event]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                raise ValueError("not a list")
            known = set(Event.__dataclass_fields__)
            events = [Event(**{k: v for k, v in item.items() if k in known}) for item in raw]
        except FileNotFoundError:
            return []
        except Exception as e:
            log.warning("Activity file unreadable, starting empty: %s", e)
            return []
        return events[-self.max_events:]

    def add(self, kind: Kind, text: str, *, duration_s: Optional[float] = None,
            login: bool = False, ts: Optional[float] = None) -> Event:
        ev = Event(ts=time.time() if ts is None else ts, kind=kind, text=text,
                   duration_s=duration_s, login=login)
        with self._lock:
            last = self._events[-1] if self._events else None
            if (last and (last.kind, last.text, last.login) == (kind, text, login)
                    and 0 <= ev.ts - last.ts <= MERGE_WINDOW_S
                    and datetime.fromtimestamp(ev.ts).date() == datetime.fromtimestamp(last.ts).date()):
                ev = replace(last, ts=ev.ts, count=last.count + 1,
                             duration_s=duration_s if duration_s is not None else last.duration_s)
                self._events[-1] = ev
            else:
                self._events.append(ev)
            self._events.sort(key=lambda e: e.ts)
            del self._events[:-self.max_events]
            try:
                atomic_write_text(self.path, json.dumps([asdict(e) for e in self._events]))
            except OSError as e:
                log.warning("Could not save activity: %s", e)
            subs = list(self._subs)
        for cb in subs:
            try:
                cb(ev)
            except Exception:
                log.exception("Activity subscriber failed")
        return ev

    def recent(self, n: int = 8) -> List[Event]:
        with self._lock:
            return list(reversed(self._events[-n:]))

    def today_counts(self, now: Optional[float] = None) -> Tuple[int, int]:
        day = datetime.fromtimestamp(time.time() if now is None else now).date()
        ok = failed = 0
        with self._lock:
            for e in self._events:
                if e.login and datetime.fromtimestamp(e.ts).date() == day:
                    if e.kind == "ok":
                        ok += e.count
                    else:
                        failed += e.count
        return ok, failed

    def last_login(self) -> Optional[Event]:
        with self._lock:
            for e in reversed(self._events):
                if e.kind == "ok" and e.login:
                    return e
        return None

    def subscribe(self, cb: Callable[[Event], None]) -> Callable[[], None]:
        with self._lock:
            self._subs.append(cb)

        def _unsubscribe():
            with self._lock:
                if cb in self._subs:
                    self._subs.remove(cb)

        return _unsubscribe


def default_event_store() -> EventStore:
    return EventStore(app_dir() / "events.json")
