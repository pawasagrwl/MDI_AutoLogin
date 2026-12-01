# ui/tray.py
"""Tray controller: owns the worker, background status/data polling and the windows.

Threads (worker, pollers, pystray, manual login) never touch Tk directly: they put
callables on self._q, which the Tk thread drains every 100 ms.
"""
import logging
import os
import queue
import threading
import time
from datetime import date, datetime
from pathlib import Path
from tkinter import filedialog
from typing import Callable, Dict, List, Optional, Tuple

import customtkinter as ctk
import pystray
from PIL import Image, ImageDraw

from accounts import (AccountError, add_account, delete_all_passwords, list_accounts, remove_account,
                      upsert_accounts)
from accounts_csv import read_accounts_csv
from config import APP_NAME, LOG_PATH, default_config, get_password, load_config, save_config
from events import EventStore, default_event_store
from net import check_network_status, login_with_diagnostics, online_now, settle_until_online, target_network_available
from status import FATAL_REASONS, REASON_TEXT, Status, derive_status
from switching import begin_switch, display_name, restore_active
from portal import PortalError, portal_logged_in_user
from usage import Usage, UsageError, fetch_usage

from .accounts_window import AccountsWindow, as_of
from .dashboard import Dashboard
from .messages import ask_yes_no, msg_error, msg_info
from .settings_window import SettingsWindow
from .theme import DIVIDER, LEVEL_COLORS, SURFACE, TEXT, TILE, set_dark_mode
from .worker import AutoLoginWorker

log = logging.getLogger("mdi.ui")

TRAY_MENU_LABELS = ("Open", "Log in now", "Auto-login on", "Quit")
STATUS_POLL_S = 3.0
USAGE_CHECK_S = 60.0
USAGE_INTERVAL_S = 900.0


def usage_due(last_fetch: Optional[float], now: float, online_on_mdi: bool, interval_s: float = USAGE_INTERVAL_S) -> bool:
    if not online_on_mdi:
        return False
    if last_fetch is None or now - last_fetch >= interval_s:
        return True
    return datetime.fromtimestamp(last_fetch).date() != datetime.fromtimestamp(now).date()


def import_summary(added: int, updated: int, skipped: List[Tuple[int, str]]) -> str:
    """One line for the Accounts window. Line numbers and reasons only: never cell contents."""
    if not (added or updated or skipped):
        return "No accounts found in that file"
    parts = [f"{label} {n}" for label, n in (("added", added), ("updated", updated)) if n]
    if skipped:
        reasons = "; ".join(f"line {n}: {r}" for n, r in skipped[:3]) + ("; …" if len(skipped) > 3 else "")
        parts.append(f"skipped {len(skipped)} ({reasons})")
    text = " · ".join(parts)
    return text[0].upper() + text[1:]


def build_tray_icon(level: str) -> Image.Image:
    """The Wi-Fi glyph, tinted with the status color."""
    color = LEVEL_COLORS[level]["bar"][1]
    rgb = tuple(int(color[i:i + 2], 16) for i in (1, 3, 5)) + (255,)
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.arc([4, 22, 60, 78], 200, 340, fill=rgb, width=7)
    d.arc([14, 32, 50, 68], 200, 340, fill=rgb, width=7)
    d.arc([24, 42, 40, 58], 200, 340, fill=rgb, width=7)
    d.ellipse([26, 50, 38, 62], fill=rgb)
    return img


class TrayApp:
    def __init__(self, tk_root, events: Optional[EventStore] = None):
        self.tk_root = tk_root
        self.events = events if events is not None else default_event_store()
        self.worker: Optional[AutoLoginWorker] = None
        self.dashboard: Optional[Dashboard] = None
        self.accounts_win: Optional[AccountsWindow] = None
        # username -> (last usage, state, fetched_at); state: idle/checking/ok/failed
        self.account_usage: Dict[str, Tuple[Optional[Usage], str, Optional[float]]] = {}
        self._acc_lock = threading.Lock()
        self._login_lock = threading.Lock()
        self._login_busy = False
        self.switching_to: Optional[str] = None  # account a "Use" switch is moving to
        self._acc_busy = False
        self._acc_pending: Optional[set] = None  # usernames asked for while a refresh runs ("*" = all)
        self._q: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self._stop = threading.Event()
        self._usage_wake = threading.Event()
        self.status = Status("grey", "Checking…")
        self.usage = None
        self.usage_unavailable = False
        self.last_fetch: Optional[float] = None
        self.online_on_mdi = False
        self._tray_level = "grey"
        self._last_day = date.today()
        self.icon = pystray.Icon("mdi_tray")
        self.icon.icon = build_tray_icon("grey")
        self.icon.title = APP_NAME
        self.icon.menu = self._build_menu()
        self.events.subscribe(lambda _e: self._post(self._render_activity))

    # ---- plumbing ----
    def _post(self, fn: Callable[[], None]) -> None:
        self._q.put(fn)

    def _drain_queue(self) -> None:
        while True:
            try:
                fn = self._q.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception as e:  # e.g. TclError after a window was closed
                log.debug("UI update skipped: %s", e)
        if not self._stop.is_set():
            try:
                self.tk_root.after(100, self._drain_queue)
            except Exception:
                pass

    def _dash(self) -> Optional[Dashboard]:
        d = self.dashboard
        try:
            return d if d is not None and d.winfo_exists() else None
        except Exception:
            return None

    @property
    def autologin_on(self) -> bool:
        return self.worker is not None and self.worker.running

    # ---- tray ----
    def _build_menu(self) -> pystray.Menu:
        return pystray.Menu(
            pystray.MenuItem(TRAY_MENU_LABELS[0], lambda *_: self.open_dashboard(), default=True),
            pystray.MenuItem(TRAY_MENU_LABELS[1], lambda *_: self.login_now()),
            pystray.MenuItem(lambda _i: "Auto-login on" if self.autologin_on else "Auto-login paused",
                             lambda *_: self._post(self.toggle_autologin), checked=lambda _i: self.autologin_on),
            pystray.MenuItem(TRAY_MENU_LABELS[3], lambda *_: self._post(self.quit)),
        )

    def update_tooltip(self, running: bool = None):  # also called by the worker
        paused = "" if self.autologin_on or running else " · auto-login paused"
        self.icon.title = f"{APP_NAME} · {self.status.title}{paused}"

    def _set_tray_level(self, level: str):
        if level != self._tray_level:
            self._tray_level = level
            self.icon.icon = build_tray_icon(level)

    # ---- render (Tk thread) ----
    def _render_status(self):
        cfg = load_config()
        d = self._dash()
        if d:
            d.show_status(self.status, cfg.get("ssid", ""), cfg.get("username", "") or "(not set)", self.autologin_on)

    def _render_usage(self):
        d = self._dash()
        if d:
            d.show_usage(self.usage, unavailable=self.usage_unavailable)

    def _render_activity(self):
        d = self._dash()
        if d:
            d.show_activity(self.events.recent(8), self.events.last_login(), self.events.today_counts())

    def _render_all(self):
        self._render_status()
        self._render_usage()
        self._render_activity()

    # ---- windows ----
    def open_dashboard(self):
        def _show():
            if self._dash() is None:
                self.dashboard = Dashboard(
                    self.tk_root, on_toggle_autologin=self.toggle_autologin, on_login_now=self.login_now,
                    on_refresh_data=self.refresh_data_now, on_toggle_theme=self.toggle_theme,
                    on_open_settings=self.open_settings, on_menu_action=self.menu_action,
                    on_open_accounts=self.open_accounts)
                self.dashboard.set_theme_icon(bool(load_config().get("dark_mode", False)))
            self.dashboard.deiconify()
            self.dashboard.lift()
            self.dashboard.focus_force()
            self._render_all()
        self._post(_show)
        self._usage_wake.set()  # refresh data when the window opens

    def open_settings(self):
        self._post(lambda: SettingsWindow(self.tk_root, on_saved=lambda: self._post(self._render_status)))

    # ---- accounts window ----
    def _acc_win(self) -> Optional[AccountsWindow]:
        w = self.accounts_win
        try:
            return w if w is not None and w.winfo_exists() else None
        except Exception:
            return None

    def _post_acc(self, fn: Callable[[AccountsWindow], None]) -> None:
        def _run():
            w = self._acc_win()
            if w is not None:
                fn(w)
        self._post(_run)

    def open_accounts(self):
        def _show():
            if self._acc_win() is None:
                self.accounts_win = AccountsWindow(
                    self.tk_root, on_refresh=self.refresh_accounts, on_add=self.add_account_from_window,
                    on_remove=self.remove_account_from_window, on_import=self.import_csv_from_window,
                    on_use=self.use_account)
            w = self.accounts_win
            w.deiconify()
            w.lift()
            w.focus_force()
            self._render_accounts()
            if self.switching_to:
                w.show_switching(self.switching_to)  # reopened mid-switch
            self.refresh_accounts()
        self._post(_show)

    def _render_accounts(self):
        w = self._acc_win()
        if w is None:
            return
        cfg = load_config()
        today = date.today()
        for user, (usage, _state, ts) in list(self.account_usage.items()):
            if usage is not None and date.fromtimestamp(usage.fetched_at) != today:
                del self.account_usage[user]  # yesterday's numbers never pass for today's
        w.show_accounts(list_accounts(cfg), cfg.get("username", ""))
        for user, (usage, state, _ts) in list(self.account_usage.items()):
            w.show_card(user, usage, "idle" if state == "checking" else state)

    def _off_mdi_header(self) -> str:
        today = date.today()
        times = [u.fetched_at for u, _s, _t in self.account_usage.values()
                 if u is not None and date.fromtimestamp(u.fetched_at) == today]
        if not times:
            return "Not on MDI Wi-Fi"
        return "Not on MDI Wi-Fi · numbers from " + time.strftime("%H:%M", time.localtime(max(times)))

    def refresh_accounts(self, usernames: Optional[List[str]] = None) -> bool:
        """Fetch accounts' data on a background thread. At most one runs; a request made
        meanwhile is remembered and run right after. Returns True if a thread started."""
        with self._acc_lock:
            if self._acc_busy:
                want = {"*"} if usernames is None else set(usernames)
                self._acc_pending = want if self._acc_pending is None else (self._acc_pending | want)
                return False
            self._acc_busy = True
        threading.Thread(target=self._refresh_accounts_loop, args=(usernames,), daemon=True,
                         name="accounts").start()
        return True

    def _refresh_accounts_loop(self, usernames):
        while True:
            try:
                self._refresh_accounts_run(usernames)
            except Exception:
                log.exception("Accounts refresh failed")
            with self._acc_lock:
                pending, self._acc_pending = self._acc_pending, None
                if not pending or self._stop.is_set():
                    self._acc_busy = False
                    return
            usernames = None if "*" in pending else sorted(pending)

    def _refresh_accounts_run(self, usernames: Optional[List[str]]):
        cfg = load_config()
        if not target_network_available(cfg):
            # the account page lives on campus; never send a password elsewhere
            self._post_acc(lambda w: w.show_header(self._off_mdi_header()))
            return
        self._post_acc(lambda w: w.show_header("Checking…"))
        try:
            who = portal_logged_in_user()
        except PortalError:
            who = None
        self._post_acc(lambda w: w.show_laptop_user(who))
        wanted = None if usernames is None else {u.lower() for u in usernames}
        for acc in list_accounts(cfg):
            if self._stop.is_set():
                return
            user = acc.username
            if wanted is not None and user.lower() not in wanted:
                continue
            if user not in {a.username for a in list_accounts()}:
                continue  # removed meanwhile
            if not target_network_available(cfg):  # left MDI mid-refresh: stop sending passwords
                self._post_acc(lambda w: w.show_header(self._off_mdi_header()))
                return
            self._post_acc(lambda w, u=user: w.show_card(u, None, "checking"))
            pwd = get_password(user)
            usage = None
            try:
                if not pwd:
                    raise UsageError("No saved password")
                usage = fetch_usage(user, pwd)
                state = "ok"
            except UsageError as e:
                log.info("Data for %s unavailable: %s", user, e)
                state = "failed"
            if user not in {a.username for a in list_accounts()}:
                continue  # removed while its data was being read
            prev = self.account_usage.get(user, (None, "idle", None))
            self.account_usage[user] = (usage or prev[0], state, time.time() if usage else prev[2])
            if usage is not None and user == load_config().get("username"):
                self.usage, self.usage_unavailable, self.last_fetch = usage, False, time.time()
                self._post(self._render_usage)
            self._post_acc(lambda w, u=user, us=usage, st=state: w.show_card(u, us, st))
        self._post_acc(lambda w: w.show_header(as_of(time.time())))

    # ---- switching ("Use") ----
    def use_account(self, username: str) -> bool:
        with self._login_lock:
            if self.switching_to:
                return False  # one switch at a time
            self.switching_to = username
        self._post_acc(lambda w: w.show_switching(username))
        w = self.worker
        if w is not None and w.running:
            if not w.request_switch(username, on_done=lambda _ok: self._post(self._switch_done)):
                self._post(self._switch_done)
                return False
        else:
            threading.Thread(target=self._switch_paused, args=(username,), daemon=True, name="switch").start()
        return True

    def _switch_paused(self, target: str):
        """Auto-login is paused: switch here, then log in by hand (auto-login stays paused)."""
        try:
            self.events.add("info", f"Switching to {display_name(target)}…")
            res = begin_switch(target)
            if not res.ok:
                self.events.add("warn", res.message)
                return
            if res.old.lower() == target.lower() or not target_network_available(load_config()):
                return
            reason = self._manual_login(dialog=False)
            if reason in FATAL_REASONS:
                restore_active(res.old)
                self.events.add("error", f"{display_name(target)}: {REASON_TEXT[reason]} — back to "
                                         f"{display_name(res.old)}", login=True)
                self._manual_login(dialog=False)
        except Exception:
            log.exception("Switch failed")
            self.events.add("error", "Couldn't switch accounts")
        finally:
            self._post(self._switch_done)

    def _switch_done(self):
        self.switching_to = None
        w = self._acc_win()
        if w is not None:
            w.show_switching(None)
        self._render_accounts()
        self.refresh_accounts()
        self._render_status()

    def add_account_from_window(self, name: str, username: str, password: str) -> Optional[str]:
        try:
            acc = add_account(name, username, password)
        except AccountError as e:
            return str(e)
        except Exception:
            log.exception("Could not add account")
            return "Couldn't save the password to Windows Credential Manager."
        self._render_accounts()
        self.refresh_accounts([acc.username])
        return None

    def remove_account_from_window(self, username: str) -> None:
        try:
            remove_account(username)
        except AccountError as e:
            w = self._acc_win()
            if w:
                w.show_summary(str(e))
            return
        self.account_usage.pop(username, None)
        self._render_accounts()

    def import_csv_from_window(self) -> None:
        w = self._acc_win()
        path = filedialog.askopenfilename(parent=w, title="Import accounts",
                                          filetypes=[("CSV", "*.csv"), ("Text", "*.txt"), ("All files", "*.*")])
        if not path or w is None:
            return
        path = Path(path)
        try:
            rows, skipped = read_accounts_csv(path)
        except Exception as e:  # unreadable, or not a CSV at all (e.g. an .xlsx)
            log.info("Import: couldn't read %s (%s)", path.name, type(e).__name__)
            w.show_summary("Couldn't read that file")
            return
        try:
            added, updated = upsert_accounts(rows) if rows else ([], [])
        except Exception:
            log.exception("Import failed")
            w.show_summary("Couldn't save the passwords to Windows Credential Manager")
            return
        summary = import_summary(len(added), len(updated), skipped)
        w.show_summary(summary)
        self._render_accounts()
        if added or updated:
            self.refresh_accounts(added + updated)
            if ask_yes_no(APP_NAME, f"Delete {path.name}? It holds plain-text passwords. This can't be undone."):
                try:
                    os.remove(path)
                except OSError:
                    w.show_summary(summary + " · Couldn't delete the file")

    # ---- actions ----
    def start_worker(self, *_):
        if self.autologin_on:
            return
        self.worker = AutoLoginWorker(self, events=self.events)
        self.worker.start()
        log.info("▶️ Auto-login started.")
        self._refresh_menu()

    def stop_worker(self, *_):
        w, self.worker = self.worker, None
        if w:
            w.stop()
            # never block the window on the thread finishing (it may be mid-request)
            threading.Thread(target=w.join, args=(2.0,), daemon=True, name="worker-join").start()
        log.info("⏹️ Auto-login stopped.")
        self._refresh_menu()

    def _refresh_menu(self):
        # pystray (win32) builds the menu once; texts/checkmarks are only re-read on update_menu()
        try:
            self.icon.update_menu()
        except Exception:
            pass

    def toggle_autologin(self):
        if self.autologin_on:
            self.stop_worker()
            self.events.add("warn", "Auto-login paused")
        else:
            self.start_worker()
            self.events.add("info", "Auto-login resumed")
        self.update_tooltip()
        self._refresh_menu()
        self._post(self._render_status)

    def toggle_theme(self):
        cfg = load_config()
        cfg["dark_mode"] = not cfg.get("dark_mode", False)
        save_config(cfg)
        set_dark_mode(cfg["dark_mode"])
        d = self._dash()
        if d:
            d.set_theme_icon(cfg["dark_mode"])

    def _post_dash(self, fn: Callable[[Dashboard], None]) -> None:
        def _run():
            d = self._dash()
            if d is not None:
                fn(d)
        self._post(_run)

    def refresh_data_now(self):
        self._post_dash(lambda d: d.show_refreshing())  # answer the click at once
        self._usage_wake.set()

    def login_now(self):
        with self._login_lock:
            if self._login_busy:
                return  # a login is already running (e.g. a double click)
            self._login_busy = True
        self._post_dash(lambda d: d.set_login_busy(True))
        threading.Thread(target=self._manual_login_once, daemon=True, name="manual-login").start()

    def _manual_login_once(self):
        try:
            self._manual_login()
        finally:
            with self._login_lock:
                self._login_busy = False
            self._post_dash(lambda d: d.set_login_busy(False))

    def _manual_login(self, dialog: bool = True) -> str:
        """Log the active account in now. Returns a reason code ("ok", "already_online",
        "off_mdi", "no_credentials", a portal reason, or "error")."""
        cfg = load_config()
        user = cfg.get("username", "")
        pwd = get_password(user)
        if not user or not pwd:
            self.events.add("error", "Set your username and password in Settings")
            return "no_credentials"
        try:
            if online_now():
                self.events.add("ok", "Already online")
                return "already_online"
            if not target_network_available(cfg):
                self.events.add("info", f"Not on {cfg.get('ssid', 'MDI')} Wi-Fi")
                return "off_mdi"
            t0 = time.monotonic()
            diag = login_with_diagnostics(cfg, user, pwd)
            time.sleep(float(cfg.get("post_probe_delay_s", 1.5)))
            if settle_until_online(cfg["settle_max"], cfg["settle_step"]):
                self.events.add("ok", "Logged in", login=True, duration_s=round(time.monotonic() - t0, 1))
                return "ok"
            reason = diag.get("reason_code", "unknown")
            if reason == "already_logged_in":
                self.events.add("ok", "Portal says you're already logged in")
            elif reason in FATAL_REASONS:
                self.events.add("error", REASON_TEXT[reason], login=True)
                if dialog:
                    msg_error(APP_NAME, f"Login failed: {REASON_TEXT[reason]}.")
            elif reason == "network_error":
                self.events.add("warn", "Portal not reachable", login=True)
            else:
                self.events.add("warn", "Login didn't go through", login=True)
            return reason
        except Exception:
            log.exception("Manual login error")
            self.events.add("error", "Manual login failed")
            return "error"

    def menu_action(self, action: str):
        if action == "open_log":
            try:
                os.startfile(str(LOG_PATH))
            except OSError:
                log.exception("Could not open log")
        elif action == "refresh_data":
            self.refresh_data_now()
        elif action == "reset":
            self._open_reset_dialog()
        elif action == "quit":
            self.quit()

    # ---- reset ----
    def _open_reset_dialog(self):
        dlg = ctk.CTkToplevel(self.tk_root, fg_color=SURFACE)
        dlg.title("Reset")
        dlg.resizable(False, False)
        ctk.CTkLabel(dlg, text="What should be cleared?", font=ctk.CTkFont(size=13)).pack(padx=16, pady=(14, 8))
        btn = dict(width=220, fg_color=TILE, hover_color=DIVIDER, text_color=TEXT, border_width=1,
                   border_color=DIVIDER)

        def run(fn):
            dlg.destroy()
            fn()

        ctk.CTkButton(dlg, text="Clear log", command=lambda: run(self.reset_log), **btn).pack(padx=16, pady=3)
        ctk.CTkButton(dlg, text="Reset settings", command=lambda: run(self.reset_settings), **btn).pack(padx=16, pady=3)
        ctk.CTkButton(dlg, text="Reset everything", command=lambda: run(self.reset_everything), **btn).pack(padx=16, pady=3)
        ctk.CTkButton(dlg, text="Cancel", command=dlg.destroy, **btn).pack(padx=16, pady=(3, 14))

    def reset_log(self):
        try:
            LOG_PATH.write_text("", encoding="utf-8")
            self.events.add("info", "Log cleared")
        except OSError:
            log.exception("Failed to clear log")

    def reset_settings(self):
        delete_all_passwords()  # every saved account, not just the active one
        save_config(default_config())
        self.events.add("info", "Settings reset")
        msg_info(APP_NAME, "Settings reset. Open Settings to enter your login again.")

    def reset_everything(self):
        self.stop_worker()
        self.reset_log()
        self.reset_settings()

    # ---- background loops ----
    def _status_loop(self):
        while not self._stop.is_set():
            try:
                cfg = load_config()
                online, _ = check_network_status()
                on_target = target_network_available(cfg)
                self.online_on_mdi = online and on_target
                w = self.worker
                reason = w.last_reason if w else None
                self.status = derive_status(online, on_target, reason, autologin_on=self.autologin_on)
                self._check_day_change()
                self._set_tray_level(self.status.level)
                self.update_tooltip()
                self._post(self._render_status)
            except Exception:
                log.exception("Status check failed")
            self._stop.wait(STATUS_POLL_S)

    def _check_day_change(self):
        today = date.today()
        if today != self._last_day:
            self._last_day = today
            self._post(self._render_all)  # "Today" counts and stale data roll over at midnight

    def _refresh_usage_once(self):
        cfg = load_config()
        user = cfg.get("username", "")
        pwd = get_password(user)
        if not user or not pwd:
            return
        if not target_network_available(cfg):
            return  # the account page lives on campus; never send the password elsewhere
        try:
            self.usage = fetch_usage(user, pwd)
            self.usage_unavailable = False
            self.last_fetch = time.time()
        except UsageError as e:
            log.info("Data usage unavailable: %s", e)
            self.usage_unavailable = True
            self.last_fetch = time.time()
        self._post(self._render_usage)

    def _usage_loop(self):
        while not self._stop.is_set():
            woke = self._usage_wake.wait(USAGE_CHECK_S)
            self._usage_wake.clear()
            if self._stop.is_set():
                break
            if woke or usage_due(self.last_fetch, time.time(), self.online_on_mdi):
                try:
                    self._refresh_usage_once()
                except Exception:
                    log.exception("Data refresh failed")

    # ---- lifecycle ----
    def quit(self, *_):
        self._stop.set()
        self._usage_wake.set()
        self.stop_worker()
        try:
            self.icon.stop()
        except Exception:
            pass
        try:
            self.tk_root.after(0, self.tk_root.quit)
        except Exception:
            pass

    def run(self):
        cfg = load_config()
        set_dark_mode(bool(cfg.get("dark_mode", False)))
        first = cfg.get("first_run", True) or not cfg.get("username") or not get_password(cfg.get("username", ""))
        if first:
            win = SettingsWindow(self.tk_root, first_run=True)
            if win is not None:
                self.tk_root.wait_window(win)
            cfg = load_config()
            if not cfg.get("username") or not get_password(cfg.get("username", "")):
                log.info("⚠️ No credentials configured. Exiting.")
                msg_info(APP_NAME, "Your login is needed to continue. Run the app again to set it up.")
                self.quit()
                return

        threading.Thread(target=self.icon.run, daemon=True, name="tray").start()
        try:
            self.start_worker()  # always: a pause is never remembered across restarts
        except Exception:
            log.exception("Failed to start auto-login at launch.")
        threading.Thread(target=self._status_loop, daemon=True, name="status").start()
        threading.Thread(target=self._usage_loop, daemon=True, name="usage").start()
        self._usage_wake.set()
        self.tk_root.after(100, self._drain_queue)
        if first or not cfg.get("minimize_on_start", True):
            self.open_dashboard()


def run_app():
    cfg = load_config()
    set_dark_mode(bool(cfg.get("dark_mode", False)))
    root = ctk.CTk()
    root.withdraw()
    app = TrayApp(root)
    try:
        app.run()
        root.mainloop()
    finally:
        try:
            app.icon.stop()
        except Exception:
            pass
