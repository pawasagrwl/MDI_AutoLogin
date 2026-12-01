# ui/accounts_window.py
"""Accounts window: every saved account's data left today, side by side.

Pure view, like the dashboard: renders what the controller (ui/tray.py) hands it and
calls its callbacks. Must only be touched from the Tk thread.
"""
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Literal, Optional

import customtkinter as ctk

from accounts import Account
from config import APP_NAME
from status import data_level, format_gb
from usage import Usage

from .messages import ask_yes_no
from .motion import pulse
from .theme import DIVIDER, LEVEL_COLORS, MUTED_TEXT, SURFACE, TEXT, TILE

State = Literal["idle", "checking", "ok", "failed"]


@dataclass
class Card:
    frame: ctk.CTkFrame
    name_label: ctk.CTkLabel
    user_label: ctk.CTkLabel
    laptop_pill: ctk.CTkLabel
    down_value: ctk.CTkLabel
    down_of: ctk.CTkLabel
    state_label: ctk.CTkLabel
    down_bar: ctk.CTkProgressBar
    up_value: ctk.CTkLabel
    remove_btn: ctk.CTkButton
    account: Account = None
    usage: Optional[Usage] = field(default=None)
    use_btn: Optional[ctk.CTkButton] = None


class AccountsWindow(ctk.CTkToplevel):
    def __init__(self, master, *, on_refresh: Callable[[], None],
                 on_add: Callable[[str, str, str], Optional[str]],
                 on_remove: Callable[[str], None], on_import: Callable[[], None],
                 on_use: Callable[[str], None] = lambda _u: None):
        super().__init__(master, fg_color=SURFACE)
        self.title("Accounts")
        self.geometry("400x480")
        self.minsize(340, 360)
        self._on_add, self._on_remove, self._on_use = on_add, on_remove, on_use
        self.cards: Dict[str, Card] = {}
        self._laptop_user: Optional[str] = None
        self._active = ""
        self._switching: Optional[str] = None  # username a switch is moving to
        f_small = ctk.CTkFont(size=11)
        f_body = ctk.CTkFont(size=13)
        btn = dict(height=30, fg_color=TILE, hover_color=DIVIDER, text_color=TEXT, border_width=1,
                   border_color=DIVIDER, font=f_body)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", padx=14, pady=(12, 4))
        self.header_label = ctk.CTkLabel(head, text="Today's data", font=f_small, text_color=MUTED_TEXT, anchor="w")
        self.header_label.pack(side="left")
        self.refresh_btn = ctk.CTkButton(head, text="↻", width=28, height=28, font=f_body, fg_color="transparent",
                                         hover_color=TILE, text_color=MUTED_TEXT, command=on_refresh)
        self.refresh_btn.pack(side="right")

        # bottom area first, so it stays visible when the window is short
        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.pack(side="bottom", fill="x", padx=12, pady=(4, 12))
        row = ctk.CTkFrame(bottom, fg_color="transparent")
        row.pack(fill="x")
        self.add_btn = ctk.CTkButton(row, text="+ Add account", width=120, command=self.open_add_form, **btn)
        self.add_btn.pack(side="left")
        self.import_btn = ctk.CTkButton(row, text="Import CSV…", width=110, command=on_import, **btn)
        self.import_btn.pack(side="left", padx=(6, 0))

        self.add_form = ctk.CTkFrame(bottom, fg_color=TILE, corner_radius=8)
        entry = dict(height=28, font=f_body)
        self.ent_name = ctk.CTkEntry(self.add_form, placeholder_text="Name (optional)", **entry)
        self.ent_user = ctk.CTkEntry(self.add_form, placeholder_text="Username", **entry)
        self.ent_pwd = ctk.CTkEntry(self.add_form, placeholder_text="Password", show="•", **entry)
        for e in (self.ent_name, self.ent_user, self.ent_pwd):
            e.pack(fill="x", padx=10, pady=(8, 0))
        self.ent_pwd.bind("<Return>", lambda _e: self._submit_add())
        self.form_error = ctk.CTkLabel(self.add_form, text="", font=f_small, anchor="w",
                                       text_color=LEVEL_COLORS["red"]["subtext"])
        self.form_error.pack(fill="x", padx=10)
        frow = ctk.CTkFrame(self.add_form, fg_color="transparent")
        frow.pack(fill="x", padx=10, pady=(0, 10))
        ctk.CTkButton(frow, text="Save", width=80, command=self._submit_add, **btn).pack(side="right")
        ctk.CTkButton(frow, text="Cancel", width=80, command=self.close_add_form, **btn).pack(side="right", padx=(0, 6))

        self.summary_label = ctk.CTkLabel(bottom, text="", font=f_small, text_color=MUTED_TEXT, anchor="w",
                                          justify="left", wraplength=360)

        self.list_frame = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.list_frame.pack(fill="both", expand=True, padx=8)

    # ---- cards ----
    def show_accounts(self, accounts: List[Account], active: str) -> None:
        old = self.cards
        self.cards = {}
        self._active = active or ""
        for c in old.values():
            c.frame.destroy()
        for acc in accounts:
            card = self._make_card(acc, active)
            prev = old.get(acc.username)
            if prev and prev.usage is not None:
                self.show_card(acc.username, prev.usage, "ok")
        self.show_laptop_user(self._laptop_user)
        self.show_switching(self._switching)

    def _make_card(self, acc: Account, active: str) -> Card:
        f = ctk.CTkFrame(self.list_frame, fg_color=TILE, corner_radius=8)
        f.pack(fill="x", padx=4, pady=4)
        top = ctk.CTkFrame(f, fg_color="transparent")
        top.pack(fill="x", padx=10, pady=(8, 0))
        name = ctk.CTkLabel(top, text=acc.name, font=ctk.CTkFont(size=14, weight="bold"), anchor="w", height=20)
        name.pack(side="left")
        is_active = acc.username.lower() == (active or "").lower()
        user = ctk.CTkLabel(top, text=acc.username + ("  · auto-login" if is_active else ""),
                            font=ctk.CTkFont(size=11), text_color=MUTED_TEXT, anchor="w", height=20)
        user.pack(side="left", padx=(8, 0))
        g = LEVEL_COLORS["green"]
        pill = ctk.CTkLabel(top, text=" This laptop ", font=ctk.CTkFont(size=11), corner_radius=9, height=18,
                            fg_color=g["fill"], text_color=g["text"])

        mid = ctk.CTkFrame(f, fg_color="transparent")
        mid.pack(fill="x", padx=10, pady=(2, 0))
        down = ctk.CTkLabel(mid, text="–", font=ctk.CTkFont(size=17, weight="bold"), anchor="w", height=24)
        down.pack(side="left")
        down_of = ctk.CTkLabel(mid, text="", font=ctk.CTkFont(size=11), text_color=MUTED_TEXT, anchor="w", height=24)
        down_of.pack(side="left", padx=(6, 0))
        state = ctk.CTkLabel(mid, text="", font=ctk.CTkFont(size=11), text_color=MUTED_TEXT, height=24)
        state.pack(side="right")

        bar = ctk.CTkProgressBar(f, width=10, height=6, corner_radius=3, progress_color=LEVEL_COLORS["grey"]["bar"])
        bar.set(0)
        bar.pack(fill="x", padx=10, pady=(2, 0))

        bot = ctk.CTkFrame(f, fg_color="transparent")
        bot.pack(fill="x", padx=10, pady=(2, 8))
        up = ctk.CTkLabel(bot, text="↑ –", font=ctk.CTkFont(size=11), text_color=MUTED_TEXT, anchor="w", height=22)
        up.pack(side="left")
        remove = ctk.CTkButton(bot, text="✕", width=28, height=28, fg_color="transparent", hover_color=DIVIDER,
                               text_color=MUTED_TEXT, font=ctk.CTkFont(size=12),
                               command=lambda a=acc: self._confirm_remove(a),
                               state="disabled" if is_active else "normal")
        if not is_active:  # the active account can't be removed; no dead button on its card
            remove.pack(side="right")
        use = ctk.CTkButton(bot, text="Use", width=56, height=28, fg_color="transparent", hover_color=DIVIDER,
                            text_color=TEXT, border_width=1, border_color=DIVIDER, font=ctk.CTkFont(size=12),
                            command=lambda u=acc.username: self._on_use(u))
        card = Card(f, name, user, pill, down, down_of, state, bar, up, remove, account=acc, use_btn=use)
        self.cards[acc.username] = card
        return card

    def show_card(self, username: str, usage: Optional[Usage], state: State, when: Optional[float] = None) -> None:
        card = self.cards.get(username)
        if card is None:
            return  # removed meanwhile
        if usage is not None:
            card.usage = usage
        shown = card.usage
        row = shown.download if shown else None
        level = data_level(row)
        c = LEVEL_COLORS[level]
        card.down_value.configure(text=format_gb(row.remaining_mb if row else None),
                                  text_color=c["subtext"] if level != "grey" else TEXT)
        card.down_of.configure(text=f"left of {format_gb(row.allotted_mb)}" if row and row.allotted_mb else "")
        card.down_bar.configure(progress_color=c["bar"])
        card.down_bar.set(max(0.0, min(1.0, row.remaining_mb / row.allotted_mb)) if level != "grey" else 0.0)
        if state == "ok" and usage is not None:
            pulse(card.frame, c["bar"])  # fresh numbers: confirm with a pulse
        up = shown.upload if shown else None
        card.up_value.configure(text=f"↑ {format_gb(up.remaining_mb if up else None)} left")
        if state == "checking":
            card.state_label.configure(text="Checking…", text_color=MUTED_TEXT)
        elif state == "failed":
            card.state_label.configure(text="Sign-in failed", text_color=LEVEL_COLORS["red"]["subtext"])
        else:
            card.state_label.configure(text="")

    def show_laptop_user(self, username: Optional[str]) -> None:
        self._laptop_user = username
        for u, card in self.cards.items():
            if username and u.lower() == username.lower():
                card.laptop_pill.pack(side="right")
            else:
                card.laptop_pill.pack_forget()
        self._update_use_buttons()

    def _update_use_buttons(self) -> None:
        """Use on every card but the one this laptop is on (or, if unknown, the active one)."""
        here = (self._laptop_user or self._active or "").lower()
        for u, card in self.cards.items():
            b = card.use_btn
            if u.lower() == here:
                b.pack_forget()
            elif not b.winfo_manager():
                if card.remove_btn.winfo_manager():
                    b.pack(side="right", padx=(0, 4), before=card.remove_btn)
                else:
                    b.pack(side="right")
            b.configure(state="disabled" if self._switching else "normal")

    def show_switching(self, username: Optional[str]) -> None:
        """A switch to `username` is running (None: none is)."""
        self._switching = username
        self._update_use_buttons()
        for u, card in self.cards.items():
            if username and u.lower() == username.lower():
                card.state_label.configure(text="Switching…", text_color=MUTED_TEXT)
            elif card.state_label.cget("text") == "Switching…":
                card.state_label.configure(text="")
        if username:
            card = self.cards.get(username)
            self.show_header(f"Switching to {card.account.name if card else username}…")

    def show_header(self, text: str) -> None:
        self.header_label.configure(text=text)

    def show_summary(self, text: str) -> None:
        self.summary_label.configure(text=text)
        if text:
            self.summary_label.pack(fill="x", pady=(6, 0))
        else:
            self.summary_label.pack_forget()

    # ---- add / remove ----
    def open_add_form(self) -> None:
        self.add_form.pack(fill="x", pady=(8, 0))
        self.ent_user.focus_set() if self.ent_name.get() else self.ent_name.focus_set()

    def close_add_form(self) -> None:
        for e in (self.ent_name, self.ent_user, self.ent_pwd):
            e.delete(0, "end")
        self.form_error.configure(text="")
        self.add_form.pack_forget()

    def _submit_add(self) -> None:
        name, user, pwd = self.ent_name.get().strip(), self.ent_user.get().strip(), self.ent_pwd.get()
        if not user or not pwd:
            self.form_error.configure(text="Enter a username and password.")
            return
        error = self._on_add(name, user, pwd)
        if error:
            self.form_error.configure(text=error)
            return
        self.close_add_form()

    def _confirm_remove(self, acc: Account) -> None:
        if ask_yes_no(APP_NAME, f"Remove {acc.name} ({acc.username})? Its saved password is deleted too."):
            self._on_remove(acc.username)


def as_of(ts: float) -> str:
    return "Today's data · as of " + time.strftime("%H:%M", time.localtime(ts))
