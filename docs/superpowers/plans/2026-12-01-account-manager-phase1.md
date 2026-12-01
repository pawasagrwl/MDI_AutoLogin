# Account Manager (Phase 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Save several MDI accounts, add them one by one or from a CSV, and see each account's data left today (plus which one this laptop is on) in an Accounts window opened from the dashboard.

**Architecture:** Pure account-list logic in `accounts.py` (config + keyring), the CSV parser moved from `data_probe.py` into `accounts_csv.py`, portal identity in `portal.py`, a pure view `ui/accounts_window.py`, and wiring in the existing controller `ui/tray.py` (background fetches post to the Tk queue, as today).

**Tech Stack:** Python 3.11, CustomTkinter 5.2.2, requests, keyring, pytest.

**Spec:** `docs/superpowers/specs/2026-12-01-account-manager-design.md` (Phase 1 only)

## Global Constraints

- Account-page sign-ins only when `target_network_available(cfg)` is true; a password never leaves campus.
- Passwords never shown, logged, or put in events/summaries; keyring service `config.SERVICE_NAME`.
- `cfg["username"]` keeps meaning the active account; nothing else changes meaning.
- All Tk calls on the Tk thread (threads `_post` to the queue).
- Tests: from `app/`, `..\.venv\Scripts\python -m pytest -q -p no:cacheprovider`. No commits (owner commits).
- Version `0.3.0` in `config.APP_VERSION` and `version_file.txt`.

## Review Focus

1. Off MDI: opening Accounts / ↻ / import must not call `fetch_usage` (cards keep last numbers, header says "Not on MDI Wi-Fi").
2. ↻ pressed while a refresh runs: no second refresh thread (later press is ignored or queued once).
3. Window closed while fetches run: no exception escapes; later posts are no-ops.
4. Removing an account while its fetch runs: its result is dropped, no card reappears.
5. CSV skip reasons never contain cell contents (only line number + reason).

---

### Task 1: Accounts list (config + keyring)

**Files:** Create `app/accounts.py`, `app/tests/test_accounts.py`; Modify `app/config.py` (`default_config` gets `"accounts": []`; `load_config` migration).

**Interfaces — Produces:**
- `@dataclass(frozen=True) class Account: name: str; username: str`
- `class AccountError(Exception)` — message safe to show.
- `list_accounts(cfg: dict | None = None) -> List[Account]` (loads config when None)
- `add_account(name: str, username: str, password: str) -> Account` — strips; empty username/password → `AccountError("Enter a username and password.")`; duplicate (case-insensitive) → `AccountError("That account is already saved.")`; name defaults to username; keyring before config.
- `remove_account(username: str) -> None` — active account → `AccountError("Switch to another account before removing this one.")`; deletes its keyring password.
- `upsert_accounts(rows: Iterable[Tuple[str, str, str]]) -> Tuple[List[str], List[str]]` — returns (added usernames, updated usernames); existing → password updated, name kept.
- `rename_active(old: str, new: str) -> None` — Settings rule: entry `old` → `new` in place (name kept; created as "Main" if list empty or old missing); deletes old keyring password when old != new (case-sensitive compare, keyring is case-sensitive).
- `delete_all_passwords() -> None` — every saved account's keyring entry (used by Reset).
- `config.load_config`: when `accounts` empty and `username` set → `[{"name": "Main", "username": username}]` (in memory; saved on next save).

- [ ] Step 1: tests — `test_migrates_single_username_to_main`, `test_add_then_list_keeps_order_and_password`, `test_add_duplicate_case_insensitive_rejected`, `test_add_requires_username_and_password`, `test_remove_deletes_password`, `test_remove_active_rejected`, `test_upsert_adds_and_updates_keeping_name`, `test_rename_active_replaces_entry_and_old_password`, `test_rename_active_creates_main_when_empty`, `test_delete_all_passwords`. Use `temp_config_dir`, `mock_keyring`.
- [ ] Step 2: run → FAIL (module missing). Step 3: implement. Step 4: run → PASS + full suite green.

### Task 2: CSV parser moved into the app

**Files:** Create `app/accounts_csv.py`, `app/tests/test_accounts_csv.py`; Modify `../data_probe.py` (outside repo) to import it.

**Interfaces — Produces:** `read_accounts_csv(path: Path) -> Tuple[List[Tuple[str, str, str]], List[Tuple[int, str]]]` — rows (name, username, password) and skipped (line_no, reason). Reasons exactly: `"not enough columns"`, `"username or password is empty"`, `"duplicate username"`. Same parsing rules as `data_probe.read_accounts` (spec CSV section). `data_probe.read_accounts(path)` becomes a wrapper that logs each skipped line as before and returns rows.

- [ ] Step 1: tests — header any order (`password,name,username`), headerless 3 col, 2 col (name ""), `;` delimiter, `#` comment and blank lines, unquoted comma glued into last-column password, empty password skipped with line number, duplicate skipped, cp1252 file with `é` in name, utf-8-sig BOM header, and `test_skip_reasons_never_contain_cell_text`.
- [ ] Step 2: FAIL. Step 3: implement (move code). Step 4: PASS; run `py -3.11 ..\data_probe.py --help`-equivalent import check: `..\.venv\Scripts\python -c "import sys; sys.path.insert(0,'..'); import data_probe"` from `app/` → no error.

### Task 3: Portal identity

**Files:** Create `app/portal.py`, `app/tests/test_portal.py`.

**Interfaces — Produces:** `CLIENT_PAGE = "https://172.16.16.16/24online/webpages/client.jsp"`; `parse_logged_in_user(page: str) -> Optional[str]` (value of hidden `loggedinuser`, quotes `'`/`"` or none; empty → None); `portal_logged_in_user(timeout: float = 6.0) -> Optional[str]` — GET (verify=False), raises `PortalError` on `requests.RequestException`.

- [ ] Step 1: tests — logged-in snippet (`<input type="hidden" name="loggedinuser" value="user_a" />`), unquoted-type variant, logged-out page (no field) → None, empty value → None, network error → `PortalError` (patch `portal.requests.get`).
- [ ] Step 2: FAIL. Step 3: implement. Step 4: PASS.

### Task 4: Settings and Reset follow the accounts list

**Files:** Modify `app/ui/settings_window.py` (`save_credentials`), `app/ui/tray.py` (`reset_settings`); Test `app/tests/test_accounts_settings.py`.

**Interfaces — Consumes:** `rename_active`, `delete_all_passwords`, `list_accounts` (Task 1).

- `save_credentials`: after `set_password(user, pwd)`, call `rename_active(old_username, user)` before writing the rest of config (reload cfg after it).
- `reset_settings`: `delete_all_passwords()` replaces the single-username delete.

- [ ] Step 1: tests — `test_settings_username_change_renames_entry` (accounts Main/a + Test/b, active a → save as a2: list is Main/a2, Test/b; keyring has no `a`), `test_settings_first_save_creates_main`, `test_reset_deletes_every_account_password` (TrayApp with patched pystray, as in `test_tray_controller.py`).
- [ ] Step 2: FAIL. Step 3: implement. Step 4: PASS + full suite.

### Task 5: Accounts window (view)

**Files:** Create `app/ui/accounts_window.py`, `app/tests/test_accounts_window.py`.

**Interfaces — Produces:** `AccountsWindow(ctk.CTkToplevel)(master, *, on_refresh: Callable[[], None], on_add: Callable[[str, str, str], Optional[str]], on_remove: Callable[[str], None], on_import: Callable[[], None])` — `on_add` returns an error text or None (success → form collapses and clears).
Methods: `show_accounts(accounts: List[Account], active: str)` (rebuilds cards in order; active card's ✕ disabled), `show_card(username: str, usage: Optional[Usage], state: Literal["idle", "checking", "ok", "failed"], when: Optional[float] = None)`, `show_laptop_user(username: Optional[str])` ("This laptop" pill on that card only), `show_header(text: str)`, `show_summary(text: str)` (below the buttons; "" hides). Attributes for tests: `cards: Dict[str, Card]` where Card has `down_value`, `down_bar`, `up_value`, `laptop_pill`, `remove_btn`, `state_label`; `add_form`, `ent_name`, `ent_user`, `ent_pwd`, `form_error`; `summary_label`, `header_label`.
Layout: header row ("Today's data · as of HH:MM" + ↻), `CTkScrollableFrame` of cards (fill both, expand), bottom row "+ Add account" / "Import CSV…", inline add form (hidden until "+ Add account"), summary label. Resizable, `geometry("400x480")`, `minsize(340, 360)`, title "Accounts". Card colors via `status.data_level` / `LEVEL_COLORS`, values via `format_gb`; "of 15.0 GB" line; state "checking" → "Checking…" muted, "failed" → "Sign-in failed" red subtext, "ok"/"idle" → blank. ✕ asks `ask_yes_no(APP_NAME, f"Remove {name} ({username})? Its saved password is deleted too.")` (from `ui.messages`), then `on_remove(username)`. Password entry `show="•"`. Close = destroy.

- [ ] Step 1: tests — cards in order with names/usernames; active ✕ disabled, others enabled; `show_card` ok sets "7.4 GB" and green/amber/red bar color by level; failed shows "Sign-in failed"; checking shows "Checking…"; laptop pill visible only on that user; add form: empty fields → `on_add` not called and inline error; `on_add` returning "That account is already saved." shows it and keeps the form; success clears and hides; remove confirmed calls `on_remove`, declined doesn't (patch `ui.accounts_window.ask_yes_no`); summary text shown; window resizable.
- [ ] Step 2: FAIL. Step 3: implement. Step 4: PASS.

### Task 6: Controller wiring + dashboard button

**Files:** Modify `app/ui/dashboard.py` (footer "Accounts" button after "Log in now", new callback `on_open_accounts`), `app/ui/tray.py`; Test `app/tests/test_accounts_controller.py`; update existing Dashboard constructions in tests (add the callback).

**Interfaces — Consumes:** Tasks 1–5. **Produces on `TrayApp`:** `open_accounts()` (one instance; re-open lifts), `refresh_accounts(usernames: Optional[List[str]] = None)` (starts at most one background refresh; a press during a run is ignored), `account_usage: Dict[str, Tuple[Optional[Usage], str, Optional[float]]]` (usage, state, fetched_at), `add_account_from_window(name, user, pwd) -> Optional[str]`, `remove_account_from_window(username)`, `import_csv_from_window()`.
- Refresh thread: `cfg = load_config()`; off MDI → post header "Not on MDI Wi-Fi" and stop. Else post header "Checking…", read `portal_logged_in_user()` (PortalError → None) and post it, then per account: skip if removed meanwhile; post "checking"; `fetch_usage(user, get_password(user))` → "ok" / `UsageError` → "failed"; store in `account_usage`; post card. End: header "Today's data · as of HH:MM". The active account's result also updates `self.usage` / dashboard (same object as `_refresh_usage_once`).
- Import: `filedialog.askopenfilename(parent=window, filetypes=[("CSV", "*.csv"), ("Text", "*.txt"), ("All files", "*.*")])`; cancel → nothing. `read_accounts_csv` → `upsert_accounts` → summary `"Added N · updated M · skipped K (line 4: username or password is empty; …)"` (omit zero parts; at most 3 skip reasons then "…"); rebuild cards; refresh only added+updated; then `ask_yes_no(APP_NAME, f"Delete {name}? It holds plain-text passwords. This can't be undone.")` → `os.remove` (OSError → summary adds "Couldn't delete the file").
- On open: `show_accounts`, paint cached `account_usage`, then `refresh_accounts()`.

- [ ] Step 1: tests (fetch/portal/target patched): off-MDI refresh never calls `fetch_usage`; on MDI fetches each in order and stores ok/failed; second `refresh_accounts` while first runs starts no thread (use an Event-blocked fake fetch); removed-during-refresh account not stored; import summary counts + skip text, deletes file only on yes; add duplicate returns error text; dashboard has Accounts button calling `on_open_accounts`.
- [ ] Step 2: FAIL. Step 3: implement. Step 4: PASS + full suite.

### Task 7: Version + build

**Files:** `app/config.py`, `app/version_file.txt`.

- [ ] Bump to 0.3.0; full suite green; render the Accounts window with sample data via a scratch script and look at it; build `--distpath=dist/next`, copy as `MDI_AutoLogin-v0.3.0.exe`.
