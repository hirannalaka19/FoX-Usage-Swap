"""Charts for the dashboard, rendered with Pillow: area chart, radar, glow accents.

Each function returns a Tk image from the shared Shapes cache, keyed by its
inputs, so a chart is only re-rendered when its data or size changes.
"""

from __future__ import annotations

import math

from PIL import Image, ImageDraw, ImageFilter, ImageTk

from ui_shapes import DOWNSCALE, Shapes, clear, rgba

SS = 3                       # supersampling for charts
FILL_TOP_ALPHA = 150         # area fill: opacity just under the line
GRID_ALPHA = 150

Points = tuple[tuple[float, float], ...]          # (x 0..1, percent 0..100)
Series = tuple[Points, str, bool]                 # points, colour, filled


def _xy(points: Points, w: float, h: float, pad: float) -> list[tuple[float, float]]:
    span_w, span_h = w - 2 * pad, h - 2 * pad
    return [(pad + span_w * max(0.0, min(x, 1.0)), pad + span_h * (1 - max(0.0, min(p, 100.0)) / 100)) for x, p in points]


def _gradient_mask(w: int, h: int, top_alpha: int) -> Image.Image:
    """Vertical fade from top_alpha at the top to 0 at the bottom."""
    column = Image.new("L", (1, h))
    column.putdata([round(top_alpha * (1 - y / max(1, h - 1)) ** 1.4) for y in range(h)])
    return column.resize((w, h))


def area_chart(shapes: Shapes, w: float, h: float, series: tuple[Series, ...], grid: str,
               line_width: float = 2.0, levels: tuple[int, ...] = (0, 25, 50, 75, 100)) -> ImageTk.PhotoImage:
    """Lines over a 0-100% grid; filled series get a gradient that fades toward the baseline."""
    w, h = max(16, round(w)), max(16, round(h))
    key = ("area", w, h, series, grid, round(line_width, 1), levels)
    cached = shapes._get(key)
    if cached is not None:
        return cached
    W, H, pad = w * SS, h * SS, line_width * SS * 1.5
    img = Image.new("RGBA", (W, H), clear(grid))
    draw = ImageDraw.Draw(img)
    for level in levels:
        y = pad + (H - 2 * pad) * (1 - level / 100)
        draw.line([(pad, y), (W - pad, y)], fill=rgba(grid, GRID_ALPHA), width=max(1, SS // 2))
    for points, color, filled in series:
        xy = _xy(points, W, H, pad)
        if len(xy) < 2:
            continue
        if filled:
            shape = Image.new("L", (W, H), 0)
            base = H - pad
            ImageDraw.Draw(shape).polygon([(xy[0][0], base), *xy, (xy[-1][0], base)], fill=255)
            top = min(y for _x, y in xy)
            fade = Image.new("L", (W, H), 0)
            fade.paste(_gradient_mask(W, max(1, round(base - top)), FILL_TOP_ALPHA), (0, round(top)))
            layer = Image.new("RGBA", (W, H), rgba(color))
            layer.putalpha(Image.composite(fade, Image.new("L", (W, H), 0), shape))
            img = Image.alpha_composite(img, layer)
            draw = ImageDraw.Draw(img)
    for points, color, _filled in series:
        xy = _xy(points, W, H, pad)
        if len(xy) >= 2:
            draw.line(xy, fill=rgba(color), width=round(line_width * SS), joint="curve")
        if xy:
            x, y = xy[-1]
            r = line_width * SS * 1.6
            draw.ellipse((x - r, y - r, x + r, y + r), fill=rgba(color))
    return shapes._store(key, img.resize((w, h), DOWNSCALE))


def radar_points(values: tuple[float, ...], cx: float, cy: float, radius: float) -> list[tuple[float, float]]:
    """Vertices of a radar polygon: one axis per value (0..1), first axis pointing up."""
    count = len(values)
    out = []
    for i, value in enumerate(values):
        angle = -math.pi / 2 + 2 * math.pi * i / count
        r = radius * max(0.0, min(value, 1.0))
        out.append((cx + r * math.cos(angle), cy + r * math.sin(angle)))
    return out


def radar(shapes: Shapes, size: float, values: tuple[float, ...], color: str, grid: str,
          rings: int = 3) -> ImageTk.PhotoImage:
    """Radar chart with one axis per value (needs at least three)."""
    size = max(24, round(size))
    values = tuple(round(v, 3) for v in values)
    key = ("radar", size, values, color, grid, rings)
    cached = shapes._get(key)
    if cached is not None:
        return cached
    S = size * SS
    img = Image.new("RGBA", (S, S), clear(grid))
    draw = ImageDraw.Draw(img)
    c, radius = S / 2, S / 2 - 3 * SS
    full = tuple(1.0 for _ in values)
    for ring in range(1, rings + 1):
        outline = radar_points(tuple(ring / rings for _ in values), c, c, radius)
        draw.polygon(outline, outline=rgba(grid, 210), width=max(1, SS // 2))
    for x, y in radar_points(full, c, c, radius):
        draw.line([(c, c), (x, y)], fill=rgba(grid, 170), width=max(1, SS // 2))
    shape = radar_points(values, c, c, radius)
    layer = Image.new("RGBA", (S, S), clear(color))
    ImageDraw.Draw(layer).polygon(shape, fill=rgba(color, 80))
    img = Image.alpha_composite(img, layer)
    draw = ImageDraw.Draw(img)
    draw.line([*shape, shape[0]], fill=rgba(color), width=round(1.6 * SS), joint="curve")
    for x, y in shape:
        r = 2.6 * SS
        draw.ellipse((x - r, y - r, x + r, y + r), fill=rgba(color))
    return shapes._store(key, img.resize((size, size), DOWNSCALE))


def glow(shapes: Shapes, w: float, h: float, color: str, blur: float, alpha: int = 200) -> ImageTk.PhotoImage:
    """Soft neon glow: a blurred bar of light for the dashboard's edges."""
    w, h = max(8, round(w)), max(8, round(h))
    key = ("glow", w, h, color, round(blur, 1), alpha)
    cached = shapes._get(key)
    if cached is not None:
        return cached
    img = Image.new("RGBA", (w, h), clear(color))
    margin = blur * 2.2
    ImageDraw.Draw(img).rounded_rectangle((margin, margin, w - margin, h - margin), radius=min(w, h) / 4,
                                          fill=rgba(color, alpha))
    return shapes._store(key, img.filter(ImageFilter.GaussianBlur(blur)))
