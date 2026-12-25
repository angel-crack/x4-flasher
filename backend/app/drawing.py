"""Fonts and lines of text for the 1-bit pictures (sleep.py, widgets.py)."""

from functools import lru_cache
from pathlib import Path

from PIL import ImageDraw, ImageFont

# DejaVu comes from the image (fonts-dejavu-core); Arial is a macOS fallback for local dev.
FONTS = {
    False: [Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"), Path("/System/Library/Fonts/Supplemental/Arial.ttf")],
    True: [Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"), Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf")],
}


@lru_cache(maxsize=256)
def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    for p in FONTS[bold]:
        if p.exists():
            return ImageFont.truetype(str(p), size)
    return ImageFont.load_default(size)  # Pillow's own font (no accents); last resort


def fit(draw: ImageDraw.ImageDraw, text: str, f, width: int) -> str:
    if draw.textlength(text, font=f) <= width:
        return text
    lo, hi = 0, len(text) - 1  # the longest start that fits with its "…"
    while lo < hi:
        mid = (lo + hi + 1) // 2
        lo, hi = (mid, hi) if draw.textlength(text[:mid] + "…", font=f) <= width else (lo, mid - 1)
    return text[:lo].rstrip() + "…"


def text_line(draw: ImageDraw.ImageDraw, x0: int, x1: int, y: int, line: str, f) -> None:
    """Same rules as the reader's own screens: leading spaces indent, and a run
    of 2+ spaces after some text puts the rest flush right."""
    x, width = x0, x1 - x0
    stripped = line.lstrip(" ")
    if len(stripped) < len(line):
        x, width = x + 20, width - 20
    gap = stripped.find("  ")  # the first one: a value can have its own ("$90.000  7%")
    if gap > 0 and stripped[gap:].strip():
        label, value = stripped[:gap].rstrip(), stripped[gap:].strip()
        vw = draw.textlength(value, font=f)
        draw.text((x + width - vw, y), value, font=f, fill=0)
        draw.text((x, y), fit(draw, label, f, int(width - vw - 12)), font=f, fill=0)
    else:
        draw.text((x, y), fit(draw, stripped, f, width), font=f, fill=0)
