# MDI AutoLogin: compact dashboard UI redesign

Date: 2026-12-01 · Status: draft for approval

## Intent

The current UI was generated quickly and is hard to use: a large window that is mostly a raw
log, a red disclaimer in the most valuable spot, four small badges carrying the only useful
information, pop-up boxes for routine events, a 10-item tray menu, and an admin (UAC) prompt on
every Settings save.

The owner (the only user) wants a **small window that shows everything important at a glance,
with no clicking**, where **color does the work** of telling states apart. The app lives in the
tray; the window is something to glance at, act on, and close.

## Goals

- Everything important visible at once in a compact window (~340 px wide, height to fit).
- One consistent color language everywhere (window, tiles, activity, tray icon).
- Show today's remaining data (download and upload) from the 24online account page.
- Fewer clicks and interruptions: no pop-ups for routine events, no needless UAC prompts.
- Works and looks right in both dark and light theme; the owner uses dark.

## Non-goals

- No change to the login engine (`net.py` login logic, `worker.py` retry/backoff behavior),
  except adding the events/state the UI needs.
- No low-data warnings or notifications (explicitly declined).
- No multi-account features in the app; `data_probe.py` stays a separate script.
- No macOS/Linux UI work beyond not breaking imports.

## Anti-goals (would make this a failure even if it works)

- Having to click anything to learn whether you're online, whether auto-login is on, or how
  much data is left.
- Raw technical log text (PIDs, paths, watcher lines) in the main window.
- Pop-up boxes for routine outcomes ("Settings saved", "Already online").
- A UAC prompt when the user didn't change Start-with-Windows.
- A big or full-screen window.

## Constraints

- Windows 10/11, Python 3.11, shipped as a PyInstaller **one-file** exe (`build/build.spec`).
- Tray via `pystray` on its own thread; Tk main loop on the main thread; background worker
  thread. All UI updates must happen on the Tk thread.
- Must keep the recent reliability fixes intact (atomic config, per-thread HTTP sessions,
  `PYINSTALLER_RESET_ENVIRONMENT`, single-instance tree check). All existing tests keep passing.
- Credentials stay in Windows Credential Manager (`keyring`), never logged.

## Approaches considered

1. **Restyle the existing Tkinter/ttk UI.** No new dependency, but rounded tiles, pills and
   bars must be hand-drawn on canvases; more custom code, weaker high-DPI result.
2. **CustomTkinter (chosen).** Rounded frames, pill buttons, switches, progress bars and
   light/dark theming built in; ~2 MB larger exe; stays on Tk so the tray/worker/threading model
   is unchanged. Needs its theme data files bundled by PyInstaller.
3. **HTML/CSS window via pywebview.** Pixel-perfect, but depends on the Edge WebView2 runtime,
   slower to open and heavier in memory for an always-running tray app.

Dropped: Qt/PySide6 (adds 60–100 MB for no gain). The owner handed over the "how"; CustomTkinter
is the builder's pick, accepted by the owner ("go on").

## The design (decided with the owner)

### Main window ("dashboard"), top to bottom

```
┌──────────────────────────────────────┐
│ ⌔ Online                [▶ Auto-login on] │  status bar, filled with status color
│ MDI · student_main                  │
├──────────────────────────────────────┤
│ Today's data            as of 11:40 ↻│  section header line (kept from layout A)
│ ┌───────────────┐ ┌───────────────┐  │
│ │↓ Download left│ │↑ Upload left  │  │  2×2 tile grid (from layout B)
│ │ 9.4 GB        │ │ 14.6 GB       │  │  number + bar colored by % left
│ │ of 15 GB ▓▓▓░ │ │ of 15 GB ▓▓▓▓ │  │
│ ├───────────────┤ ├───────────────┤  │
│ │Last login     │ │Today          │  │
│ │ 11:53         │ │ 3 logins      │  │
│ │ took 1.7 s    │ │ 0 failed      │  │
│ └───────────────┘ └───────────────┘  │
├──────────────────────────────────────┤
│ Recent activity                      │  last ~5–8 meaningful events,
│ 11:53 ✓ Logged in                    │  plain words, colored by type
│ 11:51 ⚠ Portal not reachable, retrying│
│ 02:24 ○ Left MDI Wi-Fi               │
├──────────────────────────────────────┤
│ [Log in now]           [☾] [⚙] [⋯]  │  theme toggle left of settings
└──────────────────────────────────────┘
```

- **Status bar**: whole bar filled with the status color. Line 1: icon + state word. Line 2:
  `SSID · username`.
- **Auto-login switch**: a clickable pill inside the status bar. On = green pill "Auto-login on";
  off = amber pill "Auto-login paused". Clicking toggles the worker (replaces the old
  Start/Stop button and the separate Pause button). The status bar keeps showing the real
  network state when paused; the pause is also added to Recent activity.
- **Pause lasts only until the app restarts (owner's decision).** Auto-login always starts when
  the app launches; the pause is never saved. Today one config key, `auto_start_on_launch`,
  means both "start the worker at launch" and "Start with Windows". Split it: the worker always
  starts at launch, and the Start-with-Windows switch reflects the real registration
  (`startup_status()`), with the old key kept only for migration.
- **Today's data**: header line "Today's data" left, "as of HH:MM ↻" right (↻ refreshes).
  Four tiles in a 2×2 grid:
  - ↓ Download left: big number, "of N GB", bar (from "Cycle Download Data Transfer").
  - ↑ Upload left: same (from "Cycle Upload Data Transfer").
  - Last login: time of last successful login + "took X s".
  - Today: count of successful logins and failed attempts today.
  - Data number and bar colors: green > 50 % left, amber 20–50 %, red < 20 %.
  - If the account page can't be read: tiles show "–" and the header shows "Data unavailable"
    in grey. Never a pop-up.
- **Recent activity**: plain-language events, newest first, colored by type. No PIDs, paths or
  internal lines (those stay in the log file only).
- **Footer**: "Log in now" (the one primary action), then right-aligned theme toggle (sun/moon,
  switches instantly and persists), ⚙ Settings, ⋯ menu.

### Color language (same meaning everywhere)

| Color | Meaning |
|---|---|
| Green | Online / ok / plenty of data |
| Amber | Captive portal or logging in, retrying, paused, 20–50 % data |
| Red | Login failed (wrong password, quota, expired…), < 20 % data |
| Grey | Not on MDI Wi-Fi, inactive, data unavailable |

### Status states (status bar + tray icon)

| State | Color | Text |
|---|---|---|
| Online | green | "Online" |
| On MDI, not online (captive portal / logging in) | amber | "Logging in…" |
| Login POST can't reach the portal | amber | "Portal not reachable" |
| Last attempt failed with a known reason | red | e.g. "Wrong password", "Data quota exceeded" |

Builder's call: the existing detection can't tell "captive" from "on MDI with no internet" (a
failed probe counts as captive, which the worker relies on), so there is no separate
"No internet" state; `net.py` detection stays as is.
| Not connected to MDI | grey | "Not on MDI Wi-Fi" |

### Data refresh

- Source: the 24online "My Account" page, using the saved credentials, same flow as
  `data_probe.py` (login POST to `/24online/servlet/MyAccountManager`, then read
  `/myaccount/redirectaccountstatus.do`). This is separate from the internet login and must not
  affect it.
- When: on window open, every 15 minutes while online on MDI, and on ↻. Runs in a background
  thread.
- The cycle is daily: the account page labels it "Data Transfer Cycle: Daily".
- Account-page login/logout does **not** end the internet session: on 2026-12-01 the probe ran
  (login, read, best-effort logout) while online, and the app log showed no drop to captive.
  Whether that run found a Logout link is unknown; the builder should log it once to confirm.
  Keep the logout step so account-page sessions don't pile up, but only follow a link on the
  `myaccount` pages, never the captive-portal logout.
- **Verified 2026-12-01** against the real portal with `data_probe.py` (own account): the cycle
  rows read correctly (download 15.00 GB allotted, 7.61 GB used, 7.39 GB remaining; upload
  15.00 GB, 968.61 MB, 14.05 GB). Values mix units (MB and GB); parse both.
- The yearly "Upload/Down Data Transfer" rows on the owner's page have a different column layout
  than the earlier screenshot ("remaining" ≈ "used"), so **locate columns by header text**
  (Allotted / Used / Remaining) rather than by position. The yearly rows are not displayed.

### Settings (⚙), small separate window

- Username and password (show/hide eye). Saved with an explicit Save button.
- Start with Windows, Start minimized: on/off switches that apply instantly.
- "Advanced" collapsed section: Wi-Fi name (SSID) and login URL as normal editable fields.
- **UAC only when Start-with-Windows is actually toggled**, never on credential saves.
- The disclaimer and "Made by …" move here (small, at the bottom). The disclaimer is also shown
  once during first-run setup.

### ⋯ menu

Open log file · Refresh data · Reset… (one item that asks what to clear: log / settings /
everything) · Quit.

### Tray

- Left-click opens the dashboard; the icon is tinted with the current status color.
- Right-click menu, 4 items: Open · Log in now · Auto-login on/off · Quit.

### Pop-ups

None for routine outcomes; results appear in Recent activity or inline. Real problems that need
action (wrong password, first-run missing credentials) may still use a dialog.

### Window behavior

- Compact, about 340 px wide, height fits content, not resizable.
- Closing the window hides it; the app keeps running in the tray. Quit is in ⋯ and the tray.
- First run (no credentials): show Settings first, then the dashboard.

## Builder's calls (decided by the builder, open to the owner's correction)

- Activity events are structured (time, type ok/warn/error/info, text), emitted by the worker
  and manual login, kept as a small persisted list in the app data folder so "Today" counts and
  Recent activity survive an app restart.
- Worker → UI updates go through a thread-safe queue polled on the Tk thread.
- The data-fetch code moves from `data_probe.py` into an app module; `data_probe.py` reuses it.
- Light theme uses the same four colors with light-mode shades.

## Left to the builder

Exact spacing, fonts and sizes; icon choices; number formatting (e.g. "9.4 GB" vs "9.44 GB");
exact event wording; how many activity rows fit (5–8); code structure and tests.
