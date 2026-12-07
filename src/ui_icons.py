"""Icon glyphs by meaning, so one idea always gets the same icon.

All of them come from Windows' own icon font (Segoe Fluent Icons on Windows 11,
Segoe MDL2 Assets on Windows 10; both hold these code points), which is what
the rest of the interface is drawn with.
"""

from __future__ import annotations

# people and plans
PERSON = ""
PEOPLE = ""
BOLT = ""
FLAME = ""
BUILDING = ""
MINUS_CIRCLE = ""
CIRCLE = ""

# account states
CHECK = ""
STAR = ""
ARROW_UP = ""
CHIP = ""
PAUSE = ""

# sections and cards
PALETTE = ""
MONITOR = ""
BELL = ""
SWITCH = ""
DOWNLOAD = ""
CHART = ""
GAUGE = ""
PIE = ""
CLOCK = ""
CLOSE = ""

PILL_ICONS = {"ACTIVE": CHECK, "MAIN": STAR, "BEST NEXT": ARROW_UP, "PAUSED": PAUSE}


def pill_icon(text: str) -> str:
    """Icon for a status tag; a tag that is not a state is a model name."""
    return PILL_ICONS.get(text, CHIP)
