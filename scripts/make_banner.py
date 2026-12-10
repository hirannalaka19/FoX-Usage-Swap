"""Draw the README banner, the GitHub social preview and the screenshot showcase.

    python scripts/make_banner.py        writes docs/img/banner.png, social-preview.png, showcase.png

Built from the logo, the bundled Poppins fonts and the screenshots in docs/img
(retake those first with scripts/make_screenshots.py), so the pictures always
match the app. Only made-up demo accounts appear in them.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
ASSETS, IMG = ROOT / "assets", ROOT / "docs" / "img"

BG = (10, 11, 13)
BG_LIFT = (19, 21, 24)
BRAND = (245, 138, 60)
TEXT = (241, 243, 246)
MUTED = (150, 156, 166)
CHIP_BG = (28, 31, 36)
CHIP_EDGE = (44, 48, 55)
WINDOW_RADIUS = 10          # Windows 11 window corners, in screenshot pixels
TAGLINE = "Claude in VSCode and Gemini in Antigravity: every account's limits at a glance. Switch in one click."
CHIPS = ("Claude + Gemini", "VSCode + Antigravity", "5-hour, weekly and Fable limits", "Auto-switch",
         "Windows 10 & 11")


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(ASSETS / "fonts" / f"Poppins-{name}.ttf"), size)


def backdrop(width: int, height: int, glow_at: tuple[float, float], glow_size: float) -> Image.Image:
    """Near-black, a little lighter at the top, with a soft orange glow."""
    top = Image.new("RGB", (width, height), BG_LIFT)
    fade = Image.linear_gradient("L").resize((width, height))
    img = Image.composite(Image.new("RGB", (width, height), BG), top, fade)
    glow = Image.new("L", (width, height), 0)
    r = int(min(width, height) * glow_size)
    cx, cy = int(width * glow_at[0]), int(height * glow_at[1])
    ImageDraw.Draw(glow).ellipse((cx - r, cy - r, cx + r, cy + r), fill=38)
    glow = glow.filter(ImageFilter.GaussianBlur(r * 0.55))
    return Image.composite(Image.new("RGB", (width, height), BRAND), img, glow)


def dots(img: Image.Image, spacing: int, color: tuple[int, int, int]) -> None:
    """A faint dot grid, fading out towards the left."""
    width, height = img.size
    layer = Image.new("RGB", img.size, color)
    mask = Image.new("L", img.size, 0)
    draw = ImageDraw.Draw(mask)
    for y in range(spacing // 2, height, spacing):
        for x in range(spacing // 2, width, spacing):
            draw.ellipse((x - 1, y - 1, x + 1, y + 1), fill=int(60 * x / width))
    img.paste(layer, (0, 0), mask)


def window_shot(name: str, scale: float) -> Image.Image:
    """A screenshot with its rounded Windows 11 corners cut cleanly (RGBA)."""
    shot = Image.open(IMG / name).convert("RGBA")
    shot = shot.resize((round(shot.width * scale), round(shot.height * scale)), Image.LANCZOS)
    mask = Image.new("L", shot.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, shot.width - 1, shot.height - 1),
                                           radius=round(WINDOW_RADIUS * scale), fill=255)
    shot.putalpha(ImageChops.multiply(shot.getchannel("A"), mask))
    return shot


def drop(canvas: Image.Image, shot: Image.Image, x: int, y: int, blur: int) -> None:
    """Paste with a soft shadow and a thin light edge, so a dark window stands off a dark page."""
    shadow = Image.new("RGBA", (shot.width + 4 * blur, shot.height + 4 * blur), (0, 0, 0, 0))
    shadow.paste((0, 0, 0, 200), (2 * blur, 2 * blur + blur // 2), shot.getchannel("A"))
    canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(blur)), (x - 2 * blur, y - 2 * blur))
    edge = Image.new("RGBA", (shot.width + 2, shot.height + 2), (0, 0, 0, 0))
    edge.paste((255, 255, 255, 38), (0, 0), shot.getchannel("A").resize(edge.size))
    canvas.alpha_composite(edge, (x - 1, y - 1))
    canvas.alpha_composite(shot, (x, y))


def chips(draw: ImageDraw.ImageDraw, x: int, y: int, labels: tuple[str, ...], size: int, max_width: int) -> None:
    """Feature chips from (x, y), wrapping to a new line past max_width."""
    f = font("Medium", size)
    pad_x, height = round(size * 0.9), round(size * 2.1)
    left = x
    for label in labels:
        width = round(draw.textlength(label, font=f)) + 2 * pad_x
        if x > left and x + width > left + max_width:
            x, y = left, y + height + round(size * 0.6)
        draw.rounded_rectangle((x, y, x + width, y + height), radius=height // 2, fill=CHIP_BG, outline=CHIP_EDGE, width=2)
        draw.ellipse((x + pad_x - size // 2, y + height // 2 - 4, x + pad_x - size // 2 + 8, y + height // 2 + 4), fill=BRAND)
        draw.text((x + pad_x + size // 2, y + height / 2), label, font=f, fill=TEXT, anchor="lm")
        x += width + round(size * 0.8)


def title_block(img: Image.Image, x: int, y: int, logo_size: int, title_size: int, tagline_size: int,
                chip_size: int, tagline_width: int) -> None:
    """Logo, name, tagline and feature chips, top-left corner at (x, y)."""
    logo = Image.open(ASSETS / "logo.png").convert("RGBA").resize((logo_size, logo_size), Image.LANCZOS)
    img.alpha_composite(logo, (x, y))
    draw = ImageDraw.Draw(img)
    title_x = x + logo_size + round(logo_size * 0.22)
    draw.text((title_x, y + logo_size / 2), "FoX", font=font("SemiBold", title_size), fill=BRAND, anchor="lm")
    fox_w = draw.textlength("FoX ", font=font("SemiBold", title_size))
    draw.text((title_x + fox_w, y + logo_size / 2), "Usage Swap", font=font("SemiBold", title_size), fill=TEXT, anchor="lm")
    tag_font, line_y = font("Regular", tagline_size), y + logo_size + round(tagline_size * 1.3)
    for line in wrap(draw, TAGLINE, tag_font, tagline_width):
        draw.text((x, line_y), line, font=tag_font, fill=MUTED)
        line_y += round(tagline_size * 1.45)
    chips(draw, x, line_y + round(tagline_size * 0.9), CHIPS, chip_size, tagline_width)


def wrap(draw: ImageDraw.ImageDraw, text: str, f: ImageFont.FreeTypeFont, width: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        test = f"{line} {word}".strip()
        if draw.textlength(test, font=f) <= width or not line:
            line = test
        else:
            lines.append(line)
            line = word
    return [*lines, line]


def banner() -> Image.Image:
    """Wide picture for the top of the README: words on the left, the app rising from the bottom right."""
    width, height = 2400, 760
    img = backdrop(width, height, (0.16, 0.42), 0.55).convert("RGBA")
    dots(img, 34, (90, 96, 106))
    title_block(img, 130, 190, 150, 104, 36, 27, 1350)
    main = window_shot("main.png", 1.45)
    main_x = width - main.width - 150
    drop(img, main, main_x, 120, 28)
    strip = window_shot("taskbar-strip.png", 1.5)
    drop(img, strip, main_x - strip.width // 2, 600, 18)
    return fade_bottom(img, 120)


def social_preview() -> Image.Image:
    """1280 x 640, what GitHub shows when the repository link is shared."""
    width, height = 1280, 640
    img = backdrop(width, height, (0.2, 0.45), 0.6).convert("RGBA")
    dots(img, 26, (90, 96, 106))
    title_block(img, 72, 170, 96, 64, 23, 17, 700)
    main = window_shot("main.png", 1.0)
    drop(img, main, width - main.width - 70, 86, 22)
    return fade_bottom(img, 70)


def showcase() -> Image.Image:
    """Three windows side by side: the account in use, every account as a compact list, settings."""
    names = ("main.png", "compact.png", "settings-auto-switch.png")
    shots = [window_shot(name, 1.0) for name in names]
    gap, margin = 56, 70
    width = sum(s.width for s in shots) + gap * (len(shots) - 1) + 2 * margin
    height = max(s.height for s in shots) + 2 * margin
    img = backdrop(width, height, (0.5, 0.15), 0.9).convert("RGBA")
    x = margin
    for shot in shots:
        drop(img, shot, x, margin + (height - 2 * margin - shot.height) // 2, 24)
        x += shot.width + gap
    return img


def fade_bottom(img: Image.Image, depth: int) -> Image.Image:
    """Let anything that reaches the bottom edge sink into the background."""
    width, height = img.size
    ramp = Image.linear_gradient("L").resize((width, depth))
    mask = Image.new("L", (width, height), 0)
    mask.paste(ramp, (0, height - depth))
    return Image.composite(Image.new("RGBA", img.size, BG + (255,)), img, mask)


def main() -> int:
    outputs = {"banner.png": banner(), "social-preview.png": social_preview(), "showcase.png": showcase()}
    for name, img in outputs.items():
        img.convert("RGB").save(IMG / name, optimize=True)
        sys.stdout.write(f"{name} {img.width}x{img.height}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
