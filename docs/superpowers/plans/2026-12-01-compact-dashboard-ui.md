# Compact Dashboard UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the old Tkinter control panel, settings window and tray menu with the compact, color-coded dashboard from the approved design, including today's remaining data from the 24online account page.

**Architecture:** Three new pure-logic modules (`usage.py` data fetch/parse, `events.py` persisted activity log, `status.py` state → color/text) that are fully unit-tested, then CustomTkinter views (`ui/dashboard.py`, `ui/settings_window.py`) that only render what those modules return. `ui/tray.py` stays the controller: it owns the worker, a status poller, the usage refresher, and a thread-safe queue that is the only path from background threads to Tk.

**Tech Stack:** Python 3.11, CustomTkinter 5.2.2 (pinned; 6.0.0 is a new major and unverified), pystray, requests, keyring, PyInstaller 6.x one-file.

**Spec:** `docs/superpowers/specs/2026-12-01-compact-dashboard-ui-design.md`

## Global Constraints

- Run tests from `app/`: `..\.venv\Scripts\python -m pytest -q` (venv at `mdi_auto_login_app\.venv`). All existing tests keep passing except `tests/test_ui_theme.py`, which Task 6 replaces.
- **Do not commit.** The owner commits. Each task ends with a full-suite checkpoint instead.
- Window ~340 px wide, height fits content, not resizable. No full-screen, no raw log text in the window.
- Color language, same everywhere: green = online/ok/> 50 % data; amber = logging in, retrying, paused, 20–50 % data; red = known login failure, < 20 % data; grey = not on MDI, inactive, data unavailable.
- No pop-ups for routine outcomes. Dialogs only for: wrong-password/blocked failures from a manual login, first-run missing credentials, Reset confirmation.
- Pause is never persisted: auto-login always starts at app launch.
- UAC prompt only when Start-with-Windows is actually toggled.
- All Tk calls on the Tk thread; background threads post to the controller queue only.
- Keep intact: atomic `save_config`, per-thread `net._session`, `PYINSTALLER_RESET_ENVIRONMENT` in `startup.py`, `single_instance._own_process_tree`.
- Credentials never appear in logs, events, or exceptions shown in the UI.
- UI copy: sentence case, no "successfully", no "please", no exclamation marks.

## Review Focus

1. Portal account page slow or unreachable during a data refresh: window stays responsive, tiles show "–" and header "Data unavailable" (or keeps last values with old "as of" time). Test: Task 1 `test_fetch_usage_timeout_raises_usage_error`, Task 9 `test_usage_refresh_failure_posts_unavailable`.
2. Password changed in Settings while the worker runs: the worker only reloads credentials when `config.json`'s mtime changes, so a password-only save must still rewrite the config. Test: Task 8 `test_save_credentials_rewrites_config_and_keyring`.
3. Window closed while a background update is in flight: no TclError, no crash. Test: Task 9 `test_drain_queue_after_dashboard_closed_is_noop`.
4. Day rollover at midnight: "Today" counts reset and yesterday's data is treated as stale. Test: Task 2 `test_today_counts_ignore_yesterday`, Task 9 `test_usage_due_after_midnight`.
5. Unusual portal values ("Unlimited", "N.A", MB vs GB, missing upload row): tiles degrade to "–"/grey instead of crashing. Test: Task 1 `test_parse_size_variants`, Task 3 `test_data_level_unknown_allotted_is_grey`.

---

### Task 1: `usage.py`: account-page fetch and parse

**Files:**
- Create: `app/usage.py`
- Modify: `C:\code\projects\mdi_auto_login\data_probe.py` (import parsing/fetch from `usage.py` via `sys.path.insert(0, <repo>\app)`; keep its CLI and batch output identical)
- Test: `app/tests/test_usage.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class UsageRow: allotted_mb: float | None; used_mb: float | None; remaining_mb: float | None`
  - `@dataclass(frozen=True) class Usage: download: UsageRow | None; upload: UsageRow | None; fetched_at: float` (cycle rows only)
  - `class UsageError(Exception)` (message safe to show; never contains the password)
  - `parse_size_mb(text: str) -> float | None`
  - `parse_usage(html: str) -> Usage | None` (`None` when no cycle rows found)
  - `fetch_usage(username: str, password: str, timeout: float = 10.0) -> Usage` (raises `UsageError`)

- [ ] **Step 1: Write failing tests** in `test_usage.py`:
  - `test_parse_size_variants`: `"15.00 GB"→15360.0`, `"968.61 MB"→968.61`, `"512 KB"→0.5`, `"7.39GB"→7567.36`, `"N.A"→None`, `"Unlimited"→None`, `""→None`.
  - `test_parse_usage_real_numbers`: a page built like the owner's (cycle table: Resource | Allotted | Used [Accountwise] | Remaining; download `15.00 GB / 7.61 GB / 7.39 GB`, upload `15.00 GB / 968.61 MB / 14.05 GB`) → `download.remaining_mb ≈ 7567.36`, `upload.used_mb ≈ 968.61`.
  - `test_parse_usage_finds_columns_by_header`: header order Resource | Used | Remaining | Allotted → values land in the right fields.
  - `test_parse_usage_missing_upload_row`: only the download row → `upload is None`.
  - `test_parse_usage_no_table_returns_none`.
  - `test_fetch_usage_rejected_login_raises_without_password`: fake session whose login response alerts "Invalid username or password" and echoes the password → `UsageError`, password not in `str(err)`.
  - `test_fetch_usage_timeout_raises_usage_error`: fake session raising `requests.Timeout` → `UsageError` after one retry.
  - `test_logout_only_follows_myaccount_links`: status page with links `/24online/servlet/E24onlineHTTPClient?mode=193` and `/24online/myaccount/logout.do` → only the second is requested.
- [ ] **Step 2:** Run `..\.venv\Scripts\python -m pytest tests/test_usage.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3:** Implement `app/usage.py` by moving `Rows`, `page_message`, login form fields and URLs from `data_probe.py`. Columns are located from the header row of the table containing "Cycle Download Data Transfer" by matching `allotted` / `used` / `remaining` (case-insensitive prefix). Logout: follow only URLs containing `/myaccount/`. Uses its own `requests.Session` per call (not `net._session`).
- [ ] **Step 4:** Point `data_probe.py` at `usage.py` (its table formatting/CSV logic stays). Its own-account mode prints from `Usage`.
- [ ] **Step 5:** Run `tests/test_usage.py` → PASS; then the probe's fake-portal check `py -3.11 <scratchpad>\probe_test\run_test2.py` if it is still present (else skip and say so).
- [ ] **Step 6: Checkpoint:** full suite passes.

### Task 2: `events.py`: persisted recent activity

**Files:**
- Create: `app/events.py`
- Test: `app/tests/test_events.py`

**Interfaces:**
- Produces:
  - `Kind = Literal["ok", "warn", "error", "info"]`
  - `@dataclass(frozen=True) class Event: ts: float; kind: Kind; text: str; duration_s: float | None = None; login: bool = False` (`login=True` marks a login attempt for counting)
  - `class EventStore(path: Path, max_events: int = 200)` with `add(kind, text, *, duration_s=None, login=False, ts=None) -> Event`, `recent(n: int = 8) -> list[Event]` (newest first), `today_counts(now: float | None = None) -> tuple[int, int]` (successful logins, failed login attempts), `last_login() -> Event | None` (latest `kind=="ok" and login`), `subscribe(cb: Callable[[Event], None]) -> Callable[[], None]`.
  - `default_event_store() -> EventStore` at `config.app_dir() / "events.json"`.

- [ ] **Step 1: Write failing tests:** `test_add_and_recent_newest_first`; `test_persists_across_instances`; `test_caps_at_max_events`; `test_today_counts_ignore_yesterday` (events at yesterday 23:59 and today 00:01 with injected `now`); `test_last_login_skips_non_login_ok`; `test_corrupt_file_starts_empty` (file contains `{"not": "a list"`); `test_concurrent_adds_are_all_kept` (8 threads × 25 adds, `max_events=500` → 200 events); `test_subscriber_called_and_exception_isolated`.
- [ ] **Step 2:** Run them → FAIL.
- [ ] **Step 3:** Implement with a `threading.Lock`, JSON list on disk written atomically (same temp-file + `os.replace` approach as `config.save_config`; factor a shared `atomic_write_text(path, text)` into `config.py` and use it in both). Subscriber exceptions are logged and swallowed.
- [ ] **Step 4:** Run → PASS. **Step 5: Checkpoint:** full suite.

### Task 3: `status.py`: state → color and text

**Files:**
- Create: `app/status.py`
- Test: `app/tests/test_status.py`

**Interfaces:**
- Produces:
  - `Level = Literal["green", "amber", "red", "grey"]`
  - `@dataclass(frozen=True) class Status: level: Level; title: str`
  - `REASON_TEXT: dict[str, str] = {"bad_credentials": "Wrong password", "quota_exceeded": "Data quota exceeded", "account_expired": "Account expired", "too_many_devices": "Too many devices logged in", "network_error": "Portal not reachable"}`
  - `derive_status(online: bool, on_target: bool, last_reason: str | None) -> Status`: online → green "Online"; not on target → grey "Not on MDI Wi-Fi"; on target, `last_reason` in the four fatal codes → red `REASON_TEXT[code]`; `"network_error"` → amber "Portal not reachable"; otherwise amber "Logging in…".
  - `data_level(row: UsageRow | None) -> Level`: None or unknown allotted/remaining → grey; > 50 % left green, ≥ 20 % amber, < 20 % red.
  - `format_gb(mb: float | None) -> str`: `None→"–"`, else one decimal GB (`7567.36→"7.4 GB"`).

- [ ] **Step 1: Write failing tests** covering each `derive_status` row above; `test_data_level_thresholds` (`50.1 % green`, `50 % amber`, `20 % amber`, `19.9 % red`); `test_data_level_unknown_allotted_is_grey`; `test_format_gb`.
- [ ] **Step 2–4:** fail → implement → pass. **Step 5: Checkpoint:** full suite.

### Task 4: Worker emits activity events

**Files:**
- Modify: `app/ui/worker.py` (`AutoLoginWorker.__init__`, `run`, `_log_once_per_state`)
- Test: `app/tests/test_worker_events.py`

**Interfaces:**
- Consumes: `EventStore` (Task 2), `REASON_TEXT` (Task 3).
- Produces: `AutoLoginWorker(tray_ref, events: EventStore | None = None)`; attribute `last_reason: str | None` (reason code of the last failed attempt, cleared on success or when leaving MDI).

Events (text exact): success → `ok "Logged in"`, `login=True`, `duration_s` = POST start → online confirmed; `network_error` → `warn "Portal not reachable, retrying"`, `login=True`; fatal code → `error REASON_TEXT[code]`, `login=True`; other failure → `warn "Login didn't go through, retrying"`, `login=True`; transition into "offline" state from online/captive → `info "Left MDI Wi-Fi"`. The existing log lines stay.

- [ ] **Step 1: Write failing tests**, using the run-once pattern from `tests/test_reliability_fixes.py::test_worker_network_error_skips_settle_and_retries` (patch `ui.worker.check_network_status`, `target_network_available`, `login_with_diagnostics`, `settle_until_online`; stop the loop from inside a patched call): `test_success_event_has_duration`, `test_network_error_event`, `test_fatal_reason_event_and_last_reason`, `test_left_mdi_event_on_transition`, `test_events_never_contain_password`.
- [ ] **Step 2–4:** fail → implement → pass. **Step 5: Checkpoint:** full suite.

### Task 5: Split "start worker at launch" from Start-with-Windows

**Files:**
- Modify: `app/config.py` (`default_config`), `app/ui/tray.py` (`TrayApp.run`)
- Create: `app/startup_choice.py`
- Test: `app/tests/test_startup_choice.py`

**Interfaces:**
- Produces: `startup_action(currently_enabled: bool, wanted: bool) -> Literal["none", "enable", "disable"]` in `startup_choice.py`.
- `TrayApp.run` always calls `start_worker()` (drops the `auto_start_on_launch` check). The Start-with-Windows switch reads `startup.startup_status()`; `auto_start_on_launch` stays in config only so old files load, and nothing reads it for behavior.

- [ ] **Step 1: Failing tests:** `test_startup_action_table` (all four combinations); `test_run_always_starts_worker` (config with `auto_start_on_launch: False` → `start_worker` called; patch `SettingsWindow`, `icon.run`, `load_config`, `get_password`).
- [ ] **Step 2–4:** fail → implement → pass. **Step 5: Checkpoint:** full suite.

### Task 6: CustomTkinter theme and build packaging

**Files:**
- Modify: `app/ui/theme.py` (rewrite), `build/build.spec`, `build/requirements-build.txt`, `app/requirements.txt`
- Delete: `app/tests/test_ui_theme.py`
- Create: `app/tests/test_theme.py`

**Interfaces:**
- Consumes: `Level` from `status.py` (Task 3).
- Produces in `ui/theme.py`:
  - `LEVEL_COLORS: dict[Level, dict[str, tuple[str, str]]]`, keys `"fill"`, `"text"`, `"subtext"`, `"bar"`, each a `(light, dark)` pair for CustomTkinter. Dark values from the approved mockup: green fill `#1f5130` / text `#c8f0c0` / subtext `#a6d99c` / bar `#639922`; amber fill `#5a3a08` / text `#fac775` / bar `#ba7517`; red fill `#5a1d1d` / text `#f7c1c1` / bar `#e24b4a`; grey fill `#2c2d30` / text `#d3d1c7` / bar `#888780`. Light values: same hues at light-mode shades (builder's choice, AA contrast).
  - `SURFACE`, `TILE`, `MUTED_TEXT`: `(light, dark)` pairs; dark = `#17181a`, `#202124`, `#9a9a96`.
  - `set_dark_mode(dark: bool) -> None` (wraps `customtkinter.set_appearance_mode`).
- Pin `customtkinter==5.2.2` in both requirements files; install into `.venv`.
- `build.spec`: add `collect_data_files('customtkinter')` to `datas`, and `'customtkinter'`, `'darkdetect'` to `hiddenimports` (`collect_submodules('customtkinter')`).

- [ ] **Step 1: Failing tests:** `test_every_level_has_all_keys_light_and_dark`; `test_colors_are_hex`; `test_set_dark_mode_calls_ctk` (patch `customtkinter.set_appearance_mode`).
- [ ] **Step 2–4:** fail → implement → pass.
- [ ] **Step 5:** Throwaway build check: `..\.venv\Scripts\python -m PyInstaller ..\build\build.spec --workpath=build --distpath=dist\next --clean --noconfirm` succeeds and `build\build\warn-build.txt` has no `customtkinter` missing-module lines.
- [ ] **Step 6: Checkpoint:** full suite.

### Task 7: Dashboard window

**Files:**
- Create: `app/ui/dashboard.py`
- Delete: `app/ui/controls.py`
- Test: `app/tests/test_dashboard.py`

**Interfaces:**
- Consumes: `Status`, `data_level`, `format_gb` (Task 3); `Usage` (Task 1); `Event` (Task 2); `LEVEL_COLORS` etc. (Task 6).
- Produces: `class Dashboard(ctk.CTkToplevel)` with `__init__(master, *, on_toggle_autologin: Callable[[], None], on_login_now, on_refresh_data, on_toggle_theme, on_open_settings, on_menu_action: Callable[[str], None])`, and render methods `show_status(status: Status, ssid: str, username: str, autologin_on: bool)`, `show_usage(usage: Usage | None, unavailable: bool)`, `show_activity(events: list[Event], last_login: Event | None, today: tuple[int, int])`. Menu action ids: `"open_log"`, `"refresh_data"`, `"reset"`, `"quit"`. Closing the window calls `withdraw()`, never destroys the app.
- Layout and copy exactly as the spec's "Main window" section: status bar (filled, title + `SSID · username`, pill "Auto-login on" green / "Auto-login paused" amber); "Today's data" header with "as of HH:MM ↻" or "Data unavailable"; 2×2 tiles (↓ Download left, ↑ Upload left with "of N GB" + bar; Last login "HH:MM" + "took X.X s"; Today "N logins" + "N failed"); Recent activity up to 8 rows `HH:MM <icon> text` colored by kind (ok green ✓, warn amber ⚠, error red ✕, info grey ○); footer "Log in now", theme toggle (☀/☾), ⚙, ⋯.

- [ ] **Step 1: Failing tests** (real CTk root, withdrawn; skip the module if Tk can't start): `test_show_status_sets_title_and_fill_color`; `test_pill_click_calls_toggle`; `test_show_usage_amber_at_49_percent` (7567.36 of 15360 MB → "7.4 GB", bar color amber); `test_show_usage_unavailable_shows_dashes_and_grey_header`; `test_show_activity_limits_to_8_rows_newest_first`; `test_close_withdraws_not_destroys`; `test_long_username_is_ellipsized` (40-char name fits within the window width).
- [ ] **Step 2–4:** fail → implement → pass. **Step 5: Checkpoint:** full suite.

### Task 8: Settings window

**Files:**
- Modify: `app/ui/settings_window.py` (rewrite on CustomTkinter)
- Test: `app/tests/test_settings_window.py`

**Interfaces:**
- Consumes: `startup_action` (Task 5), `startup.startup_status/enable_startup/disable_startup/is_admin/relaunch_as_admin`, `config.load_config/save_config/set_password/get_password`.
- Produces: `class SettingsWindow(ctk.CTkToplevel)` with `__init__(master, *, first_run: bool = False, on_saved: Callable[[], None] | None = None)` and methods used by tests: `save_credentials() -> bool` (validates, saves), `set_start_with_windows(wanted: bool) -> None`, `set_start_minimized(value: bool) -> None`.
- Content per spec "Settings": username, password with show/hide; Save (credentials + Advanced fields only); switches Start with Windows / Start minimized apply instantly; "Advanced" collapsed (SSID, login URL); disclaimer + "Made by Pawas Aggarwal" small at bottom; first run shows the disclaimer prominently and requires credentials.

- [ ] **Step 1: Failing tests:** `test_save_credentials_rewrites_config_and_keyring` (config file mtime changes even when only the password changed; `set_password` called with the new value); `test_save_credentials_never_requests_admin` (`relaunch_as_admin` not called); `test_start_with_windows_unchanged_no_uac` (`startup_status()` True, wanted True → no elevation, no enable call); `test_start_with_windows_enable_non_admin_requests_elevation_once`; `test_empty_username_shows_inline_error_not_saved`.
- [ ] **Step 2–4:** fail → implement → pass. **Step 5: Checkpoint:** full suite.

### Task 9: Tray controller, polling, data refresh

**Files:**
- Modify: `app/ui/tray.py` (rewrite of `TrayApp` internals; `run_app()` keeps its name), `app/ui/__init__.py` if needed
- Test: `app/tests/test_tray_controller.py`

**Interfaces:**
- Consumes: everything above; `net.check_network_status`, `net.target_network_available`, `net.login_with_diagnostics`, `net.settle_until_online`.
- Produces (module-level, testable without Tk):
  - `usage_due(last_fetch: float | None, now: float, online_on_mdi: bool, interval_s: float = 900) -> bool`: True if online on MDI and (never fetched, ≥ interval since last, or last fetch was on a previous calendar day).
  - `build_tray_icon(level: Level) -> PIL.Image.Image` (current Wi-Fi glyph tinted with `LEVEL_COLORS[level]["bar"]` dark value).
  - `TRAY_MENU_LABELS = ("Open", "Log in now", "Auto-login on", "Quit")` (third label reads "Auto-login paused" when paused, checkmark when on).
- `TrayApp` behavior: a `queue.Queue` drained every 100 ms by `root.after`; status poller thread every 3 s (single-flight) computing `derive_status(..., worker.last_reason)`; usage refresher thread checking `usage_due` every 60 s plus on window open and on ↻; pause/resume = stop/start worker + `info "Auto-login paused"` / `"Auto-login resumed"` event; manual login runs in a thread and reports via events (dialog only for red reasons); Reset… asks via a small dialog with "Clear log", "Reset settings", "Reset everything", "Cancel"; tray icon updated when the level changes; left-click opens the dashboard (default menu item); theme toggle saves `dark_mode` in config and calls `set_dark_mode`, applied at launch; at launch, first run (no username or no password) opens `SettingsWindow(first_run=True)` before anything else, otherwise the dashboard opens unless `minimize_on_start` is true.

- [ ] **Step 1: Failing tests:** `test_usage_due_cases` (never fetched; 899 s vs 900 s; offline → False); `test_usage_due_after_midnight`; `test_build_tray_icon_tint_differs_per_level`; `test_menu_has_four_items`; `test_drain_queue_after_dashboard_closed_is_noop` (queue an update, destroy dashboard, drain → no exception); `test_usage_refresh_failure_posts_unavailable` (patched `fetch_usage` raising `UsageError` → queued `show_usage(None, unavailable=True)` call); `test_pause_and_resume_add_events`; `test_theme_toggle_persists_dark_mode`; `test_first_run_opens_settings_before_dashboard`.
- [ ] **Step 2–4:** fail → implement → pass. **Step 5: Checkpoint:** full suite.

### Task 10: Build and hand-off check

**Files:** none new.

- [ ] **Step 1:** Full suite passes.
- [ ] **Step 2:** Build into `app\dist\next\` (same command as Task 6 Step 5) and copy as `MDI_AutoLogin-v0.1.8.exe`; bump `APP_VERSION` and `version_file.txt` to 0.1.8.
- [ ] **Step 3:** Do not stop or replace the owner's running exe. Hand the owner this checklist to try: window opens from tray left-click; status bar color matches state; pill pauses/resumes; data tiles show today's numbers and ↻ refreshes; theme toggle persists across restart; Settings: password-only Save shows no UAC; toggling Start with Windows prompts once; tray right-click has 4 items; closing the window keeps the app in the tray.
