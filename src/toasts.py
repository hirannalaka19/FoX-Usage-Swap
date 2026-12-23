"""Windows notifications with buttons.

A notification is shown through Windows' own toast system by a short hidden
PowerShell command. Buttons carry a `foxusageswap://...` link; clicking one makes
Windows start the app with that link, and the running copy receives it through
the single-instance request (see system_integration.SingleInstance).

Needs the app's id and link type to be registered once (installer.register_shell).
When that is missing or the toast cannot be shown, the caller falls back to
the tray balloon.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import subprocess
from dataclasses import dataclass
from xml.sax.saxutils import escape, quoteattr

from cswap_data import CREATE_NO_WINDOW

APP_ID = "FoX.UsageSwap"
PROTOCOL = "foxusageswap"
MAX_BUTTONS = 3
GUARDED = ("switch", "best", "agswitch")   # these change the account in use: only with this run's key
MAX_NUMBER_DIGITS = 4
REFERENCE_RE = re.compile(r"[0-9a-f]{12}")  # stands for a Gemini account in a link (see reference)
TOAST_SCRIPT = (
    "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null;"
    "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null;"
    "$xml = New-Object Windows.Data.Xml.Dom.XmlDocument;"
    "$xml.LoadXml($env:FOX_TOAST_XML);"
    "$toast = New-Object Windows.UI.Notifications.ToastNotification $xml;"
    "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:FOX_TOAST_APP).Show($toast)"
)


@dataclass(frozen=True)
class Button:
    label: str
    link: str          # foxusageswap://...


def new_key() -> str:
    """A secret for this run of the app. Links that change the account must carry it."""
    return secrets.token_urlsafe(16)


def reference(email: str) -> str:
    """What a link carries in place of a Gemini account's email: links pass through Windows, so they
    name no account."""
    return hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()[:12]


def link(command: str, argument: object | None = None, key: str = "") -> str:
    base = f"{PROTOCOL}://{command}" + (f"/{argument}" if argument is not None else "")
    return f"{base}?k={key}" if key else base


def link_key(text: str) -> str:
    """The key a link carries ("" when it has none)."""
    query = text.partition("?")[2].partition("#")[0]
    for pair in query.split("&"):
        name, _, value = pair.partition("=")
        if name == "k":
            return value
    return ""


def trusted(text: str, key: str) -> bool:
    """The link was made by this run of the app (a web page or another program cannot know the key)."""
    return bool(key) and hmac.compare_digest(link_key(text).encode("utf-8"), key.encode("utf-8"))


def _account_number(text: str) -> int | None:
    plain = text.isascii() and text.isdecimal() and len(text) <= MAX_NUMBER_DIGITS
    return int(text) if plain else None


def parse_link(text: str) -> tuple | None:
    """'foxusageswap://switch/6' -> ("switch", 6); 'foxusageswap://best' -> ("best",);
    'foxusageswap://agswitch/<reference>' -> ("agswitch", "<reference>"); else None."""
    prefix = f"{PROTOCOL}://"
    if not text.lower().startswith(prefix):
        return None
    path = text[len(prefix):].partition("?")[0].partition("#")[0]
    parts = [p for p in path.strip("/").split("/") if p]
    if not parts:
        return ("show",)
    command = parts[0].lower()
    if command == "switch" and len(parts) == 2 and _account_number(parts[1]) is not None:
        return ("switch", _account_number(parts[1]))
    if command == "agswitch" and len(parts) == 2 and REFERENCE_RE.fullmatch(parts[1]):
        return ("agswitch", parts[1])
    if command in ("show", "best", "update") and len(parts) == 1:
        return (command,)
    return None


def toast_xml(title: str, message: str, buttons: tuple[Button, ...] = ()) -> str:
    lines = "".join(f"<text>{escape(line)}</text>" for line in [title, *message.splitlines()][:3])
    actions = "".join(
        f"<action content={quoteattr(b.label)} activationType=\"protocol\" arguments={quoteattr(b.link)}/>"
        for b in buttons[:MAX_BUTTONS]
    )
    return (f"<toast activationType=\"protocol\" launch={quoteattr(link('show'))}>"
            f"<visual><binding template=\"ToastGeneric\">{lines}</binding></visual>"
            f"<actions>{actions}</actions></toast>")


def show(title: str, message: str, buttons: tuple[Button, ...] = (), app_id: str = APP_ID) -> bool:
    """Show a notification. Returns False when it could not be started."""
    env = {**os.environ, "FOX_TOAST_XML": toast_xml(title, message, buttons), "FOX_TOAST_APP": app_id}
    try:
        subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", TOAST_SCRIPT],
            env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except OSError:
        return False
    return True
