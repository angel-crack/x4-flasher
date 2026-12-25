"""Fonts and lines of text for the 1-bit pictures (sleep.py, widgets.py)."""

import re
from functools import lru_cache
from pathlib import Path

from PIL import ImageDraw, ImageFont

# The reader's own UI font, shipped with the app: the web, a Mac and the server draw the same.
HERE = Path(__file__).parent / "fonts"
FONTS = {False: HERE / "Ubuntu-Regular.ttf", True: HERE / "Ubuntu-Bold.ttf"}

# Emoji have no black-and-white drawing in it (they came out as empty boxes). ✓ stays.
_EMOJI = re.compile(" ?[\U0001F000-\U0001FAFF\u2600-\u2712\u2714-\u27BF\u2B00-\u2BFF\uFE0E\uFE0F\u200D\u20E3\U000E0020-\U000E007F]+")
_LIKE = str.maketrans({"▸": "›", "✓": "√", "→": ">", "←": "<", "●": "•", "■": "•"})


def plain(text: str) -> str:
    """Text without emoji; leading spaces stay, they mean an indent."""
    body = text.lstrip(" ")
    clean = _EMOJI.sub("", body)
    return text if clean == body else text[: len(text) - len(body)] + clean.strip()


@lru_cache(maxsize=256)
def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS[bold]), size)


def fit(draw: ImageDraw.ImageDraw, text: str, f, width: int) -> str:
    text = plain(text).translate(_LIKE)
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
    x, width, line = x0, x1 - x0, plain(line).translate(_LIKE)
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
