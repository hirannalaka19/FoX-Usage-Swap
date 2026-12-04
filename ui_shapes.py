"""Anti-aliased shapes (rounded rects, rings, circles, sparklines) rendered with Pillow.

Tk's canvas draws jagged curves, so shapes are drawn at SUPERSAMPLE x size and
downscaled. Images are cached by their parameters (least-recently-used ones
are dropped). Tk shows an image only while Python holds a reference to it, so
every canvas keeps its own references: use `put()` / `hold()` when placing an
image and `release()` before redrawing.
"""

from __future__ import annotations

import math
import tkinter as tk
from collections import OrderedDict

from PIL import Image, ImageDraw, ImageTk

SUPERSAMPLE = 4
# Exact area average for the whole-number downscale. Sharper filters (Lanczos) overshoot
# at edges and leave stray near-transparent pixels that show as dots on light backgrounds.
DOWNSCALE = Image.BOX
MAX_CACHE = 900
_REFS = "_fox_image_refs"


def rgba(color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    color = color.lstrip("#")
    return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16), alpha


def clear(color: str) -> tuple[int, int, int, int]:
    """Fully transparent, but carrying `color`.

    Downscaling blends neighbouring pixels including transparent ones; if those
    were black, every curved edge would get a dark fringe on light backgrounds.
    """
    return rgba(color, 0)


def hold(canvas: tk.Misc, image: ImageTk.PhotoImage) -> ImageTk.PhotoImage:
    """Keep `image` alive for as long as `canvas` shows it."""
    refs = getattr(canvas, _REFS, None)
    if refs is None:
        refs = []
        setattr(canvas, _REFS, refs)
    refs.append(image)
    return image


def release(canvas: tk.Misc) -> None:
    """Forget held images (call right after canvas.delete('all'))."""
    setattr(canvas, _REFS, [])


def put(canvas: tk.Canvas, x: float, y: float, image: ImageTk.PhotoImage, **kwargs) -> int:
    """create_image that also holds the image. Anchor defaults to top-left."""
    kwargs.setdefault("anchor", "nw")
    return canvas.create_image(x, y, image=hold(canvas, image), **kwargs)


class Shapes:
    def __init__(self, master: tk.Misc) -> None:
        self.master = master
        self._cache: OrderedDict[tuple, ImageTk.PhotoImage] = OrderedDict()

    def _get(self, key: tuple) -> ImageTk.PhotoImage | None:
        image = self._cache.get(key)
        if image is not None:
            self._cache.move_to_end(key)
        return image

    def _store(self, key: tuple | None, image: Image.Image) -> ImageTk.PhotoImage:
        photo = ImageTk.PhotoImage(image, master=self.master)
        if key is not None:
            self._cache[key] = photo
            while len(self._cache) > MAX_CACHE:
                self._cache.popitem(last=False)
        return photo

    def rounded(
        self, w: float, h: float, r: float, fill: str,
        outline: str | None = None, width: float = 0, alpha: int = 255,
    ) -> ImageTk.PhotoImage:
        w, h = max(1, round(w)), max(1, round(h))
        key = ("rr", w, h, round(r, 1), fill, outline, round(width, 1), alpha)
        cached = self._get(key)
        if cached is not None:
            return cached
        ss = SUPERSAMPLE
        line = max(1, round(width * ss)) if outline and width else 0
        img = Image.new("RGBA", (w * ss, h * ss), clear(outline if line else fill))
        draw = ImageDraw.Draw(img)
        box = (0, 0, w * ss - 1, h * ss - 1)
        draw.rounded_rectangle(
            box, radius=r * ss, fill=rgba(fill, alpha),
            outline=rgba(outline) if line else None, width=line,
        )
        return self._store(key, img.resize((w, h), DOWNSCALE))

    def circle(self, d: float, fill: str) -> ImageTk.PhotoImage:
        d = max(1, round(d))
        key = ("c", d, fill)
        cached = self._get(key)
        if cached is not None:
            return cached
        ss = SUPERSAMPLE
        img = Image.new("RGBA", (d * ss, d * ss), clear(fill))
        ImageDraw.Draw(img).ellipse((0, 0, d * ss - 1, d * ss - 1), fill=rgba(fill))
        return self._store(key, img.resize((d, d), DOWNSCALE))

    def ring(
        self, d: float, thickness: float, pct: float, color: str, track: str,
        marker_pct: float | None = None, marker_color: str | None = None, cache: bool = True,
    ) -> ImageTk.PhotoImage:
        """Progress ring. Pass cache=False for one-off animation frames."""
        d = max(4, round(d))
        pct = max(0.0, min(pct, 100.0))
        marker = None if marker_pct is None else round(max(0.0, min(marker_pct, 100.0)), 1)
        key = ("ring", d, round(thickness, 1), round(pct, 1), color, track, marker, marker_color)
        cached = self._get(key) if cache else None
        if cached is not None:
            return cached
        ss = SUPERSAMPLE
        size, t = d * ss, thickness * ss
        img = Image.new("RGBA", (size, size), clear(track))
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
        return self._store(key if cache else None, img.resize((d, d), DOWNSCALE))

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

    def sparkline(
        self, w: float, h: float, series: tuple[tuple[tuple[tuple[float, float], ...], str], ...],
        grid: str, line_width: float = 1.6,
    ) -> ImageTk.PhotoImage:
        """Line graph of (x 0..1, pct 0..100) point series, each with its color."""
        w, h = max(8, round(w)), max(8, round(h))
        key = ("spark", w, h, series, grid, round(line_width, 1))
        cached = self._get(key)
        if cached is not None:
            return cached
        ss = SUPERSAMPLE
        img = Image.new("RGBA", (w * ss, h * ss), clear(series[0][1] if series else grid))
        draw = ImageDraw.Draw(img)
        pad = line_width * ss
        span_w, span_h = w * ss - 2 * pad, h * ss - 2 * pad
        for level in (0, 50, 100):
            y = pad + span_h * (1 - level / 100)
            draw.line([(pad, y), (w * ss - pad, y)], fill=rgba(grid), width=max(1, ss // 2))
        for points, color in series:
            xy = [(pad + span_w * x, pad + span_h * (1 - max(0.0, min(p, 100.0)) / 100)) for x, p in points]
            if len(xy) >= 2:
                draw.line(xy, fill=rgba(color), width=round(line_width * ss), joint="curve")
            for x, y in xy[-1:]:
                r = line_width * ss * 1.4
                draw.ellipse((x - r, y - r, x + r, y + r), fill=rgba(color))
        return self._store(key, img.resize((w, h), DOWNSCALE))
