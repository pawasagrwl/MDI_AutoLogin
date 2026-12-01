# ui/worker.py
import logging
import random
import threading
import time
from typing import Callable, Optional, Tuple

from config import CONFIG_PATH, get_password, load_config
from net import (
    check_network_status,
    connected_to_target,
    login_with_diagnostics,
    online_now,
    portal_intercept_present,
    settle_until_online,
    target_network_available,
)
from net_events import get_event_bus
from status import FATAL_REASONS, REASON_TEXT
from switching import SwitchResult, begin_switch, display_name, restore_active

log = logging.getLogger("mdi.ui")


class AutoLoginWorker(threading.Thread):
    def __init__(self, tray_ref, events=None):
        super().__init__(daemon=True)
        self.tray_ref = tray_ref
        self.events = events  # events.EventStore or None
        self.last_reason = None  # reason code of the last failed attempt
        self.stop_event = threading.Event()
        self.wake_event = threading.Event()

        self.running = False
        self.last_online_state = None
        self.fail_count = 0
        self.cooldown_until = 0.0
        self.backoff_s = None
        self.last_post_ts = 0.0
        self._credentials_warned = False  # Only warn once about missing credentials
        # account switching ("Use" in the Accounts window)
        self._switch_lock = threading.Lock()
        self._pending_switch: Optional[Tuple[str, Optional[Callable[[bool], None]]]] = None
        self.switching = False
        self.switch_from: Optional[str] = None  # previous account, until the new one's first login result
        self._switch_done_cb: Optional[Callable[[bool], None]] = None
        self._switch_deadline = 0.0
        self._switch_target: Optional[str] = None
        self._switch_accept_online = True  # False after a logout: being online then is the old session

        self.cfg = load_config()
        self._cfg_mtime = self._config_mtime()
        self.username = self.cfg.get("username", "")
        self.password = get_password(self.username)
        self._net_bus = get_event_bus()
        self._unsubscribe = self._net_bus.subscribe(self._on_network_event)

    def _config_mtime(self) -> float:
        try:
            import config
            return config.CONFIG_PATH.stat().st_mtime
        except FileNotFoundError:
            return 0.0

    def _refresh_config_if_needed(self):
        mtime = self._config_mtime()
        if mtime != self._cfg_mtime:
            self.cfg = load_config()
            self._cfg_mtime = mtime
            self.username = self.cfg.get("username", "")
            self.password = get_password(self.username)
            if self.switch_from and self.username.lower() != (self._switch_target or "").lower():
                self.switch_from = None  # the active account was changed elsewhere; forget the old switch
            # Reset warning flag if credentials are now available
            if self.username and self.password:
                self._credentials_warned = False

    def _reload_config(self):
        self.cfg = load_config()
        self._cfg_mtime = self._config_mtime()
        self.username = self.cfg.get("username", "")
        self.password = get_password(self.username)

    # ---- switching ----
    def request_switch(self, username: str, on_done: Optional[Callable[[bool], None]] = None) -> bool:
        """Queue a switch to `username`; the loop runs it next. False if one is already under way."""
        with self._switch_lock:
            if self._pending_switch or self.switching or self._switch_done_cb:
                return False
            self._pending_switch = (username, on_done)
        self.wake_event.set()
        return True

    def _finish_switch(self, ok: bool):
        cb, self._switch_done_cb = self._switch_done_cb, None
        if cb:
            try:
                cb(ok)
            except Exception:
                log.exception("Switch callback failed")

    def _run_pending_switch(self):
        with self._switch_lock:
            if not self._pending_switch:
                return
            (target, cb), self._pending_switch = self._pending_switch, None
            self.switching = True
        old = self.cfg.get("username", "")
        try:
            self._emit("info", f"Switching to {display_name(target)}…")
            res = begin_switch(target)
        except Exception:
            log.exception("Switch failed")
            restore_active(old)
            res = SwitchResult(False, old, "Couldn't switch accounts")
        self._reload_config()
        with self._switch_lock:
            self.switching = False
            self._switch_done_cb = cb
        if not res.ok:
            self._emit("warn", res.message)
            self._finish_switch(False)
            return
        self.last_reason = None
        self.cooldown_until = 0.0
        self.backoff_s = None
        self.fail_count = 0
        self.last_post_ts = 0.0
        self.switch_from = res.old if res.old.lower() != target.lower() else None
        self._switch_target = target
        self._switch_accept_online = not res.logged_out
        self._switch_deadline = time.time() + 60
        if not target_network_available(self.cfg):
            self._finish_switch(True)  # off campus: the new account logs in next time on MDI

    def _log_once_per_state(self, now_online: bool, captive: bool):
        state = "online" if now_online else ("captive" if captive else "offline")
        if state != self.last_online_state:
            previous = self.last_online_state
            self.last_online_state = state
            if state == "offline" and previous in ("online", "captive"):
                self.last_reason = None
                self._emit("info", "Left MDI Wi-Fi")
            if state == "online":
                log.info("✅ Online.")
            elif state == "captive":
                log.info("🛂 Captive portal detected.")
            else:
                log.info("📶 Not connected to target network yet.")

    def _emit(self, kind, text, **kw):
        if self.events is not None:
            try:
                self.events.add(kind, text, **kw)
            except Exception:
                log.exception("Could not record activity event")

    def _apply_backoff_and_cooldown(self, cfg, fatal=False):
        retry_cfg = cfg.get("retry", {})
        if fatal:
            cooldown = float(retry_cfg.get("cooldown_on_fatal_s", 10))
            self.cooldown_until = time.time() + cooldown
            self.backoff_s = None
            self.fail_count = 0
            log.info("⏸️ Fatal portal response; pausing retries for %ss.", int(cooldown))
            return

        self.fail_count += 1
        if self.backoff_s is None:
            self.backoff_s = float(retry_cfg.get("backoff_initial_s", 2))
        else:
            self.backoff_s = min(self.backoff_s * 2, float(retry_cfg.get("backoff_max_s", 10)))

        max_consec = int(retry_cfg.get("max_consecutive", 3))
        if self.fail_count >= max_consec:
            cd = float(retry_cfg.get("backoff_max_s", 10))
            self.cooldown_until = time.time() + cd
            self.fail_count = 0
            self.backoff_s = None
            log.info("🧊 Too many consecutive failures; cooling down for %ss.", int(cd))

    def _wait_with_event(self, seconds: float):
        if seconds <= 0:
            return
        end = time.time() + seconds
        while not self.stop_event.is_set() and time.time() < end:
            remainder = end - time.time()
            wait_for = max(0.2, min(5.0, remainder))
            if self.wake_event.wait(wait_for):
                self.wake_event.clear()
                break

    def _on_network_event(self, reason: str):
        log.debug("Network event: %s", reason)
        self.backoff_s = None
        self.cooldown_until = 0.0
        self.wake_event.set()

    def run(self):
        self.tray_ref.update_tooltip(True)
        self.running = True

        while not self.stop_event.is_set():
            try:
                if self._pending_switch:
                    self._run_pending_switch()
                    continue
                self._refresh_config_if_needed()
                cfg = self.cfg
                now = time.time()

                on, capt = check_network_status()
                online_as_target = on and self._switch_accept_online
                if self._switch_done_cb and (online_as_target or now > self._switch_deadline):
                    if online_as_target:
                        self.switch_from = None  # online as the new account
                    self._finish_switch(True)
                if self.cooldown_until and now < self.cooldown_until:
                    self._log_once_per_state(on, capt)
                    self._wait_with_event(3.0)
                    continue

                on_target = target_network_available(cfg)

                self._log_once_per_state(on, capt if on_target else False)

                if capt and on_target and not on:
                    if not self.username or not self.password:
                        self.password = get_password(self.username)
                    if not self.username or not self.password:
                        # Only log once to avoid spam
                        if not self._credentials_warned:
                            log.warning("⚠️ No credentials configured. Please set username and password in Settings.")
                            self._credentials_warned = True
                        # Don't attempt login without credentials
                        self._wait_with_event(float(cfg.get("base_interval", 5)))
                        continue
                    else:
                        # Reset warning flag if credentials are now available
                        self._credentials_warned = False
                        if time.time() - self.last_post_ts >= float(cfg.get("post_grace_s", 6)):
                            self.last_post_ts = time.time()
                            t0 = time.monotonic()
                            diag = login_with_diagnostics(cfg, self.username, self.password)
                            if diag.get("reason_code") == "network_error":
                                # The POST never reached the portal (typically Wi-Fi has
                                # just connected and has no address/route yet). Waiting
                                # to "settle" is pointless; retry after a short backoff.
                                log.info("⏳ Portal not reachable yet; retrying shortly.")
                                self.last_reason = "network_error"
                                self._emit("warn", "Portal not reachable, retrying")
                                self.last_post_ts = 0.0
                                self._apply_backoff_and_cooldown(cfg, fatal=False)
                                self._wait_with_event(self.backoff_s or 2.0)
                                continue
                            self._wait_with_event(float(cfg.get("post_probe_delay_s", 1.5)))
                            settled = settle_until_online(cfg["settle_max"], cfg["settle_step"])
                            if settled:
                                log.info("🌐 Online confirmed after login.")
                                self.last_reason = None
                                self._emit("ok", "Logged in", login=True,
                                           duration_s=round(time.monotonic() - t0, 1))
                                self.fail_count = 0
                                self.backoff_s = None
                                self.last_post_ts = time.time()
                                self.switch_from = None
                                self._finish_switch(True)
                                continue

                            reason = diag.get("reason_code", "unknown")
                            text = diag.get("reason_text", "Unknown")
                            log.info("🚫 Login not established: %s (%s)", reason, text)
                            if reason in FATAL_REASONS and self.switch_from:
                                # the account just switched to was refused: go back, once
                                old, new = self.switch_from, self.username
                                self.switch_from = None
                                restore_active(old)
                                self._reload_config()
                                self._emit("error", f"{display_name(new)}: {REASON_TEXT[reason]} — back to "
                                                    f"{display_name(old)}", login=True)
                                self.last_reason = None
                                self.last_post_ts = 0.0
                                self._finish_switch(False)
                                continue
                            self.last_reason = reason
                            if reason in FATAL_REASONS:
                                self._emit("error", REASON_TEXT[reason], login=True)
                                self._apply_backoff_and_cooldown(cfg, fatal=True)
                            else:
                                self._emit("warn", "Login didn't go through, retrying", login=True)
                                self._apply_backoff_and_cooldown(cfg, fatal=False)
                else:
                    self.fail_count = 0
                    self.backoff_s = None

            except Exception as e:
                log.info("⚠️ Worker loop error: %s", e)

            sleep_t = self.backoff_s if self.backoff_s else max(1.0, self.cfg["base_interval"] + random.uniform(-1, 1))
            self._wait_with_event(sleep_t)

        # paused or quitting mid-switch: release whoever waits for it (the Use buttons)
        with self._switch_lock:
            pending, self._pending_switch = self._pending_switch, None
        if pending and pending[1]:
            try:
                pending[1](False)
            except Exception:
                log.exception("Switch callback failed")
        self._finish_switch(False)

        self.running = False
        if self._unsubscribe:
            self._unsubscribe()
        self.tray_ref.update_tooltip(False)

    def stop(self):
        self.stop_event.set()
        self.wake_event.set()