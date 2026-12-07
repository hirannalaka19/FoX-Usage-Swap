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

- It never reads or stores a login itself. Logins stay with [cswap](https://pypi.org/project/claude-swap/);
  the app only reads the profile part of cswap's files, never tokens.
- Gemini accounts are read with Antigravity Manager's `am list --json`, whose answer includes
  each account's OAuth tokens. The app keeps only the email, name, plan, quota and model list; the
  tokens are dropped as soon as the answer is read and are never stored, logged or shown, and error
  messages about `am` never include its output.
- `foxusageswap://` links from notifications switch the account only when they carry a key made by
  the running app for its own notifications. Any other link opens the window and asks first.
- Self-update downloads only from this repository's GitHub releases, over HTTPS, following
  redirects to GitHub's own servers only. A release without a SHA-256 checksum is refused, and the
  new `.exe` is checked against size and checksum before it replaces the old one. If the swap
  fails, the old version is put back.
- The only network request the app makes itself is to `api.github.com` (and, at most once a day, to
  PyPI for the cswap version). No account names, emails or usage leave your PC.
