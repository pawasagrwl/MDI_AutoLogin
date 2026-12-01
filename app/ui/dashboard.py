# ui/dashboard.py
"""Compact dashboard: everything at a glance, colored by meaning.

Pure view: it only renders what the controller (ui/tray.py) hands it and calls
the controller's callbacks. Must only be touched from the Tk thread.
"""
import time
from datetime import date
import tkinter as tk
from typing import Callable, List, Optional, Tuple

import customtkinter as ctk

from config import APP_NAME
from events import Event
from status import Status, data_level, format_gb
from usage import Usage, UsageRow

from .motion import pulse
from .theme import DIVIDER, LEVEL_COLORS, MUTED_TEXT, SURFACE, TEXT, TILE

WIDTH = 380   # starting size (logical px); the user can resize
HEIGHT = 540
MIN_SIZE = (340, 480)  # leaves room for ~3 activity rows even with a wrapped status
PILL_WIDTH = 160  # fits the longest pill label, so toggling never changes widths
MAX_ROWS = 20  # a taller window shows more history
SUB_MAX = 32
KIND_STYLE = {
    "ok": ("✓", LEVEL_COLORS["green"]["subtext"]),
    "warn": ("⚠", LEVEL_COLORS["amber"]["subtext"]),
    "error": ("✕", LEVEL_COLORS["red"]["subtext"]),
    "info": ("○", MUTED_TEXT),
}
MENU_ITEMS = (("Open log file", "open_log"), ("Refresh data", "refresh_data"),
              ("Reset…", "reset"), ("Quit", "quit"))


def _hhmm(ts: float) -> str:
    return time.strftime("%H:%M", time.localtime(ts))


def _ellipsize(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


class Dashboard(ctk.CTkToplevel):
    def __init__(self, master, *, on_toggle_autologin: Callable[[], None], on_login_now: Callable[[], None],
                 on_refresh_data: Callable[[], None], on_toggle_theme: Callable[[], None],
                 on_open_settings: Callable[[], None], on_menu_action: Callable[[str], None],
                 on_open_accounts: Callable[[], None] = lambda: None):
        super().__init__(master, fg_color=SURFACE)
        self.title(APP_NAME)
        self.geometry(f"{WIDTH}x{HEIGHT}")  # explicit size: status text changes never resize the window
        self.minsize(*MIN_SIZE)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._on_menu_action = on_menu_action
        f_small = ctk.CTkFont(size=11)
        f_body = ctk.CTkFont(size=13)

        # ---- status bar ----
        self.status_bar = ctk.CTkFrame(self, corner_radius=0, fg_color=LEVEL_COLORS["grey"]["fill"], width=WIDTH)
        self.status_bar.pack(fill="x")
        # The pill is packed first so it keeps its size; the status text wraps in what is left.
        self.pill = ctk.CTkButton(self.status_bar, text="", width=PILL_WIDTH, height=26, corner_radius=13,
                                  border_width=1, font=ctk.CTkFont(size=12), command=on_toggle_autologin)
        self.pill.pack(side="right", padx=(0, 12))
        left = ctk.CTkFrame(self.status_bar, fg_color="transparent")
        left.pack(side="left", fill="x", expand=True, padx=(14, 6), pady=10)
        wrap = WIDTH - 14 - 6 - PILL_WIDTH - 12
        self.status_title = ctk.CTkLabel(left, text="● Checking…", font=ctk.CTkFont(size=16, weight="bold"),
                                         anchor="w", justify="left", wraplength=wrap)
        self.status_title.pack(fill="x")
        self.status_sub = ctk.CTkLabel(left, text="", font=ctk.CTkFont(size=12), anchor="w", justify="left",
                                       wraplength=wrap)
        self.status_sub.pack(fill="x")
        left.bind("<Configure>", self._rewrap_status)

        # ---- today's data ----
        data = ctk.CTkFrame(self, fg_color="transparent")
        data.pack(fill="x", padx=14, pady=(10, 4))
        head = ctk.CTkFrame(data, fg_color="transparent")
        head.pack(fill="x")
        ctk.CTkLabel(head, text="Today's data", font=f_small, text_color=MUTED_TEXT).pack(side="left")
        self.refresh_btn = ctk.CTkButton(head, text="↻", width=28, height=28, font=f_body, fg_color="transparent",
                                         hover_color=TILE, text_color=MUTED_TEXT, command=on_refresh_data)
        self.refresh_btn.pack(side="right")
        self.data_when = ctk.CTkLabel(head, text="Loading…", font=f_small, text_color=MUTED_TEXT)
        self.data_when.pack(side="right")
        grid = ctk.CTkFrame(data, fg_color="transparent")
        grid.pack(fill="x", pady=(6, 0))
        grid.grid_columnconfigure((0, 1), weight=1, uniform="tile")
        self.down_tile, self.down_value, self.down_of, self.down_bar = self._data_tile(grid, 0, 0, "↓ Download left")
        self.up_tile, self.up_value, self.up_of, self.up_bar = self._data_tile(grid, 0, 1, "↑ Upload left")
        self._shown_fetch: Optional[float] = None  # fetched_at of the numbers on screen
        self.last_value, self.last_sub = self._text_tile(grid, 1, 0, "Last login")
        self.today_value, self.today_sub = self._text_tile(grid, 1, 1, "Today")

        # ---- footer (built here, pinned to the bottom so resizing never hides it) ----
        foot = self.footer = ctk.CTkFrame(self, fg_color="transparent")
        foot.pack(side="bottom", fill="x", padx=12, pady=10)
        ctk.CTkFrame(self, height=1, fg_color=DIVIDER).pack(side="bottom", fill="x")
        btn = dict(height=30, fg_color=TILE, hover_color=DIVIDER, text_color=TEXT, border_width=1,
                   border_color=DIVIDER, font=f_body)
        self.login_btn = ctk.CTkButton(foot, text="Log in now", width=96, command=on_login_now, **btn)
        self.login_btn.pack(side="left")
        self.accounts_btn = ctk.CTkButton(foot, text="Accounts", width=80, command=on_open_accounts, **btn)
        self.accounts_btn.pack(side="left", padx=(6, 0))
        self.menu_btn = ctk.CTkButton(foot, text="⋯", width=34, command=self._open_menu, **btn)
        self.menu_btn.pack(side="right")
        self.settings_btn = ctk.CTkButton(foot, text="⚙", width=34, command=on_open_settings, **btn)
        self.settings_btn.pack(side="right", padx=(0, 6))
        self.theme_btn = ctk.CTkButton(foot, text="☾", width=34, command=on_toggle_theme, **btn)
        self.theme_btn.pack(side="right", padx=(0, 6))

        # ---- recent activity ----
        ctk.CTkFrame(self, height=1, fg_color=DIVIDER).pack(fill="x", pady=(8, 0))
        act = self.activity = ctk.CTkFrame(self, fg_color="transparent")
        act.pack(fill="both", expand=True, padx=14, pady=(8, 6))
        self._act_header = ctk.CTkLabel(act, text="Recent activity", font=f_small, text_color=MUTED_TEXT, anchor="w")
        self._act_header.pack(fill="x")
        self._rows_frame = ctk.CTkFrame(act, fg_color="transparent")
        self._rows_frame.pack(fill="x")
        self.activity_rows: List[ctk.CTkLabel] = [
            ctk.CTkLabel(self._rows_frame, text="", font=f_body, anchor="w", height=20) for _ in range(MAX_ROWS)
        ]
        self._empty_row = ctk.CTkLabel(self._rows_frame, text="Nothing yet", font=f_body,
                                       text_color=MUTED_TEXT, anchor="w", height=20)
        self._events: List[Event] = []
        self._fit_rows = MAX_ROWS  # rows that fit fully in the activity area; updated on resize
        act.bind("<Configure>", self._on_activity_resize)

        self._menu = tk.Menu(self, tearoff=0)
        for label, action in MENU_ITEMS:
            self._menu.add_command(label=label, command=lambda a=action: self._on_menu_action(a))

        self.show_activity([], last_login=None, today=(0, 0))
        self.show_usage(None, unavailable=False)

    # ---- tiles ----
    def _tile(self, parent, row, col, label):
        t = ctk.CTkFrame(parent, fg_color=TILE, corner_radius=8)
        t.grid(row=row, column=col, sticky="nsew", padx=(0 if col == 0 else 4, 4 if col == 0 else 0),
               pady=(0 if row == 0 else 4, 4 if row == 0 else 0))
        ctk.CTkLabel(t, text=label, font=ctk.CTkFont(size=11), text_color=MUTED_TEXT, anchor="w",
                     height=16).pack(fill="x", padx=10, pady=(7, 0))
        return t

    def _data_tile(self, parent, row, col, label):
        t = self._tile(parent, row, col, label)
        value = ctk.CTkLabel(t, text="–", font=ctk.CTkFont(size=18, weight="bold"), anchor="w", height=24)
        value.pack(fill="x", padx=10)
        of = ctk.CTkLabel(t, text="", font=ctk.CTkFont(size=11), text_color=MUTED_TEXT, anchor="w", height=14)
        of.pack(fill="x", padx=10)
        bar = ctk.CTkProgressBar(t, width=10, height=6, corner_radius=3, progress_color=LEVEL_COLORS["grey"]["bar"])
        bar.set(0)
        bar.pack(fill="x", padx=10, pady=(4, 9))
        return t, value, of, bar

    def _text_tile(self, parent, row, col, label):
        t = self._tile(parent, row, col, label)
        value = ctk.CTkLabel(t, text="–", font=ctk.CTkFont(size=15, weight="bold"), anchor="w", height=22)
        value.pack(fill="x", padx=10)
        sub = ctk.CTkLabel(t, text="", font=ctk.CTkFont(size=11), text_color=MUTED_TEXT, anchor="w", height=14)
        sub.pack(fill="x", padx=10, pady=(0, 9))
        return value, sub

    # ---- render ----
    def show_status(self, status: Status, ssid: str, username: str, autologin_on: bool) -> None:
        c = LEVEL_COLORS[status.level]
        self.status_bar.configure(fg_color=c["fill"])
        self.status_title.configure(text=f"● {status.title}", text_color=c["text"])
        self.status_sub.configure(text=_ellipsize(f"{ssid} · {username}", SUB_MAX), text_color=c["subtext"])
        p = LEVEL_COLORS["green" if autologin_on else "amber"]
        self.pill.configure(text="▶ Auto-login on" if autologin_on else "❚❚ Auto-login paused",
                            fg_color=p["fill"], hover_color=p["fill"], border_color=p["bar"], text_color=p["text"])

    def _set_data(self, value, of, bar, row: Optional[UsageRow]):
        level = data_level(row)
        c = LEVEL_COLORS[level]
        value.configure(text=format_gb(row.remaining_mb if row else None),
                        text_color=c["subtext"] if level != "grey" else TEXT)
        of.configure(text=f"of {format_gb(row.allotted_mb)}" if row and row.allotted_mb else "")
        frac = (row.remaining_mb / row.allotted_mb) if level != "grey" else 0.0
        bar.configure(progress_color=c["bar"])
        bar.set(max(0.0, min(1.0, frac)))

    def show_usage(self, usage: Optional[Usage], unavailable: bool) -> None:
        stale = usage is not None and date.fromtimestamp(usage.fetched_at) != date.today()
        if stale:
            usage = None  # yesterday's numbers must never pass for today's
        self._set_data(self.down_value, self.down_of, self.down_bar, usage.download if usage else None)
        self._set_data(self.up_value, self.up_of, self.up_bar, usage.upload if usage else None)
        if usage is not None and usage.fetched_at != self._shown_fetch:
            self._shown_fetch = usage.fetched_at  # fresh numbers: confirm with a pulse
            pulse(self.down_tile, LEVEL_COLORS[data_level(usage.download)]["bar"])
            pulse(self.up_tile, LEVEL_COLORS[data_level(usage.upload)]["bar"])
        if unavailable:
            text = "Data unavailable" + (f" · as of {_hhmm(usage.fetched_at)}" if usage else "")
        elif usage:
            text = f"as of {_hhmm(usage.fetched_at)}"
        elif stale:
            text = "Waiting for today's data"
        else:
            text = "Loading…"
        self.data_when.configure(text=text)

    def show_activity(self, events: List[Event], last_login: Optional[Event], today: Tuple[int, int]) -> None:
        self._events = list(events[:MAX_ROWS])
        self._render_rows()
        if last_login:
            self.last_value.configure(text=_hhmm(last_login.ts))
            self.last_sub.configure(text=f"took {last_login.duration_s:.1f} s" if last_login.duration_s is not None
                                    else "")
        else:
            self.last_value.configure(text="–")
            self.last_sub.configure(text="")
        ok, failed = today
        self.today_value.configure(text=f"{ok} login" + ("" if ok == 1 else "s"))
        self.today_sub.configure(text=f"{failed} failed")

    def _render_rows(self) -> None:
        for row in self.activity_rows:
            row.pack_forget()
        self._empty_row.pack_forget()
        for row, ev in zip(self.activity_rows, self._events[:self._fit_rows]):
            icon, color = KIND_STYLE.get(ev.kind, KIND_STYLE["info"])
            repeat = f" ×{ev.count}" if getattr(ev, "count", 1) > 1 else ""
            row.configure(text=f"{_hhmm(ev.ts)}  {icon} {ev.text}{repeat}", text_color=color)
            row.pack(fill="x")
        if not self._events:
            self._empty_row.pack(fill="x")

    def _on_activity_resize(self, event) -> None:
        """Show only whole rows: a row cut in half by the window edge looks broken."""
        row_h = self.activity_rows[0].winfo_reqheight()
        if event.height <= 1 or row_h <= 1:
            return  # not laid out yet
        fit = max(0, min(MAX_ROWS, (event.height - self._act_header.winfo_reqheight()) // row_h))
        if fit != self._fit_rows:
            self._fit_rows = fit
            self._render_rows()

    def set_login_busy(self, busy: bool) -> None:
        self.login_btn.configure(text="Logging in…" if busy else "Log in now",
                                 state="disabled" if busy else "normal")

    def show_refreshing(self) -> None:
        self.data_when.configure(text="Refreshing…")

    def set_theme_icon(self, dark: bool) -> None:
        self.theme_btn.configure(text="☀" if dark else "☾")

    # ---- window ----
    def _rewrap_status(self, event):
        width = max(60, int(event.width / self._get_window_scaling()))
        for label in (self.status_title, self.status_sub):
            if label.cget("wraplength") != width:
                label.configure(wraplength=width)

    def _open_menu(self):
        x = self.menu_btn.winfo_rootx()
        y = self.menu_btn.winfo_rooty() + self.menu_btn.winfo_height()
        try:
            self._menu.tk_popup(x, y)
        finally:
            self._menu.grab_release()

    def _on_close(self):
        self.withdraw()  # the app keeps running in the tray
