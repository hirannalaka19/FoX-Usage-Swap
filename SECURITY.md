# Security policy

FoX Usage Swap sits next to the logins of your Claude accounts, so security reports are welcome
and taken seriously.

## Supported versions

Only the [latest release](https://github.com/hirannalaka19/FoX-Usage-Swap/releases/latest) gets fixes.
Installed copies offer to update themselves within a day of a new release.

## Reporting a problem

Please **do not open a public issue**. Report it privately through
[GitHub's security advisories](https://github.com/hirannalaka19/FoX-Usage-Swap/security/advisories/new)
("Report a vulnerability" on the Security tab). Include what you found, how to reproduce it and
what an attacker could do with it.

Never include real tokens, backup files or account email addresses in a report.

## What the app does to stay safe

- It never reads or stores a Claude login itself. Those stay with [cswap](https://pypi.org/project/claude-swap/);
  the app only reads the profile part of cswap's files, never tokens.
- Gemini accounts are different: to read their limits and to switch Antigravity, the app keeps each
  account's Google login (OAuth tokens) in `%APPDATA%\FoX Usage Swap\gemini` on your PC. The logins
  in those files are encrypted with Windows' data protection (DPAPI) for your Windows account: a copy
  of the files cannot be opened on another PC or by another Windows account. A program that runs as
  you can still ask Windows to open them, as the app itself does. The tokens are sent only to Google
  and are never logged or shown.
- A Gemini switch rewrites Antigravity's own login in Windows Credential Manager. The login it replaces
  is saved in the same folder first, encrypted the same way, the new one is read back, and the old
  one is put back if the change did not hold.
- The browser sign-in for a Gemini account comes back to a one-time address on your PC
  (`127.0.0.1`), and an answer that does not belong to that sign-in is refused.
- `foxusageswap://` links from notifications switch the account only when they carry a key made by
  the running app for its own notifications. Any other link opens the window and asks first.
- Self-update downloads only from this repository's GitHub releases, over HTTPS, following
  redirects to GitHub's own servers only. A release without a SHA-256 checksum is refused, and the
  new `.exe` is checked against size and checksum before it replaces the old one. If the swap
  fails, the old version is put back.
- The app itself connects only to GitHub (updates) and, when you have Gemini accounts, to Google's
  sign-in and Cloud Code servers. Account names, emails and usage are not sent anywhere else.
