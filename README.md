<div align="center">

<img src="docs/img/banner.png" alt="FoX Usage Swap: Claude accounts in VSCode and Gemini accounts in Antigravity, every limit at a glance, switch in one click" width="100%">

<br>

[![Latest release](https://img.shields.io/github/v/release/hirannalaka19/FoX-Usage-Swap?style=flat-square&color=f58a3c&labelColor=1a1d21&label=release)](https://github.com/hirannalaka19/FoX-Usage-Swap/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/hirannalaka19/FoX-Usage-Swap/total?style=flat-square&color=f58a3c&labelColor=1a1d21)](https://github.com/hirannalaka19/FoX-Usage-Swap/releases)
[![Tests](https://img.shields.io/github/actions/workflow/status/hirannalaka19/FoX-Usage-Swap/tests.yml?branch=main&style=flat-square&labelColor=1a1d21&label=tests)](https://github.com/hirannalaka19/FoX-Usage-Swap/actions/workflows/tests.yml)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-2f6feb?style=flat-square&labelColor=1a1d21)](#requirements)
[![Python](https://img.shields.io/badge/python-3.13-3776ab?style=flat-square&labelColor=1a1d21&logo=python&logoColor=white)](CONTRIBUTING.md#setting-up)
[![License: MIT](https://img.shields.io/github/license/hirannalaka19/FoX-Usage-Swap?style=flat-square&color=3fb950&labelColor=1a1d21)](LICENSE)

**A Windows app that shows the usage limits of all your Claude accounts (Claude Code in VSCode) and
Gemini accounts (Antigravity), and switches between them, in one click or automatically when one
fills up.**

[**Download**](https://github.com/hirannalaka19/FoX-Usage-Swap/releases/latest) ·
[Features](#features) ·
[User guide](docs/guide.md) ·
[Changelog](CHANGELOG.md) ·
[Contributing](CONTRIBUTING.md)

</div>

---

If you use Claude Code in VSCode or Gemini in Antigravity with more than one account, you know the
routine: one account hits its 5-hour limit, you check the others one by one, then switch by hand.
FoX Usage Swap puts every account's limits, Claude and Gemini, in one small window, tells you which
one has the most room, and moves VSCode or Antigravity to it for you, automatically if you like.
Claude accounts go through [cswap](https://pypi.org/project/claude-swap/) (claude-swap), the
command-line account switcher for Claude Code; Gemini accounts are read and switched by FoX itself,
no Antigravity Manager needed.

<p align="center">
  <img src="docs/img/showcase.png" alt="The account in use, every account as a compact list, and the auto-switch settings" width="100%">
</p>

<p align="center"><sub>The accounts shown are made up (<code>python scripts/demo.py</code>).</sub></p>

## Features

<table>
  <tr>
    <td width="50%" valign="top">
      <h4>📊 Every limit, one glance</h4>
      5-hour, 7-day and per-model limits for every account, refreshed each minute, with the time
      each one resets and whether you are ahead of pace.
    </td>
    <td width="50%" valign="top">
      <h4>⚡ Switch in one click</h4>
      A button, Ctrl+1 to Ctrl+9, or Ctrl+Alt+B from anywhere in Windows. Open Claude Code chats
      follow on their next message; Antigravity moves to the Gemini account you pick.
    </td>
  </tr>
  <tr>
    <td valign="top">
      <h4>🔁 Auto-switch</h4>
      When the account in use fills up, the app moves to one with room, also from the tray. Keep a
      main account first or save it for last, and watch a model limit such as Fable. Gemini
      accounts in Antigravity can switch automatically too.
    </td>
    <td valign="top">
      <h4>🖥️ Made for two monitors</h4>
      Opens in the top right corner of your right monitor. In the tray, an account strip keeps the
      name, plan and limits in sight on that monitor, where Windows shows no tray icons.
    </td>
  </tr>
  <tr>
    <td valign="top">
      <h4>🔔 Notifications with buttons</h4>
      A limit nearly used up, a limit reset, a login about to expire: Windows notifications with
      "Switch to best" and "Open", and quiet hours.
    </td>
    <td valign="top">
      <h4>🔐 Accounts, safely</h4>
      Sign in to new and expired accounts, back up and restore, map folders to accounts. The app
      never reads or stores a login itself.
    </td>
  </tr>
  <tr>
    <td valign="top">
      <h4>🌗 Looks at home on Windows 11</h4>
      Near-black dark theme or light, four sizes, compact list, taskbar progress and a floating
      usage bubble.
    </td>
    <td valign="top">
      <h4>⬆️ Keeps itself up to date</h4>
      Finds new releases here, asks, checks the download's SHA-256 checksum, and swaps itself in
      place. Your settings stay.
    </td>
  </tr>
  <tr>
    <td colspan="2" valign="top">
      <h4>✦ Gemini accounts too</h4>
      The Gemini accounts you use in <a href="https://antigravity.google">Antigravity</a> appear
      next to the Claude ones: 5-hour and weekly quota (read straight from Google), the models each
      account can use, which one Antigravity is signed in with, the best one to switch to, and
      switch, add and remove. No Antigravity Manager needed. Filter the list to VSCode
      (Claude), Antigravity (Gemini) or both.
    </td>
  </tr>
  <tr>
    <td colspan="2" valign="top">
      <h4>🪟 A desktop gadget</h4>
      An "In use now" card shows the account in use in VSCode and in Antigravity side by side, by
      email, with rings for the 5-hour, weekly and Fable limits, the auto-switch state and a Next
      button with the best account to move to. Folded, the window is just that card, with rounded
      corners and no title bar; click it for the full window with every account.
    </td>
  </tr>
</table>

<p align="center">
  <img src="docs/img/taskbar-strip.png" alt="The account strip: the Claude and Gemini accounts in use, with their plans and limits" height="44">
  <br>
  <sub>The account strip, shown while the window is in the tray</sub>
</p>

<p align="center">
  <img src="docs/img/in-use.png" alt="The In use now gadget: the VSCode and Antigravity accounts in use, with their limits" width="520">
  <br>
  <sub>The gadget: the accounts in use in VSCode and Antigravity</sub>
</p>

## Requirements

- Windows 10 or 11
- [cswap](https://pypi.org/project/claude-swap/) 1.4.0 or newer with at least one account added:
  `uv tool install claude-swap`, then `cswap add`
- Claude Code, for signing in to accounts (on PATH or inside the VS Code extension)
- Optional: [Antigravity](https://antigravity.google), signed in to at least one Google account,
  to see, switch, add and remove your Gemini accounts (no Antigravity Manager needed)

## Installation

1. Download **`FoXUsageSwap.exe`** from the [latest release](https://github.com/hirannalaka19/FoX-Usage-Swap/releases/latest).
2. Run it and choose **Yes** to install. It goes to `%LOCALAPPDATA%\Programs\FoX Usage Swap` with
   Desktop and Start Menu shortcuts and an entry in Installed apps. No admin rights needed.

> [!NOTE]
> The `.exe` is not code-signed, so Windows SmartScreen may say "Windows protected your PC" the
> first time. Choose **More info**, then **Run anyway**, or build it yourself.

<details>
<summary><b>Build from source</b></summary>

```powershell
git clone https://github.com/hirannalaka19/FoX-Usage-Swap.git
cd FoX-Usage-Swap
python -m pip install -r requirements-dev.txt
python scripts/build_exe.py --install
```

Or run it without building: `python -m pip install -r requirements.txt`, then
`pythonw src/FoXUsageSwap.pyw`.

</details>

## Quick start

1. Open **FoX Usage Swap**. The account Claude Code is using is at the top; **Show all accounts**
   (Ctrl+L) lists the rest.
2. Click **Switch** on another account, or press **Ctrl+B** for the one with the most room.
3. Turn on **Auto-switch** in Settings and the app does it for you when an account fills up.
4. Close the window and choose **Go to the tray**: the app keeps watching. Turn on the
   **Account strip** in Settings > Windows to keep the numbers on screen.

The [user guide](docs/guide.md) covers every screen, setting and key.

## Privacy

Your logins stay with cswap; the app only reads the profile part of its files, never tokens. The
only request the app sends is to `api.github.com` for the public release list. It never checks for
or installs cswap updates. No account names, emails or usage leave your PC.
Gemini logins stay on your PC: the app keeps each Gemini account's login token in its own data
folder only so it can refresh quota and switch, reads fresh quota straight from Google's Cloud
Code API (the same endpoints Antigravity uses) at most every 5 minutes, and never sends tokens
or emails anywhere else. See
[SECURITY.md](SECURITY.md) for how update downloads and notification links are checked.

## Contributing

Bug reports, ideas and pull requests are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) explains the
layout, how to run the tests and the demo, and the one rule for tests: never touch the real cswap.

## License

[MIT](LICENSE). The bundled Poppins fonts are under the [SIL Open Font License](assets/fonts/OFL.txt).

<sub>FoX Usage Swap is an independent project. It is not made, endorsed or supported by Anthropic,
Google or Microsoft. Claude and Claude Code are trademarks of Anthropic; Gemini and Antigravity are
trademarks of Google; Visual Studio Code is a trademark of Microsoft.</sub>
