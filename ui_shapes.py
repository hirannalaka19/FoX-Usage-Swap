"""Anti-aliased shapes (rounded rects, rings, circles) rendered with Pillow.

Tk's canvas draws jagged curves, so shapes are drawn at SUPERSAMPLE x size and
downscaled. Images are cached by their parameters; Tk needs a live reference
to every PhotoImage it shows, which the cache also provides.
"""

from __future__ import annotations

import math
import tkinter as tk

from PIL import Image, ImageDraw, ImageTk

SUPERSAMPLE = 4
MAX_CACHE = 600


def rgba(color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    color = color.lstrip("#")
    return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16), alpha


class Shapes:
    def __init__(self, master: tk.Misc) -> None:
        self.master = master
        self._cache: dict[tuple, ImageTk.PhotoImage] = {}

    def _store(self, key: tuple, image: Image.Image) -> ImageTk.PhotoImage:
        if len(self._cache) > MAX_CACHE:
            self._cache.clear()
        photo = ImageTk.PhotoImage(image, master=self.master)
        self._cache[key] = photo
        return photo

    def rounded(
        self, w: float, h: float, r: float, fill: str,
        outline: str | None = None, width: float = 0, alpha: int = 255,
    ) -> ImageTk.PhotoImage:
        w, h = max(1, round(w)), max(1, round(h))
        key = ("rr", w, h, round(r, 1), fill, outline, round(width, 1), alpha)
        if key in self._cache:
            return self._cache[key]
        ss = SUPERSAMPLE
        img = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        box = (0, 0, w * ss - 1, h * ss - 1)
        line = max(1, round(width * ss)) if outline and width else 0
        draw.rounded_rectangle(
            box, radius=r * ss, fill=rgba(fill, alpha),
            outline=rgba(outline) if line else None, width=line,
        )
        return self._store(key, img.resize((w, h), Image.LANCZOS))

    def circle(self, d: float, fill: str) -> ImageTk.PhotoImage:
        d = max(1, round(d))
        key = ("c", d, fill)
        if key in self._cache:
            return self._cache[key]
        ss = SUPERSAMPLE
        img = Image.new("RGBA", (d * ss, d * ss), (0, 0, 0, 0))
        ImageDraw.Draw(img).ellipse((0, 0, d * ss - 1, d * ss - 1), fill=rgba(fill))
        return self._store(key, img.resize((d, d), Image.LANCZOS))

    def ring(
        self, d: float, thickness: float, pct: float, color: str, track: str,
        marker_pct: float | None = None, marker_color: str | None = None,
    ) -> ImageTk.PhotoImage:
        d = max(4, round(d))
        pct = max(0.0, min(pct, 100.0))
        marker = None if marker_pct is None else round(max(0.0, min(marker_pct, 100.0)), 1)
        key = ("ring", d, round(thickness, 1), round(pct, 1), color, track, marker, marker_color)
        if key in self._cache:
            return self._cache[key]
        ss = SUPERSAMPLE
        size, t = d * ss, thickness * ss
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        box = (0, 0, size - 1, size - 1)
        draw.ellipse(box, outline=rgba(track), width=round(t))
        if pct > 0:
            end = -90 + 360 * pct / 100
            draw.arc(box, start=-90, end=end, fill=rgba(color), width=round(t))
            if pct < 100:
                for angle in (-90, end):
                    self._cap(draw, size, t, angle, color)
        if marker is not None and marker_color:
            self._marker(draw, size, t, -90 + 360 * marker / 100, marker_color)
        return self._store(key, img.resize((d, d), Image.LANCZOS))

    @staticmethod
    def _point(size: float, t: float, angle_deg: float) -> tuple[float, float]:
        radius = (size - t) / 2
        a = math.radians(angle_deg)
        return size / 2 + radius * math.cos(a), size / 2 + radius * math.sin(a)

    def _cap(self, draw: ImageDraw.ImageDraw, size: float, t: float, angle: float, color: str) -> None:
        x, y = self._point(size, t, angle)
        draw.ellipse((x - t / 2, y - t / 2, x + t / 2, y + t / 2), fill=rgba(color))

    def _marker(self, draw: ImageDraw.ImageDraw, size: float, t: float, angle: float, color: str) -> None:
        a = math.radians(angle)
        outer, inner = size / 2 + t * 0.15, size / 2 - t * 1.25
        c = size / 2
        start = (c + outer * math.cos(a), c + outer * math.sin(a))
        end = (c + inner * math.cos(a), c + inner * math.sin(a))
        draw.line([start, end], fill=rgba(color), width=max(2, round(t * 0.28)))
