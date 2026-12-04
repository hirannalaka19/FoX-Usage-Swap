# FoX Usage Swap

A small Windows app that shows the usage limits of all your Claude Code accounts and switches between
them, by hand or automatically. It is a window over [cswap](https://pypi.org/project/claude-swap/)
(claude-swap), the command-line account switcher for Claude Code.

| Account in use | All accounts | Compact list |
| --- | --- | --- |
| ![Main window](docs/img/main.png) | ![All accounts](docs/img/all-accounts.png) | ![Compact list](docs/img/compact.png) |

The accounts in these pictures are made up (`python tools/demo.py`).

## Contents

- [What you get](#what-you-get)
- [Requirements](#requirements)
- [Install](#install)
- [The main window](#the-main-window)
- [Switching accounts](#switching-accounts)
- [Auto-switch](#auto-switch)
- [Tray, taskbar, bubble and notifications](#tray-taskbar-bubble-and-notifications)
- [Keys](#keys)
- [Settings](#settings)
- [Updates](#updates)
- [Signing in, backup and folders](#signing-in-backup-and-folders)
- [Where data is kept](#where-data-is-kept)
- [Uninstall](#uninstall)
- [Development](#development)
- [Troubleshooting](#troubleshooting)

## What you get

- The 5-hour, 7-day and per-model limits of every account, refreshed every minute, with the time
  each one resets and whether you are ahead of pace.
- One click (or one key) to switch the account Claude Code uses. Open chats follow on their next message.
- Auto-switch: when the account in use fills up, the app moves to one that has room, also while it
  sits in the tray.
- A strip with the account in use and its limits on your second monitor while the window is in the tray.
- Usage on the taskbar button and in an optional floating bubble.
- Windows notifications with buttons when a limit is nearly used up, a limit resets or a login is about to expire.
- Sign-in for new and expired accounts, account backup and restore, folder-to-account mapping, usage history as CSV.
- Updates itself from this repository's releases, after asking.

## Requirements

- Windows 10 or 11
- [cswap](https://pypi.org/project/claude-swap/) 1.4.0 or newer, with at least one account added
  (`uv tool install claude-swap`, then `cswap add`)
- Claude Code, for signing in to accounts (found on PATH or inside the VS Code extension)

Python is only needed when you run or build from source (the tests run on Python 3.13).

## Install

### Download (no Python needed)

1. Open the [latest release](../../releases/latest) and download `FoXUsageSwap.exe`.
2. Run it. It asks once whether to install:
   - **Yes** copies it to `%LOCALAPPDATA%\Programs\FoX Usage Swap`, adds Desktop and Start Menu
     shortcuts and an entry under Windows' Installed apps. No admin rights are needed.
   - **No** runs it from where it is, without installing.

The .exe is not code-signed, so Windows SmartScreen may show "Windows protected your PC" the first
time. Choose "More info", then "Run anyway", or build it yourself as shown below.

### Build it yourself

```
python -m pip install -r requirements-dev.txt
python build_exe.py --install
```

This builds `dist\FoXUsageSwap.exe` and installs it the same way. Leave out `--install` to only build.

### Run from source

```
python -m pip install -r requirements.txt
pythonw FoXUsageSwap.pyw
```

`python tools/demo.py` starts the app with made-up accounts, without touching cswap or your settings.

## The main window

The window opens in the top right corner of the right-most monitor and remembers where you put it. It starts by showing only
the account Claude Code is using; the bar below it sums up the others. Click "Show all accounts"
(or press Ctrl+L) to see every account.

| Details opened | Light theme |
| --- | --- |
| ![Details](docs/img/details.png) | ![Light theme](docs/img/main-light.png) |

Each account card shows:

- A ring per limit: 5-hour, 7-day and any model limit the account reports (for example Fable), with
  the time until it resets and whether you are ahead of pace.
- The plan, with its own icon: Free, Pro, Max, Ultra, Team or Enterprise.
- Tags: ACTIVE (in use), MAIN (your main account), BEST NEXT (most room), PAUSED (left out of
  auto-switch), and the model you chose to watch.
- When the login expires, and a Re-login button when it has.
- Details: organization, role, a usage graph, notes, the folders mapped to the account and cswap's
  own per-account settings.

The strip at the top shows the account in use, the best one to switch to next and the auto-switch
state. Search, sort (your own order by dragging, most room left, or name) and the compact list are
in the toolbar. The "..." menu on a card has the less common actions: open a terminal as that
account, make it the main account, move it to the top, rename, edit its note, re-login, copy the
switch command or the email, remove. Pausing an account for auto-switch, its own switch level, its
priority and its mapped folders are edited in the card's details.

The maximize button does not go full screen: it stretches the window to the full height of the
screen in place. Press it again to restore.

The settings window and every dialog open on the monitor the main window is on.

## Switching accounts

- The switch button on a card.
- Ctrl+1 to Ctrl+9 for the first nine accounts in your own order, Ctrl+B for the one with most room.
- Ctrl+Alt+B from anywhere in Windows.
- The tray menu, or the "Switch to best" button on a usage notification.

The app runs `cswap switch N`. An account whose saved login has expired is not switched to; the app
offers to sign in again instead.

## Auto-switch

When it is on, the app checks the account Claude Code is using every minute, also while it sits in
the tray. When that account reaches the chosen level, the app switches to another account that is
below that level and has no limit used up, and tells you.

![Auto-switch settings](docs/img/settings-auto-switch.png)

| Setting | What it does |
| --- | --- |
| Switch at 5-hour usage | 85, 90, 95 or 98%. Also the most a target account may have used. |
| Switch at 7-day usage | Off, 95, 98 or 100%. Off: only the 5-hour limit counts. |
| Main account | One account you care about most. Leave it empty to always pick the account with most room. |
| Use the main account: First | Stay on the main account. Use the others only while it is full. |
| Return to main (First) | "When needed": go back when the other account fills up. "When main resets": go back as soon as the main account has room again. |
| Use the main account: Last | Save the main account. Use the others first, fall back to the main account only when none has room, and leave it as soon as another account's 5-hour limit resets. |
| Model you use | For example Fable. Accounts that show that model's limit as used up are skipped, and a used-up model limit on the account in use also triggers a switch. |
| Leave an unreadable account | When the usage of the account in use cannot be read for 10 minutes, move to one that can be read. Off: the app waits and tells you once. |

The rule waits 3 minutes after any switch, so fresh usage can arrive before it judges again. Paused
accounts and accounts with an expired login are never chosen.

## Tray, taskbar, bubble and notifications

- **Closing the window**: the app asks whether to go to the tray or to quit. In the tray it keeps
  watching the limits, switching and notifying. Settings > Windows > "When the window is closed"
  makes one of the two the fixed answer.
- **Tray icon**: the fox logo. Hover for all limits of the account in use, right-click for the menu
  (switch, auto-switch, bubble, pin on top, add account, settings, check for updates, quit). The
  icon can show the usage as a coloured number instead (Settings > Windows).
- **Account strip**: stands in for the window while it is away. With this option (Settings >
  Windows, off by default), hiding the window to the tray or minimizing it puts a strip on the
  right-most monitor with the name and plan of the account in use and its limits, in the taskbar's
  own colour. Windows shows tray icons on the main monitor only, so this keeps the numbers in sight
  on the other one. Click the strip to bring the window back (the strip then goes away), drag it
  sideways to move it, right-click for a menu (open, switch to best, refresh, settings, hide).
  - **Top**: in the top right corner of the screen, where the window itself opens. It lies on the
    desktop behind every other window, so it never covers a program.
  - **Taskbar**: on that monitor's taskbar, in front of it, stepping aside while something runs
    full screen. A replacement taskbar that Windows keeps in front of every other program
    (DisplayFusion's, for one) cannot be drawn on: there the strip sits just above the taskbar,
    behind other windows like the one at the top.

  ![Account strip](docs/img/taskbar-strip.png)
- **Taskbar button**: the usage of the account in use as a progress bar.
- **Floating bubble**: a small always-on-top ring. Drag it anywhere, click it to open the window,
  right-click to close it.
- **Notifications**: a limit reaches the alert level (80, 90 or 95%), a limit that was nearly full
  resets, a login expires soon, auto-switch moved or is stuck, an account was switched outside the
  app, an update is out. Usage notifications have "Switch to best" and "Open" buttons. Quiet hours
  hold pop-ups back; what was held back is shown afterwards.

Notification buttons work through `foxusageswap://` links. A link switches the account directly
only when it carries a key that the running app made for its own notifications. Any other link
(from a web page, another program, or a notification from before the app was restarted) only opens
the window and asks first.

Starting the app a second time brings the running copy forward.

## Keys

| Key | Action |
| --- | --- |
| Ctrl+1 … Ctrl+9 | Switch to that account (your own order) |
| Ctrl+B | Switch to the account with most room |
| Ctrl+L | Account in use / all accounts |
| Ctrl+F | Search |
| Ctrl+T | Pin on top |
| F5 | Refresh now |
| Esc | Clear the search, close a dialog |
| Ctrl+Alt+F (anywhere) | Show or hide the window |
| Ctrl+Alt+B (anywhere) | Switch to the account with most room |

The two global keys can be turned off in Settings > Windows.

## Settings

The gear icon, or "Settings…" in the tray menu.

| Tab | Options |
| --- | --- |
| Look | Theme (system, dark, light), size, what the window shows first, compact list |
| Windows | Start with Windows, what closing the window does, global hotkeys, taskbar progress, tray number, account strip, floating bubble |
| Alerts | Usage alerts on or off, alert level, quiet hours |
| Auto-switch | See [Auto-switch](#auto-switch) |
| Accounts | Sign in with the default browser or a pasted code, back up and restore accounts, export the usage history |
| Updates | Version of the app and of cswap, check and update buttons |

## Updates

![Updates settings](docs/img/settings-updates.png)

**The app.** Once a day the installed app asks GitHub for the newest release of this repository.
When there is one it asks "Update now?". If you agree it downloads the new `FoXUsageSwap.exe`,
checks it against the size and SHA-256 checksum GitHub reports (a release without a checksum is
refused, and the download is only followed to GitHub's own servers), replaces itself and restarts.
If the swap fails the old version is put back and started.
Settings and accounts are not touched. Say no and it does not ask again until the app is started
again; the notice with an Update button stays. "Look for app updates" in Settings > Updates turns the daily
check off. A copy run from source cannot replace itself: it opens the release page instead.

The only thing sent is an ordinary request to `api.github.com` for the public release list. No
account names, emails or usage leave your PC.

**cswap.** The app shows a notice when a newer cswap is out. It reads the version from cswap's own
daily update check, so it normally makes no network request; only when that is more than two days
old does it ask PyPI itself, at most once a day. "Update" runs `uv tool upgrade claude-swap` (or
`pipx upgrade claude-swap`) in a console window. While it runs the app pauses its own cswap calls,
because Windows cannot replace cswap.exe while it is in use.

## Signing in, backup and folders

**Signing in.** Re-login and Add account use `cswap login`. A console window opens with a sign-in
link: open it in a private browser window, sign in as the account you want, and paste the code
back. With "Sign in with my default browser" on, the link opens in your browser by itself. The
account Claude Code is using stays signed in, and nothing is switched.

**Backup.** Settings > Accounts > "Back up…" runs `cswap export` and "Restore…" runs `cswap import`.
The backup file holds the logins of every account. Anyone who gets that file can use your Claude
accounts: keep it private and never upload or share it.

**Folders.** "Mapped folders > Add" in a card's details runs `cswap map`, so Claude Code started in
that folder always uses that account. Mapped folders are listed there, each with a Remove button.

**History.** Usage readings of the last 35 days are kept for the graph in a card's details. "Export CSV…" writes them
as `time_utc, account, limit, percent_used`.

## Where data is kept

Everything the app stores is in `%APPDATA%\FoXUsageSwap\`:

| File | Contents |
| --- | --- |
| `settings.json` | Window place, theme, order, notes, alert and auto-switch options |
| `history.jsonl` | Usage readings for the graphs (35 days are kept) |
| `app.log` | Unexpected errors, if any |
| `update\` | A downloaded update, until it is installed |

Account data comes from `cswap list --json`. Role, organization and cswap's per-account settings are
read from cswap's own files in `~\.claude-swap-backup` (only the profile section, never tokens). The
app never reads or stores a login itself.

## Uninstall

Windows Settings > Apps > Installed apps > FoX Usage Swap > Uninstall. This removes the app, its
shortcuts and its registry entries, and keeps your settings and history. To remove those too, run
`"%LOCALAPPDATA%\Programs\FoX Usage Swap\FoXUsageSwap.exe" --uninstall --purge` instead, or delete
`%APPDATA%\FoXUsageSwap` afterwards. cswap and your accounts are not touched either way.

## Development

```
python -m pip install -r requirements-dev.txt
python -m pytest -q tests
python -m pyflakes .
```

Tests run on every push through GitHub Actions (`.github/workflows/tests.yml`, Windows runner). No
test can reach the real cswap: `tests/conftest.py` closes it off, because a real switch would change
the account of whoever runs the tests.

`python tools/demo.py` runs the app with made-up accounts (`--light`, `--all`).
`python tools/make_screenshots.py` retakes the pictures in `docs/img` from that demo data.

### Releasing

```
python release.py 1.2.0
```

This runs the checks, sets the version in `version.py`, commits, tags `v1.2.0` and pushes. The tag
starts `.github/workflows/release.yml`, which builds `FoXUsageSwap.exe` on a Windows runner and
publishes it as a GitHub release. Installed copies find it within a day and offer to update.
`--dry-run` shows what would happen. The repository has to be public for the app to see its releases.

### Layout

| Module | Role |
| --- | --- |
| `FoXUsageSwap.pyw` | Entry point: single instance, install and uninstall switches, notification links |
| `app_window.py` | Main window: header, summary strip, notices, refresh loop |
| `app_list.py` | Account list: toolbar, focus and all-accounts views, layout, keys, drag to reorder |
| `app_actions.py` | User actions: switch, sign-in, notes, folders, backup, cswap settings |
| `app_system.py` | Tray, hotkeys, notifications, auto-switch, settings window, requests from a second copy |
| `app_surfaces.py` | Tray icon, taskbar progress, bubble, account strip |
| `app_updates.py`, `self_update.py`, `app_update.ps1` | Update checks for cswap and the app, download and swap |
| `installer.py`, `build_exe.py`, `release.py`, `version.py` | Install, build and release |
| `auto_rule.py` | The auto-switch rule (no UI, no I/O) |
| `cswap_data.py`, `cswap_profile.py` | Parse `cswap list --json` and cswap's own files into frozen records |
| `cswap_actions.py`, `cswap_tools.py`, `cswap_version.py` | The cswap commands the app runs |
| `alerts.py`, `history.py`, `view.py`, `app_settings.py` | Notification rules, usage history, search and sort, settings |
| `toasts.py`, `tray.py`, `system_integration.py` | Windows notifications, tray icon, autostart, hotkeys, taskbar |
| `ui_*.py` | Theme, shapes, icons, widgets, cards, bubble, account strip (`ui_taskbar.py`), settings |
| `window_manager.py`, `monitors.py` | Window placement on one or two monitors |
| `tools/` | Demo data and the screenshot tool |

Logic modules are free of UI code and covered by unit tests. UI tests build real Tk widgets, because
an error inside a Tk callback is otherwise invisible in an app with no console.

## Troubleshooting

- **"cswap is too old for this app".** Use the Update button on the notice, or run `uv tool upgrade claude-swap`.
- **"Claude refused the usage check" (error 403).** Try Re-login. If it stays, the block is on the
  account's side (for example a managed Team seat).
- **"Usage checks paused".** Claude rate-limited the usage check. The card shows when cswap tries again.
- **No update is found.** The check needs a published release in this repository and a working
  internet connection. "Check for updates" in Settings > Updates asks right away and says what it found.
- **Notifications have no buttons.** Buttons need Windows 10 or 11 notifications to be on for the
  app (Windows Settings > System > Notifications). Without them the tray balloon is used.
- **Nothing happens when you click.** Look in `%APPDATA%\FoXUsageSwap\app.log`.
