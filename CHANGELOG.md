# Changelog

All notable changes to FoX Usage Swap. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[semantic versioning](https://semver.org/).

## [Unreleased]

### Added
- Gemini accounts (the Google accounts Antigravity uses) through Antigravity Manager (`am`):
  5-hour and weekly quota, plan, the models each account can use (and the ones its plan lacks),
  which account the Antigravity App, IDE, plugin or CLI is signed in with, best next, switch
  (`am switch`), add (`am login`) and remove (`am delete`).
- An All / VSCode / Antigravity filter above the search box, and a Gemini row under the summary
  (now, best next, program). The Claude and Gemini accounts in use lead the list.
- Account pictures show the Claude or the Gemini logo; Gemini plans have their own badges.
- With Gemini accounts, the summary is an "In use now" card: the Claude and the Gemini account in
  use side by side, with 5-hour and weekly rings and a Next button for each.
- The account strip shows the Gemini account in use next to the Claude one, each with its logo; at
  the top of the screen it is a slim row per account with bars for the limits. The tray tooltip
  names the Gemini account too.
- + asks whether to add a Claude or a Gemini account.
- Settings: Accounts to list, and which Antigravity program a Gemini switch signs in.

### Changed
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

[Unreleased]: https://github.com/hirannalaka19/Tool-CSSWAP/compare/v1.2.0...HEAD
[1.2.0]: https://github.com/hirannalaka19/Tool-CSSWAP/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/hirannalaka19/Tool-CSSWAP/releases/tag/v1.1.0
[1.0.0]: https://github.com/hirannalaka19/Tool-CSSWAP/commit/33d937f
