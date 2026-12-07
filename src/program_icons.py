"""Program icons for the "In use now" card: VS Code (Claude) and Antigravity (Gemini).

The icons are not shipped with FoX: each is read from the program's own .exe on
this PC, once per run. When a program is not installed (or its icon cannot be
read), a plain drawn stand-in is used instead: a rounded square in the
program's colour with its first letter.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

PROGRAM_NAMES = {"vscode": "VSCode", "antigravity": "Antigravity"}
PROGRAM_OF = {"claude": "vscode", "gemini": "antigravity"}      # where each kind of account is used
STAND_IN_COLORS = {"vscode": "#0078d4", "antigravity": "#3c4043"}
ICON_PX = 256                       # size asked of the .exe; scaled down afterwards
STAND_IN_RADIUS = 0.22              # of the size


def program_exes(kind: str, env: dict[str, str] | None = None) -> tuple[Path, ...]:
    """Where the program's .exe can be, most likely first."""
    env = os.environ if env is None else env
    local = Path(env.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Programs"
    program_files = Path(env.get("PROGRAMFILES") or "C:/Program Files")
    if kind == "vscode":
        return (local / "Microsoft VS Code" / "Code.exe", program_files / "Microsoft VS Code" / "Code.exe")
    if kind == "antigravity":
        return (local / "antigravity" / "Antigravity.exe", program_files / "Antigravity" / "Antigravity.exe")
    return ()


class _IconInfo(ctypes.Structure):
    _fields_ = [("fIcon", wt.BOOL), ("xHotspot", wt.DWORD), ("yHotspot", wt.DWORD),
                ("hbmMask", wt.HBITMAP), ("hbmColor", wt.HBITMAP)]


class _BitmapInfoHeader(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD)]


@lru_cache(maxsize=1)
def _win32():
    """Own handles to user32 and gdi32, so the argument types set here never touch ctypes.windll's."""
    user32, gdi32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
    user32.PrivateExtractIconsW.argtypes = [wt.LPCWSTR, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                            ctypes.POINTER(wt.HICON), ctypes.POINTER(wt.UINT), wt.UINT, wt.UINT]
    user32.PrivateExtractIconsW.restype = wt.UINT
    user32.GetIconInfo.argtypes = [wt.HICON, ctypes.POINTER(_IconInfo)]
    user32.DestroyIcon.argtypes = [wt.HICON]
    user32.GetDC.restype = wt.HDC
    user32.GetDC.argtypes = [wt.HWND]
    user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
    gdi32.GetDIBits.argtypes = [wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p,
                                ctypes.POINTER(_BitmapInfoHeader), wt.UINT]
    gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
    return user32, gdi32


def _bitmap_pixels(user32, gdi32, bitmap: wt.HBITMAP, size: int) -> Image.Image | None:
    header = _BitmapInfoHeader(ctypes.sizeof(_BitmapInfoHeader), size, -size, 1, 32, 0, 0, 0, 0, 0, 0)
    buffer = ctypes.create_string_buffer(size * size * 4)
    hdc = user32.GetDC(None)
    try:
        lines = gdi32.GetDIBits(hdc, bitmap, 0, size, buffer, ctypes.byref(header), 0)
    finally:
        user32.ReleaseDC(None, hdc)
    if lines != size:
        return None
    img = Image.frombuffer("RGBA", (size, size), buffer.raw, "raw", "BGRA", 0, 1).copy()
    if img.getextrema()[3][1] == 0:         # an old icon without alpha: treat every pixel as solid
        img.putalpha(255)
    return img


def exe_icon(path: Path, size: int = ICON_PX) -> Image.Image | None:
    """The icon of a Windows program, size x size, or None when it cannot be read."""
    if os.name != "nt" or not path.is_file():
        return None
    try:
        user32, gdi32 = _win32()
        icon, icon_id = wt.HICON(), wt.UINT()
        if user32.PrivateExtractIconsW(str(path), 0, size, size, ctypes.byref(icon), ctypes.byref(icon_id), 1, 0) < 1:
            return None
        if not icon:
            return None
        info = _IconInfo()
        try:
            if not user32.GetIconInfo(icon, ctypes.byref(info)) or not info.hbmColor:
                return None
            return _bitmap_pixels(user32, gdi32, info.hbmColor, size)
        finally:
            for bitmap in (info.hbmColor, info.hbmMask):
                if bitmap:
                    gdi32.DeleteObject(bitmap)
            user32.DestroyIcon(icon)
    except (AttributeError, OSError, ValueError):
        return None


@lru_cache(maxsize=None)
def program_icon_source(kind: str) -> Image.Image | None:
    """The program's full-size icon from its installed .exe, or None."""
    for path in program_exes(kind):
        img = exe_icon(path)
        if img is not None:
            return img
    return None


def render_stand_in(kind: str, size: int) -> Image.Image:
    """A rounded square in the program's colour with its first letter."""
    big = size * 4
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((0, 0, big - 1, big - 1), radius=big * STAND_IN_RADIUS,
                           fill=STAND_IN_COLORS.get(kind, "#5f6368"))
    letter = PROGRAM_NAMES.get(kind, "?")[0]
    try:
        font = ImageFont.truetype("segoeuib.ttf", int(big * 0.6))
    except OSError:
        font = ImageFont.load_default()
    draw.text((big / 2, big / 2), letter, fill="white", font=font, anchor="mm")
    return img.resize((size, size), Image.LANCZOS)


def render_program_icon(kind: str, size: int) -> Image.Image:
    source = program_icon_source(kind)
    if source is not None:
        return source.resize((size, size), Image.LANCZOS)
    return render_stand_in(kind, size)
