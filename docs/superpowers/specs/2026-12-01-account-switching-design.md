# Account Switching ("Use") — Design

Date: 2026-12-01 · Version target: 0.4.0 · Builds on `2026-12-01-account-manager-design.md`
(its "Switching (worker)" section, approach A, agreed by the owner: "Yeah go ahead with both").

Owner: "lets add the feature of using the accounts now". Auto-switch stays for later.

## What it does

A **Use** button on every Accounts card except the one this laptop is on. Clicking it makes that account
the active one (the one auto-login uses) and moves this laptop's internet session to it.

## Verified facts (real portal, 2026-12-01)

- Logout = POST to the login URL with every input of client.jsp's first form, in page order, plus
  `mode=193`, `checkClose=1`. No password. Takes effect ~8–10 s later.
- client.jsp has hidden `loggedinuser` while logged in; absent when logged out.
- The running app re-logs whoever is active within ~2 s of seeing the captive portal — so the active
  account must change **before** logging out, or the old account comes straight back.

## Flow (one shared routine, `switching.py`)

`begin_switch(target)`:
1. Remember `old = cfg["username"]`. Save config with `username = target` (and nothing else).
2. Off MDI → done (the next time on MDI, auto-login logs `target` in).
3. On MDI: read the portal user. If someone other than `target` is logged in (or the portal can't be
   read), log out and wait until the portal shows nobody (poll 1 s, up to 25 s).
4. Logout POST fails or the wait times out → restore `username = old`; the switch fails with
   "Couldn't log out of {old name}". The laptop is untouched (still online as old).

After `begin_switch` succeeds the laptop is on the captive portal and `target` is active:
- **Auto-login running:** the worker owns this. `AutoLoginWorker.request_switch(target)` queues the
  switch; the worker runs `begin_switch` in its own loop (so it can't log the old account in
  meanwhile), then its normal flow logs `target` in.
- **Auto-login paused:** the controller runs `begin_switch` on a thread, then the existing manual
  login with the new account. Auto-login stays paused.

**Refused new account** (*my call*, proposed earlier, not objected to): if the first login for
`target` after a switch ends in a fatal reason (wrong password, quota exceeded, account expired, too many
devices), restore `username = old`, record an error event "{target name}: {reason} — back to {old name}",
and let the normal flow log `old` back in. Non-fatal failures (portal not reachable) keep retrying as
today.

Events: info "Switching to {name}…"; then the existing "Logged in"; on failure the messages above.

## Accounts window

- Card gets a **Use** button (left of ✕) on every account except the laptop's (portal) account; off
  MDI (portal unknown) it shows on every account except the active one.
- While a switch runs: every Use button disabled, the target card's state text "Switching…", header
  "Switching to {name}…". When it ends (success or failure) the window re-renders and refreshes the
  "This laptop" marker and numbers.
- ✕ stays hidden on the active account (unchanged).

## Not in scope

Auto-switch; adopting a browser login (portal ≠ active) — still Phase 2 questions.

## Approaches

Same as the parent spec: A (worker owns switching, chosen) vs B (pause/resume around a separate
switcher; rejected — a failure midway could leave auto-login paused).
