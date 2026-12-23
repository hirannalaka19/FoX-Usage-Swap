"""Run FoX Usage Swap with made-up accounts, without touching cswap or your settings.

    python scripts/demo.py               dark theme
    python scripts/demo.py --light       light theme
    python scripts/demo.py --all         start with every account shown

Handy for trying the interface and for taking screenshots: no real account,
email address or login is read or shown. Switching, sign-in and the other
cswap actions are not wired up here and will report an error from cswap.
"""

from __future__ import annotations

import json
import math
import sys
import tempfile
import tkinter as tk
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import ui_theme as t  # noqa: E402
from app_window import FoxUsageSwapApp, Services  # noqa: E402
from antigravity_data import AgState, Host, parse_accounts, with_hosts  # noqa: E402
from cswap_data import CswapSettings, Profile, Snapshot, parse_snapshot  # noqa: E402

HISTORY_DAYS = 30
SAMPLE_EVERY_MIN = 30

# name, plan label, active, 5h %, 7d %, model %, login expires in (days), organization
ACCOUNTS = (
    ("studio", "Max", True, 61.0, 44.0, 38.0, 26.0, "Example Studio"),
    ("personal", "Pro", False, 12.0, 23.0, None, 19.0, ""),
    ("work", "Ultra", False, 88.0, 71.0, 52.0, 11.0, "Example Works"),
    ("team", "Max", False, 97.0, 60.0, None, 23.0, "Example Team"),
    ("client", "Free", False, 5.0, 9.0, None, 2.0, ""),
)


def _iso(now: datetime, delta: timedelta) -> str:
    return (now + delta).isoformat()


def _row(now: datetime, number: int, spec: tuple) -> dict:
    name, plan, active, five, seven, model, expiry, organization = spec
    usage = {
        "fiveHour": {"pct": five, "resetsAt": _iso(now, timedelta(hours=1 + number * 0.6)), "expectedPct": 50.0,
                     "aheadOfPace": five > 50, "willLastToReset": five < 90},
        "sevenDay": {"pct": seven, "resetsAt": _iso(now, timedelta(days=1 + number)), "expectedPct": 45.0,
                     "aheadOfPace": seven > 45, "willLastToReset": seven < 90},
    }
    if model is not None:
        usage["scoped"] = [{"name": "Fable", "pct": model, "resetsAt": _iso(now, timedelta(days=1 + number))}]
    return {
        "number": number, "email": f"{name}@example.com", "alias": name, "active": active, "usageStatus": "ok",
        "organizationName": organization, "usage": usage, "usageFetchedAt": _iso(now, timedelta(seconds=-20)),
        "loginExpiresAt": _iso(now, timedelta(days=expiry)), "plan": {"label": plan},
    }


def demo_snapshot(now: datetime | None = None) -> Snapshot:
    now = now or datetime.now(timezone.utc)
    rows = [_row(now, number, spec) for number, spec in enumerate(ACCOUNTS, start=1)]
    snap = parse_snapshot(json.dumps({"schemaVersion": 1, "accounts": rows}), now)
    accounts = []
    for acct in snap.accounts:
        profile = Profile(role="admin" if acct.organization else None, organization=acct.organization or None,
                          subscribed_since=now - timedelta(days=90 + 30 * acct.number), extra_usage_enabled=acct.active)
        folders = ("C:\\Projects\\website",) if acct.alias == "work" else ()
        settings = CswapSettings(priority=2 if acct.active else 0, threshold=90.0, disabled=acct.alias == "team",
                                 folders=folders)
        accounts.append(replace(acct, profile=profile, settings=settings))
    return replace(snap, accounts=tuple(accounts))


def _wave(minutes_ago: float, period_h: float, peak: float, phase: float) -> float:
    """A limit that fills up and resets every `period_h` hours."""
    position = ((-minutes_ago / 60.0 + phase) % period_h) / period_h
    return round(max(0.0, peak * position * (0.75 + 0.25 * math.sin(minutes_ago / 500.0 + phase))), 1)


def write_demo_history(path: Path, now: datetime | None = None) -> None:
    """Thirty days of believable readings, so the charts have something to show."""
    now = now or datetime.now(timezone.utc)
    lines = []
    for index, spec in enumerate(ACCOUNTS):
        name, _plan, _active, five, seven, model, _expiry, _org = spec
        for step in range(HISTORY_DAYS * 24 * 60 // SAMPLE_EVERY_MIN, 0, -1):
            ago = step * SAMPLE_EVERY_MIN
            values = {"5h": _wave(ago, 5, max(five, 55), index), "7d": _wave(ago, 168, max(seven, 50), index * 20)}
            if model is not None:
                values["Fable"] = _wave(ago, 168, max(model, 40), index * 35 + 60)
            stamp = int((now - timedelta(minutes=ago)).timestamp())
            lines.append(json.dumps({"t": stamp, "e": f"{name}@example.com", "w": values}, separators=(",", ":")))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# Antigravity: name, tier, % used of each limit (5-hour, weekly), hosts signed in with it
AG_ACCOUNTS = (
    ("design", "PRO", {"gemini": (34.0, 18.0), "3p": (12.0, 41.0)}, ("app", "cli")),
    ("research", "ULTRA", {"gemini": (72.0, 55.0), "3p": (46.0, 23.0)}, ()),
    ("sandbox", "FREE", {"gemini": (8.0, 4.0), "3p": (3.0, 9.0)}, ()),
)
AG_LIMITS = (("gemini", "Gemini Models"), ("3p", "Claude and GPT models"))
AG_MODELS = (
    ("gemini-4-hydrogen-high", "Gemini 4 Hydrogen (High)"), ("gemini-4-hydrogen-medium", "Gemini 4 Hydrogen (Medium)"),
    ("gemini-4-hydrogen-low", "Gemini 4 Hydrogen (Low)"), ("gemini-3-flash", "Gemini 3 Flash"),
    ("gemini-3.1-flash-image", "Gemini 3.1 Flash Image"), ("gemini-3.5-flash-lite", "Gemini 3.5 Flash Lite"),
    ("claude-opus-5-5-disabled", "Claude Opus 5.5"), ("claude-sonnet-5-5-disabled", "Claude Sonnet 5.5"),
    ("gemini-4-neon-disabled", "Gemini 4 Neon"), ("tab_flash_lite_preview", None),
)
AG_HOSTS = (("app", "Antigravity App (Classic)"), ("ide", "Antigravity IDE"), ("plugin", "Antigravity Plugin (ACP)"),
            ("cli", "Antigravity CLI (agy)"))


def demo_antigravity() -> AgState:
    """Made-up Antigravity accounts, read through the same parser as the real ones."""
    now = datetime.now(timezone.utc)
    rows = []
    for i, (name, tier, used, _hosts) in enumerate(AG_ACCOUNTS):
        five_reset = (now + timedelta(hours=1, minutes=40 + 25 * i)).isoformat()
        week_reset = (now + timedelta(days=3 + i, hours=5)).isoformat()
        five = used["gemini"][0]
        models = [{"name": n, "display_name": d, "percentage": round(100 - five * (0.6 + 0.1 * k)),
                   "reset_time": "" if n.endswith("-disabled") else five_reset} for k, (n, d) in enumerate(AG_MODELS)]
        groups = [{"display_name": shown, "buckets": [
            {"bucket_id": f"{ident}-5h", "window": "5h", "remaining_fraction": 1 - used[ident][0] / 100,
             "reset_time": five_reset},
            {"bucket_id": f"{ident}-weekly", "window": "weekly", "remaining_fraction": 1 - used[ident][1] / 100,
             "reset_time": week_reset},
        ]} for ident, shown in AG_LIMITS]
        rows.append({
            "id": f"demo-{i}", "email": f"{name}@example.com", "name": name.title(), "disabled": False,
            "token": {"access_token": "never-read", "refresh_token": "never-read"},
            "quota": {"subscription_tier": tier, "is_forbidden": False, "last_updated": int(now.timestamp()) - 120,
                      "models": models, "quota_groups": groups},
        })
    signed_in = {target: f"{name}@example.com" for name, *_rest, hosts in AG_ACCOUNTS for target in hosts}
    hosts = tuple(Host(target, label, signed_in.get(target), running=target == "app", ready=target in ("app", "cli"))
                  for target, label in AG_HOSTS)
    return AgState(with_hosts(parse_accounts(json.dumps(rows)), hosts), hosts, now)


def demo_services(folder: Path, theme: str = "dark", view: str = "focus", **overrides: object) -> Services:
    """Services that read the demo accounts and keep settings and history inside `folder`."""
    settings = {"theme": theme, "view": view, "main_email": "studio@example.com", "auto_switch": True,
                "expanded": [], "notes": [["work@example.com", "Renews on the 14th"]], **overrides}
    (folder / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    write_demo_history(folder / "history.jsonl")
    return Services(load=demo_snapshot, settings_path=folder / "settings.json",
                    history_path=folder / "history.jsonl", tray=False, system_features=False,
                    versions=lambda: "1.4.0", load_antigravity=demo_antigravity)


def main(argv: list[str]) -> None:
    t.enable_dpi_awareness()
    root = tk.Tk()
    root.withdraw()
    with tempfile.TemporaryDirectory(prefix="fox-demo-") as folder:
        services = demo_services(Path(folder), theme="light" if "--light" in argv else "dark",
                                 view="all" if "--all" in argv else "focus")
        root.app = FoxUsageSwapApp(root, services)
        root.update_idletasks()
        t.style_titlebar(root)
        root.deiconify()
        root.mainloop()


if __name__ == "__main__":
    main(sys.argv[1:])
