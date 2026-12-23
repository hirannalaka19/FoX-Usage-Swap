# Changelog

All notable changes to FoX Usage Swap. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[semantic versioning](https://semver.org/).

## [Unreleased]

## [1.4.0] - 2026-12-24

### Added
- **Switch to this account** now switches the Antigravity app itself, by rewriting Antigravity's
  login in Windows Credential Manager and checking it. Antigravity can stay open (version 2.43 or
  newer): FoX brings its window to the front, and Antigravity takes the new login and reloads the
  window. If FoX does not see that happen, it says what to do. An older Antigravity has to be closed:
  FoX asks you to, waits until it is, and opens it again with the new account. The replaced login is
  kept on your PC so you can switch back, and put back if the change does not hold. Gemini
  auto-switch does the same when Antigravity is closed, and tells you once which account has room
  when it is open.
- Sign in with Google: + > Gemini account opens Google's sign-in page in your browser and adds the
  account with its limits. Antigravity no longer has to be signed in with it first.
- An account Google refuses now says why (verify the account, not eligible, region, suspended), and
  when Google asks for verification the card's menu has **Verify in browser**.
- Gemini cards show both limits of an account, **Gemini Models** and **Claude and GPT models**, each
  with its 5-hour and weekly ring, side by side. **Gemini: limit to watch** (Settings > Auto-switch:
  Either, Gemini, Claude/GPT) chooses the one that auto-switch, Best next, "most room left", the
  "In use now" card, the compact list and the account strip go by.
- A Gemini card whose saved logins lack the permission Antigravity asks for since 2.43 says **Needs a
  new sign-in**, with a **Sign in** button, and the "..." menu has **Sign in again…**. Google's page
  opens with that account offered first. Switching to such an account asks first (Sign in first, or
  Switch anyway), and Best next and auto-switch choose an account that needs no sign-in while one
  has room.
- The notification that the Gemini account in use filled up while Antigravity is open has a **Switch
  now** button.
- Claude auto-switch uses an account's own **Switch away at** level and its **Priority**, both set
  in the card's details. The own level counts for that account instead of the level in Settings, and
  of the accounts with room the one with the highest priority is used first. The details row says
  whose level counts: "(this account)" or "(app setting)".

### Security
- The Gemini logins the app saves, and the copy of the Antigravity login a switch replaces, are now
  encrypted by Windows for your Windows account (DPAPI). Files from earlier versions are encrypted
  the first time the app reads them. A copy of the folder cannot be opened on another PC or by
  another Windows account. If the app's data is brought to another PC, or the Windows password is
  reset, the accounts stay listed and each card says **Sign in again**.
- Leftover account files from another tool in your user folder are no longer read.

### Changed
- The message after a Claude switch says what an open Claude Code chat will do: follow on its next
  message when Claude Code's question about the account is turned off, or ask once which account to
  use. The guide says how to turn that question off.
- Pressing + again while a Google sign-in is still waiting in your browser starts over at once. A
  Google page closed without finishing used to block a new sign-in for up to 5 minutes.
- Cards are shorter: the box with the switch command (Claude cards) or the email (Gemini cards) is
  gone. **Copy switch command** and **Copy email** are in the card's "..." menu.
- Problems reading the Claude accounts are said in plain words, and the Updates tab in Settings
  shows the app only.
- A build from source no longer packs unrelated Python libraries found on the PC, so it is the size
  of the release build (about 21 MB).
- The "Gemini switch signs in" setting (App, IDE, CLI, all) is gone: a switch changes the login
  Antigravity's app and command line share.
- Sign in with Google also asks for the permission Antigravity's own sign-in asks for since 2.43, and
  a switch uses a saved login that has it when there is one. Antigravity can sign an account out once
  to renew a login without it.
- The Gemini account in use is checked every minute, with one request for its limits; every account
  is still checked in full every 5 minutes. A login's access token is used for the hour it lasts
  instead of asking Google for a new one at every check. With Gemini auto-switch on, the app checks
  every minute in the tray too.
- A long message at the bottom of the window wraps onto up to three lines instead of being cut.

### Fixed
- A full uninstall (`--uninstall --purge`) left the saved Gemini accounts and their logins on the PC.
- The "in use" Gemini account was the CLI's, not the Antigravity app's. FoX now reads the account
  the app is signed in with and counts it as the one in use. When Antigravity shares the app's
  sign-in with its command line (its unified session), the old `~/.gemini` login is no longer shown
  as a second "CLI" account, and no switch is offered that would change nothing.
- A removed Gemini account came back within a minute: FoX copied it in again from leftover account
  files or the signed-in login. Removed accounts are now remembered and stay removed until you add
  them again with Sign in with Google.
- The Gemini model list showed "100% left" for every model. Each model now shows what Google reports
  for its own limit, the way Antigravity's own window reads it; a model without a number shows none.
- When Google answered a quota check with an error (too many requests, a server error), the saved
  numbers were replaced by empty ones. They are now kept, and the failure is written to app.log.
- A Google sign-in whose limits could not be read right away was thrown away. The login is now kept
  and its limits come with the next check.
- Gemini quotas are read from the daily server Antigravity uses, with its sandbox as the fallback.
  The production server is no longer asked: it reports different, wrong numbers.

## [1.3.2] - 2026-12-09

### Fixed
- Every Gemini account showed 0% used. FoX asked Google's production Cloud Code host, which reports
  an untouched quota; Antigravity sends its requests to the daily host, where usage is counted.
  FoX now asks the daily host first (production only when daily is busy), and names the account's
  project in the quota and model requests as Antigravity does.
- The "alloc: invalid block" Fatal Error could still appear when quitting. Quitting now saves,
  stops the tray, hotkey and helper windows and ends the process, without tearing Tk down while
  background threads are still running.
- The 5-hour and weekly numbers of the Gemini account Antigravity is signed in with stopped
  updating. FoX replaced that account's working login with the one in `~/.gemini`, which Google
  refused, and kept showing the last numbers without saying why. A stored login is no longer
  replaced: every login known for an account is tried until Google accepts one, that one is kept,
  and a failed refresh is written to app.log (with only a hint of the email).

## [1.3.1] - 2026-12-08

### Fixed
- The "In use now" card could be drawn one size step too small when the window width was a pixel
  short of a step. This also stopped the 1.3.0 build, so 1.3.1 is the first release with the
  changes listed under 1.3.0.

## [1.3.0] - 2026-12-08

### Added
- Gemini accounts (the Google accounts Antigravity uses), with no Antigravity Manager required.
  FoX keeps its own copy of each account, seeded from any the manager left behind and from whichever
  account Antigravity itself is signed in with, and reads 5-hour and weekly quota, plan and the
  models each account can use straight from Google's Cloud Code API (the same endpoints Antigravity
  uses). Best next, switch (by writing Antigravity's own login), add (by signing into Antigravity)
  and remove.
- An All / VSCode / Antigravity filter above the search box. The Claude and Gemini accounts in use
  lead the list.
- Account pictures show the Claude or the Gemini logo; Gemini plans have their own badges.
- The summary becomes an "In use now" card when Gemini accounts are present: VSCode (Claude) and
  Antigravity (Gemini) side by side, each headed by the program's logo and name with the account in
  use below it (by email), 5-hour and weekly rings (plus a violet ring for a model limit such as
  Fable on Ultra) and a Next button with the email of the best
  account next. The program logos are read from the programs installed on the PC, never shipped
  with FoX. The card grows with the window when you make it wider.
- List on click (Settings, Look; on by default): with the "In use now" card shown, the window is a
  desktop gadget, just the card with rounded corners and no title bar (drag to move, right-click for
  a menu). A click opens the full window; clicking another program turns it back into the gadget.
- The account strip shows the Gemini account in use next to the Claude one; at the top of the
  screen it is a slim row per account, headed VSCode or Antigravity with the program's logo and the
  plan, the email below, and bars for the limits. The tray tooltip
  names the Gemini account too.
- Gemini auto-switch (off by default): when the account Antigravity uses reaches the chosen level
  of its 5-hour limit, or its weekly limit is used up, Antigravity moves to the best Gemini account
  with room. Turn it on in Settings (Auto-switch) or from the "In use now" card.
- + asks whether to add a Claude or a Gemini account.
- Settings: Accounts to list, and which Antigravity program a Gemini switch signs in.

### Fixed
- A rare crash ("called Tcl_Close on channel with refCount > 0") while the app was open: Python
  could free Tk fonts and images from a background thread. Cleanup now runs on the window's thread.
- A crash when quitting ("alloc: invalid block"): the app now ends right after saving, without
  tearing Tcl down while background threads are still running.

### Changed
- FoX no longer checks for or installs cswap updates: no PyPI request, no Update buttons, no
  upgrade console. Settings > Updates shows the installed cswap version, and if it is older than
  FoX needs a notice tells you the command to run (`uv tool upgrade claude-swap`).
- Gemini accounts no longer require Antigravity Manager. Accounts you had in the manager are picked
  up automatically; new ones are added by signing into Antigravity. Switching rewrites `~/.gemini`,
  so you may need to reopen Antigravity for it to take effect.
- The repository now has a standard layout: app code in `src/`, logo, icon and fonts in `assets/`,
  build, release and demo tools in `scripts/`, the user guide in `docs/guide.md`.
- MIT license, contributing guide, security policy, code of conduct, issue and pull request templates.

## [1.2.0] - 2026-12-05

### Added
- **Account strip**: while the window is in the tray or minimized, the name, plan and limits of the
  account in use stay in sight on the right-most monitor, in the taskbar's own colour. It sits in
  the top right corner (behind other windows) or on the taskbar. Click it to bring the window back.
- Closing the window asks whether to go to the tray or quit. "When the window is closed" in
  Settings makes either one the fixed answer.

### Changed
- The window opens in the very top right corner of the right-most monitor.
- The tray icon is the plain fox logo; the usage number is now an option.
- Plans are named Free, Pro, Max and Ultra, without usage multipliers. Max 20x shows as Ultra.

### Removed
- The dashboard window, its charts and Ctrl+D.

### Fixed
- App updates are accepted from the same GitHub account after the repository is renamed.

## [1.1.0] - 2026-12-05

### Added
- Focus view: the account in use first, a bar summing up the others, "Show all accounts".
- Dashboard with usage charts, limit rings, room left and next resets (removed again in 1.2.0).
- Auto-switch options: a separate 7-day level, leaving an unreadable account, main account first or
  last, a model limit to watch.
- Folder mapping, account backup and restore, sign-in through the default browser, 35 days of usage
  history with CSV export.
- Taskbar progress, floating usage bubble, Ctrl+1 to Ctrl+9, global Ctrl+Alt+B, Windows
  notifications with buttons, quiet hours.
- Per-user installer with an Installed apps entry and uninstall.
- Self-update from this repository's GitHub releases, with size and SHA-256 checks.

### Changed
- Renamed from "FoX CSwap Usage" to "FoX Usage Swap".
- Near-black dark theme, Poppins fonts, an icon for every plan.

### Security
- Links that switch the account need a key made by the running app; any other link asks first.
- Update downloads must carry a checksum and are only followed to GitHub's servers.

## [1.0.0] - 2026-11-04

### Added
- First version: every account's 5-hour, 7-day and model limits, switching, auto-switch, tray icon,
  re-login and removing accounts.

[Unreleased]: https://github.com/hirannalaka19/FoX-Usage-Swap/compare/v1.4.0...HEAD
[1.4.0]: https://github.com/hirannalaka19/FoX-Usage-Swap/compare/v1.3.2...v1.4.0
[1.3.2]: https://github.com/hirannalaka19/FoX-Usage-Swap/compare/v1.3.1...v1.3.2
[1.3.1]: https://github.com/hirannalaka19/FoX-Usage-Swap/compare/v1.3.0...v1.3.1
[1.3.0]: https://github.com/hirannalaka19/FoX-Usage-Swap/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/hirannalaka19/FoX-Usage-Swap/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/hirannalaka19/FoX-Usage-Swap/releases/tag/v1.1.0
[1.0.0]: https://github.com/hirannalaka19/FoX-Usage-Swap/commit/4338ad8
