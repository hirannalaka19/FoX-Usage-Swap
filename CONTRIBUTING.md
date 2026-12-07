# Contributing

Thanks for wanting to help. Bug reports, ideas and pull requests are all welcome.

- **Found a bug or have an idea?** [Open an issue](https://github.com/hirannalaka19/FoX-Usage-Swap/issues/new/choose).
- **Found a security problem?** Please report it privately, see [SECURITY.md](SECURITY.md).
- **Want to change code?** Read on.

## Setting up

You need Windows 10 or 11 and Python 3.13 (the version the tests run on).

```powershell
git clone https://github.com/hirannalaka19/FoX-Usage-Swap.git
cd FoX-Usage-Swap
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Run the app from source with `pythonw src/FoXUsageSwap.pyw`, or with made-up accounts (no cswap
needed, your settings untouched) with `python scripts/demo.py` (`--light`, `--all`).

## The one rule for tests

**No test may run a real `cswap switch`, `login`, `run` or `auto`.** They change the Claude Code
account of whoever runs the tests. `tests/conftest.py` blocks every cswap call for all tests; keep
that guard, and fake `app_actions.switch_account` in any test that triggers a switch. Reading
commands (`cswap list --json`, `cswap status`) are safe to try by hand.

## Project layout

```
src/                  the app
  FoXUsageSwap.pyw      entry point: single instance, install switches, notification links
  app_*.py              the window, split by job (list, actions, tray and system, surfaces, updates)
  ui_*.py               drawing: theme, shapes, icons, widgets, cards, settings, bubble, strip
  cswap_*.py            reading cswap's JSON and files, running cswap commands
  auto_rule.py          the auto-switch rule (no UI, no I/O)
  *.ps1                 helper scripts bundled into the .exe (sign-in, cswap upgrade, self-update)
assets/               logo, icon and the Poppins fonts (OFL)
scripts/              build_exe.py, release.py, demo.py, make_screenshots.py, make_banner.py, make_logo.py
tests/                pytest suite, runs on Windows
docs/                 user guide and the pictures in it
```

| Module | Role |
| --- | --- |
| `app_window.py` | Main window: header, summary strip, notices, refresh loop |
| `app_list.py` | Account list: toolbar, focus and all-accounts views, layout, keys, drag to reorder |
| `app_actions.py` | User actions: switch, sign-in, notes, folders, backup, cswap settings |
| `app_system.py` | Tray, hotkeys, notifications, auto-switch, settings window, closing, requests from a second copy |
| `app_surfaces.py` | Tray icon, taskbar progress, bubble, account strip |
| `app_updates.py`, `self_update.py`, `app_update.ps1` | Update checks for cswap and the app, download and swap |
| `installer.py`, `version.py` | Install, uninstall, version and release location |
| `cswap_data.py`, `cswap_profile.py` | Parse `cswap list --json` and cswap's own files into frozen records |
| `cswap_actions.py`, `cswap_tools.py`, `cswap_version.py` | The cswap commands the app runs |
| `alerts.py`, `history.py`, `view.py`, `app_settings.py` | Notification rules, usage history, search and sort, settings |
| `toasts.py`, `tray.py`, `system_integration.py` | Windows notifications, tray icon, autostart, hotkeys, taskbar |
| `window_manager.py`, `monitors.py` | Window placement on one or two monitors |

Logic modules have no UI code and are covered by unit tests. UI tests build real Tk widgets,
because an error inside a Tk callback is otherwise invisible in an app with no console.

## Making a change

1. Branch from `main`.
2. Write a test that shows the bug or the new behaviour, then make it pass.
3. Run the checks:
   ```powershell
   python -m pytest -q
   python -m pyflakes src scripts tests
   ```
4. Try it in the app (`python scripts/demo.py`).
5. Update the README or [docs/guide.md](docs/guide.md) if users will notice, and add a line under
   "Unreleased" in [CHANGELOG.md](CHANGELOG.md).
6. Open a pull request. GitHub Actions runs the tests on Windows.

Style: small functions, frozen dataclasses for data, type hints on every function, clear names over
comments. Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/)
(`feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `chore:`, `ci:`).

Never put real account names, email addresses or tokens in code, tests or screenshots. The demo
accounts in `scripts/demo.py` exist for that.

## Pictures

```powershell
python scripts/make_screenshots.py   # retakes docs/img/*.png from the demo accounts
python scripts/make_banner.py        # redraws the banner, social preview and showcase from them
```

## Building and releasing

```powershell
python scripts/build_exe.py            # dist\FoXUsageSwap.exe
python scripts/build_exe.py --install  # build and install it for your user
python scripts/release.py 1.3.0        # maintainers: test, bump src/version.py, commit, tag, push
```

Pushing a `v*` tag starts `.github/workflows/release.yml`, which builds the `.exe` on a Windows
runner and publishes it as a GitHub release. Installed copies find it within a day and offer to
update. `--dry-run` shows what `release.py` would do.
