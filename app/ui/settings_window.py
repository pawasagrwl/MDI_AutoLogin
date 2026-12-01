# ui/settings_window.py
"""Settings: credentials (explicit Save), two instant switches, and an Advanced section.

Administrator rights (UAC) are only requested when Start with Windows is actually
switched; saving credentials never needs them.
"""
import logging
import sys
from typing import Callable, Optional

import customtkinter as ctk

import startup
from accounts import rename_active
from config import (
    APP_NAME,
    APP_VERSION,
    DEFAULT_LOGIN_URL,
    DEFAULT_SSID,
    DEVELOPER_NAME,
    get_password,
    load_config,
    save_config,
    set_password,
)
from startup_choice import startup_action

from .messages import ask_yes_no
from .theme import DIVIDER, LEVEL_COLORS, MUTED_TEXT, SURFACE, TEXT, TILE

log = logging.getLogger("mdi.settings")

DISCLAIMER = (
    "The developer is not responsible for any consequences of using this app. It uses no external "
    "resources and the source code is open; you are responsible for using and sharing it."
)
ELEVATE_ENABLE = (
    "Starting with Windows needs administrator permission.\n\n"
    "Windows will ask you to confirm. Choose No to use a simpler startup entry instead."
)
ELEVATE_DISABLE = (
    "Removing the Start-with-Windows task needs administrator permission.\n\n"
    "Windows will ask you to confirm."
)


class SettingsWindow(ctk.CTkToplevel):
    def __init__(self, master, *, first_run: bool = False, on_saved: Optional[Callable[[], None]] = None):
        super().__init__(master, fg_color=SURFACE)
        self.first_run = first_run
        self.on_saved = on_saved
        self.title("Welcome to MDI AutoLogin" if first_run else "Settings")
        self.resizable(False, False)
        cfg = load_config()
        f_small = ctk.CTkFont(size=11)
        f_body = ctk.CTkFont(size=13)
        pad = dict(padx=16)

        if first_run:
            ctk.CTkLabel(self, text="Enter your MDI Wi-Fi login once; the app does the rest.",
                         font=f_body, anchor="w").pack(fill="x", pady=(14, 4), **pad)
            ctk.CTkLabel(self, text=DISCLAIMER, font=f_small, text_color=LEVEL_COLORS["red"]["subtext"],
                         wraplength=300, justify="left", anchor="w").pack(fill="x", pady=(0, 6), **pad)

        # ---- credentials ----
        ctk.CTkLabel(self, text="Username", font=f_small, text_color=MUTED_TEXT, anchor="w").pack(
            fill="x", pady=(12, 0), **pad)
        self.ent_user = ctk.CTkEntry(self, width=300, font=f_body)
        self.ent_user.insert(0, cfg.get("username", ""))
        self._loaded_user = cfg.get("username", "")  # the active account this form was filled from
        self.ent_user.pack(**pad)
        ctk.CTkLabel(self, text="Password", font=f_small, text_color=MUTED_TEXT, anchor="w").pack(
            fill="x", pady=(8, 0), **pad)
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", **pad)
        self.ent_pwd = ctk.CTkEntry(row, width=240, show="•", font=f_body)
        self.ent_pwd.insert(0, get_password(cfg.get("username", "")))
        self.ent_pwd.pack(side="left", fill="x", expand=True)
        self.show_btn = ctk.CTkButton(row, text="Show", width=54, fg_color=TILE, hover_color=DIVIDER,
                                      text_color=TEXT, border_width=1, border_color=DIVIDER,
                                      command=self._toggle_password)
        self.show_btn.pack(side="left", padx=(6, 0))

        # ---- advanced (collapsed) ----
        self.adv_btn = ctk.CTkButton(self, text="Advanced ▸", width=10, fg_color="transparent",
                                     hover_color=TILE, text_color=MUTED_TEXT, font=f_small, anchor="w",
                                     command=self._toggle_advanced)
        self.adv_btn.pack(anchor="w", padx=10, pady=(6, 0))
        self.adv = ctk.CTkFrame(self, fg_color="transparent")
        ctk.CTkLabel(self.adv, text="Wi-Fi name (SSID)", font=f_small, text_color=MUTED_TEXT,
                     anchor="w").pack(fill="x")
        self.ent_ssid = ctk.CTkEntry(self.adv, width=300, font=f_body)
        self.ent_ssid.insert(0, cfg.get("ssid", DEFAULT_SSID))
        self.ent_ssid.pack()
        ctk.CTkLabel(self.adv, text="Login URL", font=f_small, text_color=MUTED_TEXT, anchor="w").pack(
            fill="x", pady=(6, 0))
        self.ent_url = ctk.CTkEntry(self.adv, width=300, font=f_body)
        self.ent_url.insert(0, cfg.get("login_url", DEFAULT_LOGIN_URL))
        self.ent_url.pack()
        self._adv_anchor = ctk.CTkFrame(self, fg_color="transparent", height=0)
        self._adv_anchor.pack(fill="x")

        # ---- save + inline messages ----
        save_row = ctk.CTkFrame(self, fg_color="transparent")
        save_row.pack(fill="x", pady=(10, 0), **pad)
        self.save_btn = ctk.CTkButton(save_row, text="Save", width=90, command=self.save_credentials)
        self.save_btn.pack(side="left")
        self.saved_label = ctk.CTkLabel(save_row, text="", font=f_small, text_color=LEVEL_COLORS["green"]["subtext"])
        self.saved_label.pack(side="left", padx=8)
        self.error_label = ctk.CTkLabel(self, text="", font=f_small, text_color=LEVEL_COLORS["red"]["subtext"],
                                        anchor="w", wraplength=300, justify="left")
        self.error_label.pack(fill="x", **pad)

        # ---- instant switches ----
        ctk.CTkFrame(self, height=1, fg_color=DIVIDER).pack(fill="x", pady=(8, 8))
        self.sw_startup = ctk.CTkSwitch(self, text="Start with Windows", font=f_body,
                                        command=lambda: self.set_start_with_windows(bool(self.sw_startup.get())))
        if startup.startup_status():
            self.sw_startup.select()
        self.sw_startup.pack(anchor="w", **pad)
        self.sw_minimized = ctk.CTkSwitch(self, text="Start minimized to tray", font=f_body,
                                          command=lambda: self.set_start_minimized(bool(self.sw_minimized.get())))
        if cfg.get("minimize_on_start", True):
            self.sw_minimized.select()
        self.sw_minimized.pack(anchor="w", pady=(6, 0), **pad)

        # ---- footer ----
        if not first_run:
            ctk.CTkLabel(self, text=DISCLAIMER, font=ctk.CTkFont(size=10), text_color=MUTED_TEXT,
                         wraplength=300, justify="left", anchor="w").pack(fill="x", pady=(14, 0), **pad)
        ctk.CTkLabel(self, text=f"Made by {DEVELOPER_NAME} · v{APP_VERSION}", font=ctk.CTkFont(size=10),
                     text_color=MUTED_TEXT, anchor="w").pack(fill="x", pady=(4, 12), **pad)

    @property
    def root(self):  # old callers used SettingsWindow(...).root
        return self

    # ---- actions ----
    def _toggle_password(self):
        hidden = self.ent_pwd.cget("show") != ""
        self.ent_pwd.configure(show="" if hidden else "•")
        self.show_btn.configure(text="Hide" if hidden else "Show")

    def _toggle_advanced(self):
        if self.adv.winfo_manager():
            self.adv.pack_forget()
            self.adv_btn.configure(text="Advanced ▸")
        else:
            self.adv.pack(fill="x", padx=16, after=self.adv_btn)
            self.adv_btn.configure(text="Advanced ▾")

    def save_credentials(self) -> bool:
        user = self.ent_user.get().strip()
        pwd = self.ent_pwd.get()
        self.saved_label.configure(text="")
        if load_config().get("username", "") != self._loaded_user:
            # an account switch happened while this window was open; saving would undo it
            self.error_label.configure(text="The active account changed while this window was open. "
                                            "Close and reopen Settings.")
            return False
        if not user or not pwd:
            self.error_label.configure(text="Enter your username and password.")
            return False
        try:
            set_password(user, pwd)  # before the config write: the worker reloads on its mtime
        except Exception:
            self.error_label.configure(text="Couldn't save the password to Windows Credential Manager.")
            return False
        rename_active(load_config().get("username", ""), user)  # Settings edits the active account
        cfg = load_config()
        cfg.update({
            "username": user,
            "ssid": self.ent_ssid.get().strip() or DEFAULT_SSID,
            "login_url": self.ent_url.get().strip() or DEFAULT_LOGIN_URL,
            "first_run": False,
        })
        save_config(cfg)
        self._loaded_user = user
        log.info("💾 Settings saved.")
        self.error_label.configure(text="")
        self.saved_label.configure(text="Saved")
        if self.on_saved:
            self.on_saved()
        if self.first_run:
            self.destroy()
        return True

    def set_start_minimized(self, value: bool) -> None:
        cfg = load_config()
        cfg["minimize_on_start"] = bool(value)
        save_config(cfg)

    def _remember_startup(self, enabled: bool):
        cfg = load_config()
        cfg["auto_start_on_launch"] = bool(enabled)
        save_config(cfg)

    def set_start_with_windows(self, wanted: bool) -> None:
        action = startup_action(startup.startup_status(), wanted)
        if action == "none":
            return
        exe = startup.current_executable()
        resume = exe if getattr(sys, "frozen", False) else None
        if action == "enable":
            if startup.is_admin():
                ok = startup.enable_startup(exe, prefer_task=True)
            else:
                if ask_yes_no(APP_NAME, ELEVATE_ENABLE) and startup.relaunch_as_admin(resume_target=resume):
                    self._remember_startup(True)
                    self.destroy()  # the elevated helper registers startup and restarts the app
                    return
                ok = startup.enable_startup(exe)  # per-user Run key, no admin needed
        else:
            ok = startup.disable_startup()
            if not ok and not startup.is_admin() and ask_yes_no(APP_NAME, ELEVATE_DISABLE):
                if startup.relaunch_as_admin(resume_target=resume, flag="--disable-autostart"):
                    self._remember_startup(False)
                    self.destroy()
                    return
        if ok:
            self._remember_startup(wanted)
            self.error_label.configure(text="")
        else:
            self.error_label.configure(text="Couldn't change Start with Windows.")
            (self.sw_startup.deselect if wanted else self.sw_startup.select)()
