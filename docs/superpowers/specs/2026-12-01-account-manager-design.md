# Account Manager — Design

Date: 2026-12-01 · App version target: 0.3.0 · Status: window sketch and switching approach A agreed in conversation; scope cut to Phase 1 by the owner

## Intent

The owner has several MDI accounts (some for testing). They want to keep them all in the app, see each
one's data left for today side by side, log this laptop in as any of them, and optionally have the app
switch to another account on its own before the current one runs out of data.

## Goals

- Save several accounts (a display name + username; password in Windows Credential Manager, as today).
- One window, opened from a button on the dashboard, showing today's download/upload left for every
  account, colored with the dashboard's color language.
- Mark the account this laptop is logged in as right now (from the portal, not from config).
- "Use" on any account switches this laptop to it.
- Optional auto-switch: when the account in use drops below a threshold (default 200 MB download
  left, editable), switch to the saved account with the most download left. A "Data quota exceeded"
  login refusal also triggers a switch.

## Non-goals

- No change to the dashboard layout other than one new footer button.
- No upload-based switching (download is the limit that runs out).
- No scheduling (e.g. "use account B at night").
- `data_probe.py` stays as is.

## Scope: Phase 1 now, Phase 2 later

The owner: "right now lets focus on being able to see accounts, we'll keep the auto switching as low
priority and build it later."

**Phase 1 (build now):** save several accounts, add/remove them, see every account's data left today
in the Accounts window, and the "This laptop" marker. Everything below marked *(Phase 2)* is not built
now.

**Phase 2 (later):** the "Use" button (manual switch), auto-switch, portal logout. *My call:* "Use"
moves to Phase 2 with auto-switch because both need the same logout-and-switch logic. Open questions
for Phase 2, from the builder check:
- Portal and config disagree outside a switch (e.g. logged in as B from a browser): adopt, override, or
  only show? Proposed: adopt if B is a saved account.
- New account refused after a successful logout: proposed — try the next account with data, else go
  back to the previous one; a `quota_exceeded` refusal skips the 10-minute anti-ping-pong wait.

**Settings rule (Phase 1, my call):** Settings keeps editing *the active account's* login. Changing the
username there renames that same entry in `accounts` in place (display name kept) and deletes the old
username's keyring password. On first run (empty `accounts`) it creates the entry. New accounts are
added only in the Accounts window.

## Anti-goals (a failure even if it "works")

- A password leaves campus, is logged, or is shown anywhere. (Same rule as the data fetch: account-page
  sign-ins only when `target_network_available(cfg)` is true.)
- Auto-login fights a switch: logs the old account straight back in (seen in the logout tests: the
  running app re-logged the old account within 2 s).
- Switching ping-pongs between accounts, or loops when every account is low.
- A failed switch leaves the laptop offline with auto-login paused.

## Verified facts (2026-12-01, real portal, owner's account)

- Internet logout: `POST https://172.16.16.16/24online/servlet/E24onlineHTTPClient` with every input of
  the first form on `GET /24online/webpages/client.jsp`, in page order (browser behavior; the logout
  button sits in a nested form that browsers ignore), with `mode=193` and `checkClose=1`. No password
  is needed or sent. Fields seen: mode, isAccessDenied, url, message, regusingpinid, checkClose,
  sessionTimeout, guestmsgreq, logintype, orgSessionTimeout, chrome, alerttime, timeout, popupalert,
  dtold, mac, servername, temptype, selfregpageid, leave, macaddress, ipaddress, loggedinuser,
  username, username1, saveinfo.
- The cut-off takes effect roughly 8–10 s after the POST; until then the laptop stays online.
- `client.jsp` names the logged-in account in `<input type="hidden" name="loggedinuser" value="…">`
  when logged in; the field is absent when logged out.
- The account-page data read (`usage.fetch_usage`) works for any account and does not affect the
  internet session.

## Approaches considered

- **A. The worker owns switching (chosen).** `AutoLoginWorker` gets a "switch to X" request: make X
  the active account, log out, wait until the portal shows nobody logged in, then its normal loop logs
  X in. "Use" and auto-switch both just ask the worker. Nothing else logs in, so nothing can fight it.
- B. A separate switcher pauses auto-login, switches, resumes. Simpler, but a failure midway can leave
  auto-login paused — an anti-goal.

## Design

### Data model (config.json)

- `accounts`: list of `{"name": str, "username": str}`, order = display order. Passwords stay in
  keyring under `SERVICE_NAME` / username.
- `username` stays and means **the active account** (the one auto-login uses). Everything that reads
  it today keeps working.
- `auto_switch`: `{"enabled": false, "threshold_mb": 200}`. Off by default. *(Phase 2)*
- Migration on load: if `accounts` is empty and `username` is set, `accounts = [{"name": "Main",
  "username": username}]`. Settings changes follow the Settings rule above.

### Portal identity & logout (new `portal.py`; only `portal_logged_in_user` is Phase 1)

- `portal_logged_in_user(cfg) -> Optional[str]`: GET client.jsp, return `loggedinuser` or None.
  Raises/returns None on network errors (caller treats unknown as unknown, not as logged out).
- `portal_logout(cfg) -> bool`: GET client.jsp in a session, rebuild the first form's fields in page
  order, set mode=193 / checkClose=1, POST with Referer client.jsp. Returns True if the POST got a
  2xx. Never sends a password field.
- `wait_logged_out(cfg, timeout_s=25) -> bool`: poll `portal_logged_in_user` every 1 s until None.

### Switching (worker) *(Phase 2)*

- `AutoLoginWorker.request_switch(username, reason)` stores a pending switch and wakes the loop.
- Loop, before the normal check: if a switch is pending:
  1. Save config with `username = target` (so the mtime reload and every reader agree).
  2. If on MDI and the portal shows someone logged in, `portal_logout`, then `wait_logged_out`.
  3. Clear the pending switch; the normal flow sees the captive portal and logs the target in.
  Events: info "Switching to {name}" (with reason: "you chose it" / "{old} below 200 MB" /
  "{old} out of data"), then the existing "Logged in" event; on logout failure warn
  "Couldn't log out of {old_name}" and the old account stays active (config restored).
- If the worker is paused when "Use" is clicked: change the active account; if on MDI, log out and
  run the existing manual login with the new account (same code path as "Log in now"). Auto-login
  stays paused.
- Off MDI: "Use" only changes the active account.

### Auto-switch *(Phase 2)*

- Only when `auto_switch.enabled` and the worker is running and on MDI.
- The controller already fetches the active account's usage every 15 min. While auto-switch is on and
  the active account has under 1 GB download left, fetch it every 2 min instead.
- Trigger when active download remaining < threshold (or a login returns `quota_exceeded`).
- Choose the account with the most download left among the others, using usage fetched within the
  last 15 min (fetch any older ones first). Candidates must be above the threshold; if none is, do not
  switch: add one warn event "No other account has data left" (once per day), and keep the current one.
- After any switch, no further auto-switch for 10 minutes (anti ping-pong).

### Accounts window

Opened from a new "Accounts" text button in the dashboard footer, next to "Log in now". A
`CTkToplevel`, resizable, starts ~400×480, one instance at a time (re-open = raise).

```
┌ Accounts ──────────────────────────────────────┐
│ Today's data · as of 18:41                   ↻ │
│ ┌────────────────────────────────────────────┐ │
│ │ Main  student_main          [This laptop] │ │
│ │ ↓ 7.4 GB left of 15.0 GB   ▓▓▓▓▓░░░░        │ │
│ │ ↑ 14.1 GB left                      [✕]    │ │
│ └────────────────────────────────────────────┘ │
│  … one card per account (scrolls) …            │
│ [+ Add account]  [Import CSV…]                 │
└────────────────────────────────────────────────┘
```

- Card colors: download value/bar use `data_level` (green > 50 %, amber ≥ 20 %, red < 20 %, grey
  unknown). "This laptop" pill on the account the portal reports; "Active" text on the account
  auto-login uses when the two differ (e.g. mid-switch). (Phase 2 adds "Use" and the auto-switch checkbox.)
- On open and on ↻: fetch every account's usage one after another on a background thread (only on
  MDI; off MDI show "Not on MDI Wi-Fi" in the header and keep the last numbers with their time). A
  card shows "Checking…" while its fetch runs, "Sign-in failed" (red text) on `UsageError`.
- ✕ asks for confirmation, deletes the entry and its keyring password. The active account cannot be
  removed (button disabled) — switch first.
- "+ Add account" expands an inline form: name, username, password, Save/Cancel. Save stores the
  password in keyring and appends the account; then its card fetches data (which also proves the
  password). Duplicate usernames are rejected inline.
- *(Phase 2)* Auto-switch checkbox + MB entry save to `auto_switch` immediately.

### CSV import (Phase 1, added by the owner)

Owner: "what if i also want to upload a csv?" → "yeah go ahead". Built as a bulk add to the same
accounts list (*my call*: the owner didn't say whether the CSV is their test accounts or committee
accounts; a separate view-only committee list + "Export limits to text" can come later).

- "Import CSV…" button next to "+ Add account" opens a file picker (`*.csv`, `*.txt`, all files).
- Format = `data_probe.py`'s: name, username, password; optional header row matched by names in any
  order; headerless 3 columns = name, user, password; 2 columns = user, password; `,` `	` `;`
  delimiters; `#` comment lines; utf-8-sig or cp1252; an unquoted comma in a last-column password is
  glued back. The parser moves into the app (`accounts_csv.py`) and returns the skipped lines with a
  reason; `data_probe.py` imports it from there (one parser, same behavior).
- Each row: password → keyring. Username already saved → password updated, existing display name kept
  (*my call*: re-importing a fresh CSV fixes changed passwords). New username → appended (name = CSV
  name, or the username if blank).
- Summary shown in the window: "Added 5 · updated 2 · skipped 1 (line 4: password is empty)".
  Passwords are never shown or logged; skip reasons never include cell contents beyond the line number.
- New/updated accounts then fetch their data (this also proves each password).
- Then a yes/no prompt: "Delete <file name>? It holds plain-text passwords. This can't be undone." Yes
  deletes the file; No keeps it.

### Other touch points

- Reset settings / everything: delete keyring passwords of all accounts.
- Dashboard status line keeps showing the active account (display name when it has one).
- Version 0.3.0 (new feature).
- The "This laptop" marker reads the portal at most when the window opens and on ↻ (not on a timer).

## Left to the builder

File split (e.g. `accounts.py` for pure list/selection logic, `ui/accounts_window.py` for the view),
exact widget code, test structure. Pure logic (migration, Settings rename rule; Phase 2: candidate choice, cooldown, threshold) must
be unit-tested without network; portal logout/identity parsing tested against saved HTML fixtures
(no real credentials in fixtures — replace usernames with placeholders).
