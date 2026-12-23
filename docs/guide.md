# User guide

Everything FoX Usage Swap does, screen by screen, for Claude accounts (Claude Code in VSCode) and
Gemini accounts (Antigravity). New here? Start with the
[README](../README.md) for what it is and how to install it.

- [The main window](#the-main-window)
- [Switching accounts](#switching-accounts)
- [Auto-switch](#auto-switch)
- [Gemini accounts](#gemini-accounts)
- [Tray, taskbar, bubble and notifications](#tray-taskbar-bubble-and-notifications)
- [Keys](#keys)
- [Settings](#settings)
- [Updates](#updates)
- [Signing in, backup and folders](#signing-in-backup-and-folders)
- [Where data is kept](#where-data-is-kept)
- [Uninstall](#uninstall)
- [Troubleshooting](#troubleshooting)

## The main window

The window opens in the top right corner of the right-most monitor and remembers where you put it. It starts by showing only
the account Claude Code is using; the bar below it sums up the others. Click "Show all accounts"
(or press Ctrl+L) to see every account.

| Details opened | Light theme |
| --- | --- |
| ![Details](img/details.png) | ![Light theme](img/main-light.png) |

Each account card shows:

- A ring per limit: 5-hour, 7-day and any model limit the account reports (for example Fable), with
  the time until it resets and whether you are ahead of pace.
- The plan, with its own icon: Free, Pro, Max, Ultra, Team or Enterprise.
- Tags: ACTIVE (in use), MAIN (your main account), BEST NEXT (most room), PAUSED (left out of
  auto-switch), and the model you chose to watch.
- When the login expires, and a Re-login button when it has.
- Details: organization, role, a usage graph, notes, the folders mapped to the account and its
  per-account settings.

The strip at the top shows the account in use, the best one to switch to next and the auto-switch
state. With Gemini accounts too, it is an "In use now" card instead: VSCode (the Claude account in
use) on the left and Antigravity (the Gemini one) on the right, each headed by the program's logo
and name with the email of the account in use small below it, then its plan, a ring for the 5-hour
and the weekly limit (with the time to reset), a violet third ring for a model limit the account
reports (for example Fable on an Ultra plan) and a Next button, with the email of the best account
next, that switches to it. A long email is set smaller, and only if it still does not fit is the
middle of the name left out (the domain always shows). Click
"auto at …" or "auto off" next to a plan to turn that side's auto-switch on or off. The VSCode and Antigravity logos
are read from the programs installed on your PC; a plain stand-in is drawn when one is missing.

While the "In use now" card is shown, the window opens as a desktop gadget: just the card, with
rounded corners and no title bar. Drag it to move it; right-click it to open the full window, hide
it to the tray or quit. Click it and the full window opens: the title bar, the FoX Usage Swap
header, the filter, the search box and the account list. Click outside FoX (in another program)
and it turns back into the gadget. The card's own buttons (Next, auto-switch) work in the gadget
without opening it. Ctrl+F opens the full window too. Make the full window wider and the card
grows with it (up to two and a half times, as far as the screen height allows); the list then
stays in one column. Turn "List on click" off in Settings (Look) to keep the full window all the
time.

![The gadget](img/in-use.png)

Search, sort (your own order by dragging, most room left, or name) and the compact list are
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

An account whose saved login has expired is not switched to; the app offers to sign in again
instead.

A Claude Code chat that is already open moves with the switch. By default Claude Code stops such a
chat once and asks which account to use before it goes on. Claude Code can be told to carry on
without that question: set `CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG` to `"1"` under `env` in its
`settings.json` (in `.claude` in your user folder). Chats started after that follow on their next
message, and the conversation so far is then sent with the account you switched to. The app's
message after a switch says which of the two an open chat will do.

## Auto-switch

When it is on, the app checks the account Claude Code is using every minute, also while it sits in
the tray. When that account reaches the chosen level, the app switches to another account that is
below that level and has no limit used up, and tells you.

![Auto-switch settings](img/settings-auto-switch.png)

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

Two things can be set for one account, in its card's details:

- **Switch away at**: that account's own 5-hour level. It counts for that account instead of the
  level in Settings, both for leaving it and for choosing it. The row says whose level counts:
  "(this account)" or "(app setting)". Edit it and leave the box empty to go back to the app's.
- **Priority**: when auto-switch picks the next account, the one with the highest priority that has
  room is used first. Accounts with the same priority go by the most room left. The main account
  rules above still come first.

Gemini accounts have their own auto-switch, off until you turn it on ("Switch Gemini accounts
automatically" in the same tab, or click "auto off" under the Antigravity account on the "In use
now" card). When the account Antigravity uses reaches the chosen level of its 5-hour limit (85, 90,
95 or 98%), or its weekly limit is used up, the app switches Antigravity to the best Gemini account
that is below that level and has weekly room, and tells you. It waits 10 minutes after a switch
before switching again. If no Gemini account has room, it tells you once. While Antigravity is open a
switch reloads its window, so FoX does not do that by itself: it tells you once which account has
room, and the notification has a **Switch now** button (or press Switch on that account).

A Gemini account has two limits: one for the Gemini models and one for the Claude and GPT models.
**Gemini: limit to watch** chooses which one counts: Either (whichever is fuller), Gemini or
Claude/GPT. Best next, "most room left", the rings on the "In use now" card, the compact list and
the account strip go by the same choice. An account that needs a new sign-in (see below) is chosen
only when no other account has room.

## Gemini accounts

Gemini accounts are the Google accounts you use for Gemini in [Antigravity](https://antigravity.google)
(the app or the CLI). With Antigravity installed and signed in, the app lists your Gemini accounts next
to the Claude ones. It reads their quota straight from Google, the same way Antigravity does.
Without Antigravity nothing changes.

![Gemini accounts](img/antigravity.png)

- Every card's picture says what it is: the orange Claude spark or the Gemini sparkle. Gemini plans
  have their own badge: Free, Pro (Gemini blue) and Ultra (Gemini violet).
- **Gemini now**, under the Claude summary, has the Gemini account in use, the **best next** one
  (not in use, most room left; click it to switch to it) and the Antigravity program it is
  signed in to. When the Antigravity app is signed in, its account is the one in use. Current
  Antigravity shares the app's sign-in with its command line, so FoX shows one account in use; only
  a standalone Antigravity CLI with its own login (in `~/.gemini`) is listed separately as CLI.
- **All / VSCode / Antigravity** above the search box filters the list: VSCode for Claude accounts,
  Antigravity for Gemini accounts. The same choice is in Settings > Look > Accounts to list. In
  All, the Claude account in use and the Gemini account in use are the first two cards.
- Each Gemini card shows the account's limits, IN USE when an Antigravity program is signed in with
  it, and BEST NEXT. An account has two limits, each with a 5-hour and a weekly ring: **Gemini
  Models**, and **Claude and GPT models** (the other models Antigravity offers). Both are on the
  card, side by side. Hover a limit's name to see whether auto-switch goes by it.
- **Models** lists the models the account can use, each with what is left of its own limit and when
  that resets, the way Antigravity's own window shows it, and the models that are not part of its
  plan. A model Google reports no number for has none here either.
- **Switch to this account** signs Antigravity in with that account by rewriting Antigravity's own
  login (kept in Windows Credential Manager). FoX keeps a copy of the login it replaced on your PC
  (encrypted, like every login it saves), so it can switch back, and puts the old login back if the
  change does not hold.
  - **Antigravity is open** (version 2.43 or newer): it stays open. FoX changes the login and brings
    Antigravity's window to the front; Antigravity sees the new login and reloads its window with that
    account. If FoX does not see that happen, it says so and tells you what to do.
  - **An older Antigravity is open**: it has to be closed for the switch. FoX asks you to close it
    (your chats are kept) and press **Switch now**, asks again until it is closed, then changes the
    login and opens Antigravity again.
  - **Antigravity is closed**: the switch happens at once.
  - FoX also notes the account in Antigravity's settings file as the one that signed in last, so
    Antigravity does not show its terms screen again after a switch.
  - With only a standalone Antigravity CLI signed in, the switch writes its login in `~/.gemini`
    instead.
- **Needs a new sign-in**: since version 2.43 Antigravity's sign-in asks Google for one more
  permission, and Antigravity can sign an account out once to get it. FoX's Sign in with Google asks
  for it too, and a switch uses a login that has it when FoX knows one. FoX checks what each saved
  login may do. A card whose saved logins all lack the permission says **Needs a new sign-in**, with
  a **Sign in** button (**Sign in again…** in the "..." menu does the same for any account): your
  browser opens Google's page with that account offered first, and the new login replaces the old
  one. Nothing is switched. Switching to such an account asks first: **Sign in first**, or **Switch
  anyway** and sign in inside Antigravity if it asks.
- **Sign in again**: a card says this when the app cannot open the account's saved login. That
  happens when the app's data was brought over from another PC or Windows account, or the Windows
  password was reset (see [Where data is kept](#where-data-is-kept)). Press **Sign in** to save a
  new login. Until then the account is not switched to, and its limits are not refreshed.
- Hover a card's name for the account's email; **Copy email** is in the "..." menu.
- **Add**: press + and choose **Gemini account** (or + straight away when the filter is on
  Antigravity), then **Sign in with Google**. Your browser opens Google's sign-in page; choose the
  account and allow access. Google sends the browser back to a one-time address on your PC that only
  the app listens on, and the account appears here with its limits. Nothing is switched. Signing in
  again to an account you already have refreshes its login. If you closed Google's page without
  finishing, press + again: the sign-in that was still waiting is dropped and a new one starts.
- **Remove**: the "..." menu on a Gemini card has **Remove account…**, which drops the app's copy
  of the account after you confirm. Antigravity itself is not signed out.
- If Antigravity is signed in with an account the app has not seen yet, a note says so; add it
  with **Sign in with Google**.
- **An account Google refuses** shows the reason instead of its limits: Google wants the account
  verified, the account is not eligible, Gemini is not available in your region, or the account is
  suspended. When Google asks for verification, the card's "..." menu has **Verify in browser**,
  which opens Google's own verification page (the app opens only google.com pages).

The account strip shows the Gemini account in use next to the Claude one. At the top of the screen
each row is headed like the card: VSCode or Antigravity with its logo and the plan (Pro, Max,
Ultra, ...), the email of the account in use below. The tray icon's tooltip names it too. Alerts,
the tray menu, the taskbar button and the bubble stay with your Claude accounts.
The app reads the numbers straight from Google (the same endpoints Antigravity uses): the limits of
the Gemini account in use every minute, with one small request, and every account in full (plan,
limits and models) every 5 minutes. In between it shows the last numbers it saved. In the tray,
with no auto-switch on and no strip or bubble showing, it checks every 5 minutes.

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
  own colour. With Gemini accounts, the Gemini account in use follows the Claude one, each led by
  its program's logo (VSCode or Antigravity). Windows shows tray icons on the main monitor only, so this keeps the numbers in sight
  on the other one. Click the strip to bring the window back (the strip then goes away), drag it
  sideways to move it, right-click for a menu (open, switch to best, refresh, settings, hide).
  - **Top**: in the top right corner of the screen, where the window itself opens. There it is a
    slim row per account in use (Claude, then Gemini): logo, name, plan, where it is used and a
    bar for the 5-hour and the weekly limit. It lies on the desktop behind every other window, so
    it never covers a program.
  - **Taskbar**: on that monitor's taskbar, in front of it, stepping aside while something runs
    full screen. A replacement taskbar that Windows keeps in front of every other program
    (DisplayFusion's, for one) cannot be drawn on: there the strip sits just above the taskbar,
    behind other windows like the one at the top.

  ![Account strip](img/taskbar-strip.png)
- **Taskbar button**: the usage of the account in use as a progress bar.
- **Floating bubble**: a small always-on-top ring. Drag it anywhere, click it to open the window,
  right-click to close it.
- **Notifications**: a limit reaches the alert level (80, 90 or 95%), a limit that was nearly full
  resets, a login expires soon, auto-switch moved or is stuck, an account was switched outside the
  app, an update is out. Usage notifications have "Switch to best" and "Open" buttons. When the
  Gemini account Antigravity uses fills up while Antigravity is open, the notification has **Switch
  now**, which switches Antigravity to the account it names. Quiet hours hold pop-ups back; what was
  held back is shown afterwards.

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
| Look | Theme (system, dark, light), size, what the window shows first, compact list, list on click |
| Windows | Start with Windows, what closing the window does, global hotkeys, taskbar progress, tray number, account strip, floating bubble |
| Alerts | Usage alerts on or off, alert level, quiet hours |
| Auto-switch | See [Auto-switch](#auto-switch) |
| Accounts | Sign in with the default browser or a pasted code, back up and restore accounts, export the usage history |
| Updates | Version of the app, with check and update buttons |

## Updates

![Updates settings](img/settings-updates.png)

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

## Signing in, backup and folders

**Signing in.** Re-login and Add account open a console window with a sign-in
link: open it in a private browser window, sign in as the account you want, and paste the code
back. With "Sign in with my default browser" on, the link opens in your browser by itself. The
account Claude Code is using stays signed in, and nothing is switched.

**Backup.** Settings > Accounts > "Back up…" saves your Claude accounts to a file and "Restore…"
brings them back. The backup file holds the logins of every account. Anyone who gets that file can use your Claude
accounts: keep it private and never upload or share it.

**Folders.** "Mapped folders > Add" in a card's details maps a folder to the account, so Claude Code
started in that folder always uses that account. Mapped folders are listed there, each with a Remove button.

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

Gemini accounts are in `%APPDATA%\FoX Usage Swap\gemini\`: each account's email, last limits and Google
login, and a copy of the Antigravity login the last switch replaced. The logins are encrypted by
Windows for your Windows account, so a copy of that folder cannot be opened on another PC or by
another Windows account; the emails and limits stay readable. A program that runs as you can still
ask Windows to open the logins, as the app does. Bring the folder to another PC, or reset your
Windows password, and the accounts are still listed but each card says **Sign in again**.

Role, organization and per-account settings are read from the profile section of each account's
saved data, never its tokens. The app never reads or stores a Claude login itself.

## Uninstall

Windows Settings > Apps > Installed apps > FoX Usage Swap > Uninstall. This removes the app, its
shortcuts and its registry entries, and keeps your settings, history and saved Gemini accounts. To
remove those too, run
`"%LOCALAPPDATA%\Programs\FoX Usage Swap\FoXUsageSwap.exe" --uninstall --purge` instead, or delete
`%APPDATA%\FoXUsageSwap` and `%APPDATA%\FoX Usage Swap` afterwards. Claude Code and Antigravity stay
signed in either way.

## Troubleshooting

- **"Claude refused the usage check" (error 403).** Try Re-login. If it stays, the block is on the
  account's side (for example a managed Team seat).
- **"Usage checks paused".** Claude rate-limited the usage check. The card shows when the next check runs.
- **No update is found.** The check needs a published release in this repository and a working
  internet connection. "Check for updates" in Settings > Updates asks right away and says what it found.
- **Notifications have no buttons.** Buttons need Windows 10 or 11 notifications to be on for the
  app (Windows Settings > System > Notifications). Without them the tray balloon is used.
- **Nothing happens when you click.** Look in `%APPDATA%\FoXUsageSwap\app.log`.
