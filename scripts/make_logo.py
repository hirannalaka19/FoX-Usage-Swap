"""Draw the FoX Usage Swap logo (geometric fox + usage gauge badge).

Writes assets/logo.ico (app/shortcut icon) and assets/logo.png (256 px, used in
the app header and the tray). Run:  python scripts/make_logo.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

OUT_DIR = Path(__file__).resolve().parents[1] / "assets"
S = 1024  # drawing canvas; everything below is in 0..1024 units
ORANGE = (242, 107, 29, 255)
ORANGE_DARK = (201, 78, 14, 255)
WHITE = (250, 246, 240, 255)
INK = (24, 26, 33, 255)
BG_TOP = (36, 40, 50)
BG_BOTTOM = (16, 18, 24)


def background() -> Image.Image:
    grad = Image.new("RGBA", (S, S))
    px = grad.load()
    for y in range(S):
        f = y / (S - 1)
        c = tuple(round(a + (b - a) * f) for a, b in zip(BG_TOP, BG_BOTTOM))
        for x in range(S):
            px[x, y] = (*c, 255)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((24, 24, S - 24, S - 24), radius=220, fill=255)
    out = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    out.paste(grad, (0, 0), mask)
    return out


def fox(draw: ImageDraw.ImageDraw) -> None:
    head = [
        (210, 170), (400, 360), (512, 330), (624, 360), (814, 170),
        (800, 500), (870, 600), (512, 880), (154, 600), (224, 500),
    ]
    draw.polygon(head, fill=ORANGE)
    # inner ears
    draw.polygon([(250, 250), (370, 375), (290, 450)], fill=ORANGE_DARK)
    draw.polygon([(774, 250), (654, 375), (734, 450)], fill=ORANGE_DARK)
    # white cheeks / muzzle
    draw.polygon([(154, 600), (420, 610), (512, 880)], fill=WHITE)
    draw.polygon([(870, 600), (604, 610), (512, 880)], fill=WHITE)
    # forehead stripe shading
    draw.polygon([(512, 330), (560, 520), (512, 760), (464, 520)], fill=ORANGE_DARK)
    # eyes
    draw.polygon([(318, 505), (440, 545), (420, 580), (330, 555)], fill=INK)
    draw.polygon([(706, 505), (584, 545), (604, 580), (694, 555)], fill=INK)
    # nose
    draw.polygon([(470, 820), (554, 820), (512, 880)], fill=INK)


def badge(draw: ImageDraw.ImageDraw) -> None:
    cx, cy, r = 790, 790, 168
    draw.ellipse((cx - r - 26, cy - r - 26, cx + r + 26, cy + r + 26), fill=BG_BOTTOM + (255,))
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=ORANGE)
    g = r - 52
    box = (cx - g, cy - g, cx + g, cy + g)
    draw.arc(box, start=135, end=405, fill=(255, 255, 255, 90), width=34)
    draw.arc(box, start=135, end=320, fill=WHITE, width=34)
    for angle_box in ((135,), (320,)):
        _cap(draw, cx, cy, g - 17, angle_box[0], 17, WHITE)
    draw.line([(cx, cy), (cx + 62, cy - 52)], fill=WHITE, width=30)
    draw.ellipse((cx - 30, cy - 30, cx + 30, cy + 30), fill=WHITE)


def _cap(draw: ImageDraw.ImageDraw, cx: float, cy: float, rad: float, deg: float, half: float, fill) -> None:
    import math

    a = math.radians(deg)
    x, y = cx + rad * math.cos(a), cy + rad * math.sin(a)
    draw.ellipse((x - half, y - half, x + half, y + half), fill=fill)


def build() -> Image.Image:
    img = background()
    draw = ImageDraw.Draw(img)
    fox(draw)
    badge(draw)
    return img


def main() -> None:
    img = build()
    big = img.resize((256, 256), Image.LANCZOS)
    big.save(OUT_DIR / "logo.png")
    big.save(
        OUT_DIR / "logo.ico",
        sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64), (128, 128), (256, 256)],
    )


if __name__ == "__main__":
    main()
