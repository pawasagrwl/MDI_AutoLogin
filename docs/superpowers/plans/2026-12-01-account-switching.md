# Account Switching ("Use") Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A "Use" button on each Accounts card moves this laptop to that account (logout old, login new), falling back to the old account if the new one is refused.

**Architecture:** Portal logout/wait in `portal.py`; one shared `begin_switch` in `switching.py`; the worker runs it when auto-login is on, the controller when paused; the Accounts window adds the button and a switching state.

**Tech Stack:** Python 3.11, CustomTkinter 5.2.2, requests, keyring, pytest.

**Spec:** `docs/superpowers/specs/2026-12-01-account-switching-design.md`

## Global Constraints

- Logout never sends a password field. Account-page/portal calls only on MDI (`target_network_available`).
- The active account changes **before** logout; on logout failure it is restored.
- Tk only on the Tk thread. Tests from `app/`: `..\.venv\Scripts\python -m pytest -q -p no:cacheprovider`. No commits.
- Version 0.4.0.

## Review Focus

1. Worker paused mid-switch / app quit mid-switch: no exception, config never left pointing at a half state.
2. Two Use clicks (same or different accounts) while a switch runs: second is ignored.
3. Portal unreachable during step 3: switch fails cleanly, old account restored, laptop untouched.
4. Refused new account: exactly one revert, no ping-pong.
5. Logout form built from a page that has a password input: that field is never sent.

---

### Task 1: Portal logout

**Files:** Modify `app/portal.py`; Test `app/tests/test_portal_logout.py`.
**Produces:** `logout_form(page: str) -> List[Tuple[str, str]]` (first form's inputs in page order incl. duplicates; skips submit/button/checkbox/radio/password and names containing "pass"; nested forms ignored like a browser; `mode`→"193", `checkClose`→"1"); `portal_logout(timeout=10.0) -> bool` (Session GET client page; no `loggedinuser` → False (nothing to do); POST pairs to `LOGIN_POST` with Referer; True on 2xx; `PortalError` on network error); `wait_logged_out(timeout_s=25.0, poll_s=1.0, sleep=time.sleep) -> bool` (True once `portal_logged_in_user()` is None; PortalError counts as "not yet").

- [ ] Tests: form from a fixture with nested logout form + duplicate `username` inputs → exact ordered pairs with overrides; password input excluded; logout returns False and does not POST when nobody logged in; POST data contains no "pass"; network error → PortalError; wait returns True on second poll, False after timeout (fake sleep/clock).
- [ ] FAIL → implement → PASS.

### Task 2: Shared switch routine

**Files:** Create `app/switching.py`, `app/tests/test_switching.py`.
**Produces:** `@dataclass SwitchResult(ok: bool, old: str, message: str)`; `begin_switch(target: str) -> SwitchResult`; `restore_active(username: str) -> None`; `display_name(username) -> str` (account name or username).
Behavior per spec Flow 1–4. Off MDI → ok. Portal user == target → ok without logout. PortalError on read → try logout anyway. Logout PortalError or wait timeout → restore, `ok=False`, message "Couldn't log out of {old name}".

- [ ] Tests (patch `switching.target_network_available`, `portal_logged_in_user`, `portal_logout`, `wait_logged_out`): active changes before logout (assert config inside the logout mock); off-MDI no portal calls; already-on-target no logout; logout failure restores old + message; wait timeout restores.
- [ ] FAIL → implement → PASS.

### Task 3: Worker + controller run the switch

**Files:** Modify `app/ui/worker.py`, `app/ui/tray.py`; Test `app/tests/test_switch_flow.py`.
**Produces:** `AutoLoginWorker.request_switch(username) -> bool` (False if one is pending/running), `switching: bool`, `switch_from: Optional[str]`; worker loop runs pending switch first (emits "Switching to {name}…"; failure emits warn with message); after a successful begin_switch, the first fatal login reason while `switch_from` is set → `restore_active(old)`, error event "{new}: {REASON_TEXT} — back to {old}", clear `switch_from`; first success clears it. Worker reloads config right after the switch (update `_cfg_mtime`, username, password).
`TrayApp.use_account(username) -> bool` (False if a switch is running), `switching_to: Optional[str]`; worker running → `worker.request_switch`; paused → thread: `begin_switch` then (if ok and on MDI) `_manual_login()` which now returns the reason code ("ok", "already_online", fatal codes…); fatal → `restore_active(old)` + error event + `_manual_login()` again. On finish (both paths) post `_switch_done()`: clear `switching_to`, `_render_accounts()`, `refresh_accounts()`, `_render_status()`. Worker path signals finish via a callback `on_switch_done` passed at request time.

- [ ] Tests: worker path calls begin_switch before any login and logs in target; refused target reverts once (second fatal does not revert again); worker request while switching → False; paused path: manual login with new account, fatal → restore + second manual login for old; `use_account` while switching → False; done callback clears `switching_to`.
- [ ] FAIL → implement → PASS.

### Task 4: Use button

**Files:** Modify `app/ui/accounts_window.py` (+ `on_use` callback), `app/ui/tray.py` (pass it, show switching); Test `app/tests/test_accounts_use.py`.
**Produces:** `AccountsWindow(..., on_use: Callable[[str], None] = lambda u: None)`; card attribute `use_btn`; `show_switching(username: Optional[str])` (None = idle: Use buttons enabled; else all disabled, that card "Switching…", header "Switching to {name}…"). Visibility: hidden on the laptop's account; if laptop unknown, hidden on the active account.

- [ ] Tests: Use hidden on laptop card, shown on others; unknown laptop → hidden on active; click calls on_use(username); show_switching disables all and labels the card; show_switching(None) re-enables; controller `use_account_from_window` posts show_switching.
- [ ] FAIL → implement → PASS. Version 0.4.0, full suite, render, build `MDI_AutoLogin-v0.4.0.exe`.
