"""The reader's sleep screen: a 1-bit image of the screens marked "en reposo".

The reader sleeps with this image on the panel (e-ink keeps it without power),
wakes every few minutes, asks for the image again and redraws only when it
changed (ETag / If-None-Match). The last picture handed to each reader is kept
(`sleepShown`), so the web shows the very same pixels.

Image format ("1bpp-msb-480x800"): 480×800 pixels in portrait, as the reader
is held; rows top to bottom, 60 bytes per row, most significant bit = leftmost
pixel, bit 1 = black. 48 000 bytes, no header.
"""

import base64
import hashlib
import io
import zlib
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFont

from . import agenda, habits, widgets
from .drawing import fit as _fit, font, text_line

WIDTH, HEIGHT = 480, 800
FORMAT = "1bpp-msb-480x800"
MAX_BLOCKS = 4
REFRESH_CHOICES = (5, 15, 30, 60)
DEFAULT_REFRESH_MINUTES = 5

MARGIN = 22
VIEWS = {"agenda": agenda, "habits": habits}  # blocks drawn as more than lines of text
FOOT_H = 34
UBUNTU = Path(__file__).parent / "fonts" / "Ubuntu-Regular.ttf"  # the reader's own UI font
def sleep_settings(device: dict) -> dict:
    s = (device.get("settings") or {}).get("sleep") or {}
    minutes = s.get("refreshMinutes") if s.get("refreshMinutes") in REFRESH_CHOICES else DEFAULT_REFRESH_MINUTES
    return {"enabled": bool(s.get("enabled")), "refreshMinutes": minutes}


def custom_widgets(device: dict) -> list[dict]:
    """The person's own design (see widgets.py), or [] while the automatic one is on."""
    layout = ((device.get("settings") or {}).get("sleep") or {}).get("layout") or {}
    return (layout.get("widgets") or []) if layout.get("on") else []


def sleep_rotation(device: dict) -> int:
    """How the reader is held to read its sleep screen (see widgets.Rotation); the automatic one is upright."""
    return ((device["settings"]["sleep"]["layout"]).get("rotation") or 0) if custom_widgets(device) else 0


def sleep_screen_indexes(device: dict) -> list[int]:
    screens = (device.get("settings") or {}).get("screens") or []
    return [i for i, s in enumerate(screens) if s.get("sleep")][:MAX_BLOCKS]


def content_key(blocks: list[dict]) -> str:
    """What the picture shows, without the clock: same data → same ETag."""
    h = hashlib.sha256()
    for b in blocks:
        h.update((b.get("title") or "").encode())
        for line in b.get("lines") or []:
            h.update(b"\n" + line.encode())
        h.update(b"\x00")
    return h.hexdigest()[:24]


def render(blocks: list[dict], footer: str) -> Image.Image:
    img = Image.new("L", (WIDTH, HEIGHT), 255)
    draw = ImageDraw.Draw(img)
    foot_f = font(16)
    foot_h = FOOT_H
    top, bottom = MARGIN, HEIGHT - foot_h - 8
    blocks = blocks or [{"title": "eink", "lines": ["Elige en la web qué mostrar en reposo."]}]

    # Fewer blocks get bigger text.
    n = len(blocks)
    title_f, body_f = (font(30, True), font(24)) if n == 1 else (font(24, True), font(20)) if n == 2 else (font(21, True), font(17))
    title_h = title_f.size + 10
    line_h = body_f.size + 7
    gap = 18
    spaces = _share(blocks, (bottom - top - gap * (n - 1)) // n, title_h + 8, body_f, line_h)

    y = top
    for b, space in zip(blocks, spaces):
        end = y + space
        draw.text((MARGIN, y), _fit(draw, b.get("title") or "", title_f, WIDTH - 2 * MARGIN), font=title_f, fill=0)
        y += title_h
        draw.rectangle((MARGIN, y, WIDTH - MARGIN, y + 1), fill=0)
        y += 8
        if b.get("view"):
            VIEWS[b["view"]["kind"]].draw(draw, b["view"], MARGIN, WIDTH - MARGIN, y, end, font, _fit, body_f)
            y = end + gap
            continue
        lines = [ln for ln in b.get("lines") or []]
        for ln in lines:
            step = line_h if ln.strip() else line_h // 2
            if y + step > end:
                break
            if ln.strip():
                text_line(draw, MARGIN, WIDTH - MARGIN, y, ln, body_f)
            y += step
        y = end + gap

    draw.rectangle((0, HEIGHT - foot_h, WIDTH, HEIGHT - foot_h), fill=0)
    fw = draw.textlength(footer, font=foot_f)
    draw.text(((WIDTH - fw) / 2, HEIGHT - foot_h + 8), footer, font=foot_f, fill=0)
    return img


def _share(blocks: list[dict], fair: int, head: int, body_f, line_h: int) -> list[int]:
    """Equal room for every block, except that the drawn ones (agenda, habits) take what
    the others leave empty."""
    need = [head + (VIEWS[b["view"]["kind"]].height(b["view"], body_f) if b.get("view")
                    else sum(line_h if ln.strip() else line_h // 2 for ln in b.get("lines") or [])) for b in blocks]
    spaces = [fair] * len(blocks)
    for i, b in enumerate(blocks):
        for j in range(len(blocks)):
            take = min(need[i] - spaces[i], spaces[j] - need[j]) if b.get("view") and i != j else 0
            if take > 0:
                spaces[i], spaces[j] = spaces[i] + take, spaces[j] - take
    return spaces


def reader_footer(img: Image.Image, via: str, battery: int | None) -> Image.Image:
    """The picture as the reader shows it: the Hub firmware covers the bottom band with
    its own status (drawFooter in EinkSleep.cpp), in its own font."""
    out = img.convert("L")
    draw = ImageDraw.Draw(out)
    draw.fontmode = "1"
    band = FOOT_H - 1
    draw.rectangle((0, HEIGHT - band, WIDTH, HEIGHT), fill=255)
    text = "Synced · BT" if via == "bluetooth" else "Synced · Wi-Fi"
    if battery is not None:
        text += f"  ·  batería {battery}%"
    f = ImageFont.truetype(str(UBUNTU), 10 * 150 / 72)  # 10 pt at 150 dpi, like the firmware's
    draw.text(((WIDTH - draw.textlength(text, font=f)) // 2, HEIGHT - band + 6), text, font=f, fill=0)
    return out


def from_bits(bits: bytes) -> Image.Image:
    return Image.frombytes("1", (WIDTH, HEIGHT), bytes(b ^ 0xFF for b in bits))


def png_url(img: Image.Image, shrink: int = 1) -> str:
    """The exact 1-bit picture as a data URL; `shrink` > 1 makes a grey thumbnail instead."""
    buf = io.BytesIO()
    (img.convert("1", dither=Image.Dither.NONE) if shrink == 1 else img.convert("L").reduce(shrink)).save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def refresh_seconds(device: dict, change_at: datetime | None = None, now: datetime | None = None) -> int:
    """When the reader should ask again: its usual interval, or right after the
    next meeting starts or ends if that comes first."""
    secs = sleep_settings(device)["refreshMinutes"] * 60
    if change_at and now:
        # A little late on purpose: the reader's clock drifts while it sleeps.
        secs = min(secs, max(int((change_at - now).total_seconds()) + 20, 60))
    return secs


async def remember_shown(db, device: dict, pic: dict, had_etag: str, *, via: str, battery: int | None,
                         refresh: int, now: datetime) -> None:
    """Keeps what this reader has on its panel. `confirmed`: it came back saying it has this picture."""
    seen = {"via": via, "battery": battery, "contactAt": now, "refreshSeconds": refresh}
    confirmed = had_etag.strip().strip('"') == pic["etag"]
    if confirmed:
        r = await db.sleepShown.update_one({"_id": device["_id"], "etag": pic["etag"]}, {"$set": {**seen, "confirmed": True}})
        if r.matched_count:
            return
    await db.sleepShown.replace_one({"_id": device["_id"]}, {
        **seen, "etag": pic["etag"], "bits": zlib.compress(pic["bits"], 9), "sentAt": now, "confirmed": confirmed,
        "rotation": pic.get("rotation", 0)}, upsert=True)


def to_bits(img: Image.Image) -> bytes:
    """Packed 1-bit, bit 1 = black (Pillow's mode "1" uses 1 = white)."""
    bw = img.convert("1", dither=Image.Dither.NONE)
    return bytes(b ^ 0xFF for b in bw.tobytes())


def footer_text(changed_at: datetime, battery: int | None) -> str:
    text = f"actualizado {changed_at.strftime('%H:%M')}"
    if battery is not None:
        text += f"  ·  batería {battery}%"
    return text


async def sleep_picture(request, device: dict, settings, now_utc: datetime, battery: int | None,
                        *, preview: bool = False) -> dict:
    """{etag, bits | png, count, changeAt}. The ETag covers the data (and battery in 10 % steps),
    not the clock, so an unchanged screen costs the reader no redraw."""
    from .feed import build_feed

    prefs = device.get("settings") or {}
    if design := custom_widgets(device):
        now = now_utc.astimezone(ZoneInfo(prefs.get("timezone") or settings.default_timezone))
        data = await widgets.load(request, device["ownerSub"], design, now)
        rotation = sleep_rotation(device)
        img = widgets.compose(design, data, rotation)
        ImageDraw.Draw(img).rectangle((0, HEIGHT - FOOT_H, WIDTH, HEIGHT - FOOT_H), fill=0)
        bits = to_bits(img)
        out = {"etag": "w" + hashlib.sha256(bits).hexdigest()[:24], "count": len(design), "changeAt": data.change_at, "rotation": rotation}
        if preview:
            return {**out, "png": png_url(widgets.turn(reader_footer(img, (device.get("lastSync") or {}).get("via") or "bluetooth", battery), rotation))}
        return {**out, "bits": bits}
    idx = sleep_screen_indexes(device)
    blocks: list[dict] = []
    if idx:
        chosen = [prefs["screens"][i] for i in idx]
        feed = await build_feed(request, {**device, "settings": {**prefs, "screens": chosen}}, settings, now_utc, for_sleep=True)
        # The status screen's clock would change the picture every minute; the footer
        # already says when it was drawn.
        blocks = [{**b, "lines": b["lines"][1:]} if b.get("type") == "status" else b for b in feed["screens"]]
    tz = ZoneInfo(prefs.get("timezone") or settings.default_timezone)
    now = now_utc.astimezone(tz)
    changes = [c for b in blocks if b.get("agenda") and (c := agenda.next_change(b["agenda"]["items"], now))]
    blocks = [agenda.agenda_block(b, now) if b.get("agenda") else b for b in blocks]
    # Today's habits (reading from the reader itself, the rest from MyLife) on top.
    try:
        from .presets import Ctx
        from .reading import today_rows
        rows = await today_rows(Ctx(request, device["ownerSub"], now))
        if rows:
            blocks = [habits.habits_block(rows, now.date())] + blocks[: MAX_BLOCKS - 1]
    except Exception:  # the sleep picture must never fail because of habits
        import logging
        logging.getLogger(__name__).exception("Habits for the sleep picture failed")
    etag = content_key(blocks) + (f"-b{battery // 10}" if battery is not None else "")

    state = device.get("sleepState") or {}
    changed_at = state.get("changedAt") if state.get("etag") == etag and not preview else now_utc
    if not preview and state.get("etag") != etag:
        await request.app.state.db.devices.update_one({"_id": device["_id"]}, {"$set": {"sleepState": {"etag": etag, "changedAt": now_utc}}})
    img = render(blocks, footer_text(changed_at.astimezone(tz), battery))
    out: dict = {"etag": etag, "count": len(idx), "changeAt": min(changes, default=None)}
    if preview:
        via = (device.get("lastSync") or {}).get("via") or "bluetooth"
        out["png"] = png_url(reader_footer(img, via, battery))
    else:
        out["bits"] = to_bits(img)
    return out
