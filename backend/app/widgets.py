"""The person's own sleep screen: widgets placed on a grid with the web's designer.

The panel is 24 × 38 cells of 20 px (the reader keeps the band below for its
own status). Every widget is drawn on a picture of its own size, for the
designer and for the reader alike, so what is dragged around on the web is
what the panel shows. What doesn't fit in a widget is left out.
"""

import asyncio
import calendar
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

from PIL import Image, ImageDraw
from pydantic import BaseModel, Field, model_validator

from . import agenda, charts, habits
from .compute import to_table
from .drawing import fit, font, plain, text_line

log = logging.getLogger(__name__)

CELL, COLS, ROWS = 20, 24, 38
MAX_WIDGETS = 16
MIN_W, MIN_H = 4, 2
SIZES = {"s": 14, "m": 17, "l": 22}
WEEKDAYS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]


@dataclass
class Kind:
    label: str
    title: str
    styles: dict[str, str]          # key → label; the first is the default
    size: tuple[int, int]           # cells, when added
    app: str = ""                   # needs this connection (see presets.APPS)
    preset: str = ""                # its data: a preset, asked for with these options
    options: dict[str, int] = field(default_factory=dict)
    sizes: dict[str, tuple[int, int]] = field(default_factory=dict)  # by style, when they need another


KINDS: dict[str, Kind] = {
    "habits": Kind("Hábitos", "Hábitos de hoy", {"rings": "Anillos", "bars": "Barras", "lines": "Barras en una línea", "week": "Semana", "tracker": "Tracker de 30 días"}, (24, 7)),
    "agenda": Kind("Agenda", "Agenda", {"full": "Completa", "next": "Ahora y sigue", "strip": "Cinta de horas", "list": "Lista"}, (24, 12), "negentropix", "negentropix.agenda"),
    "tickets": Kind("Tickets", "Tickets abiertos", {"list": "Lista", "number": "Número"}, (12, 9), "negentropix", "negentropix.tickets", {"limit": 10}),
    "tasks": Kind("Mis tareas", "Mis tareas", {"list": "Lista", "number": "Número"}, (12, 9), "negentropix", "negentropix.tasks", {"limit": 15}),
    "money": Kind("Gastos del mes", "Gastos del mes", {"list": "Por categoría", "number": "Número"}, (12, 9), "mylife", "life.money", {"top": 10}),
    "balances": Kind("Saldos", "Saldos", {"list": "Lista"}, (12, 7), "mylife", "life.balances"),
    "recent": Kind("Últimos movimientos", "Últimos movimientos", {"list": "Lista"}, (12, 9), "mylife", "life.recent", {"limit": 10}),
    "debts": Kind("Deudas", "Deudas", {"list": "Lista"}, (12, 7), "mylife", "life.debts", {"top": 10}),
    "reading": Kind("Lectura", "Lectura", {"number": "Número", "ring": "Anillo", "bar": "Barra"}, (8, 6)),
    "date": Kind("Fecha", "Fecha", {"big": "Grande", "line": "Una línea", "month": "Mes"}, (8, 6)),
    "text": Kind("Texto", "Nota", {"list": "Texto"}, (12, 5)),
    "data": Kind("Tus datos", "Dato", charts.STYLES, (12, 7), sizes=charts.SIZES),
}


# How the reader is held: degrees it is turned clockwise from upright. The panel itself
# never changes (480×800); the design is drawn as it will be read and turned to fit it.
Rotation = Literal[0, 90, 180, 270]
OUTSIDE = "Un widget se sale de la pantalla"


def grid(rotation: int) -> tuple[int, int]:
    """(columns, rows) as the person sees them."""
    return (ROWS, COLS) if rotation in (90, 270) else (COLS, ROWS)


def _inside(w: "Widget", rotation: int) -> bool:
    cols, rows = grid(rotation)
    return w.x + w.w <= cols and w.y + w.h <= rows


def check_fit(ws: list["Widget"], rotation: int) -> None:
    if not all(_inside(w, rotation) for w in ws):
        raise ValueError(OUTSIDE)


class Widget(BaseModel):
    id: str = Field(min_length=1, max_length=24, pattern=r"^[A-Za-z0-9_-]+$")
    type: str = Field(max_length=20)
    style: str = Field(default="", max_length=20)
    x: int = Field(ge=0, lt=ROWS)  # which side is the long one depends on the design: see check_fit
    y: int = Field(ge=0, lt=ROWS)
    w: int = Field(ge=MIN_W, le=ROWS)
    h: int = Field(ge=MIN_H, le=ROWS)
    size: Literal["s", "m", "l"] = "m"
    frame: Literal["none", "box", "dark"] = "none"
    header: bool = True
    title: str | None = Field(default=None, max_length=60)
    body: str | None = Field(default=None, max_length=2000)
    sourceId: str | None = Field(default=None, max_length=40)
    days: int = Field(default=1, ge=1, le=3)                        # agenda
    pick: list[str] | None = Field(default=None, max_length=20)     # habits: only these names

    # data: which fields to draw (charts.py picks some when these are missing)
    labelField: str | None = Field(default=None, max_length=130)
    valueField: str | None = Field(default=None, max_length=130)
    goalField: str | None = Field(default=None, max_length=130)
    goal: float | None = Field(default=None, gt=0, le=1e15)
    how: Literal["sum", "avg", "max", "min", "first", "last", "count"] | None = None
    columns: list[str] | None = Field(default=None, max_length=8)

    @model_validator(mode="after")
    def tidy(self) -> "Widget":
        if self.type not in KINDS:
            raise ValueError(f"unknown widget {self.type}")
        if not any(_inside(self, r) for r in (0, 90)):
            raise ValueError(OUTSIDE)
        styles = KINDS[self.type].styles
        if self.style not in styles:
            self.style = next(iter(styles))
        return self


def _w(id: str, type: str, style: str, x: int, y: int, w: int, h: int, **more) -> dict:
    return Widget(id=id, type=type, style=style, x=x, y=y, w=w, h=h, **more).model_dump(exclude_none=True)


TEMPLATES = [
    {"name": "Equilibrado", "widgets": [
        _w("t1", "date", "line", 0, 0, 24, 2, size="l", header=False),
        _w("t2", "agenda", "full", 0, 2, 24, 16),
        _w("t3", "habits", "rings", 0, 18, 24, 7),
        _w("t4", "habits", "tracker", 0, 25, 24, 7, size="s", header=False),
        _w("t5", "tasks", "list", 0, 32, 24, 6, size="s")]},
    {"name": "Agenda grande", "widgets": [
        _w("t1", "agenda", "full", 0, 0, 24, 25, size="l"),
        _w("t2", "habits", "lines", 0, 25, 24, 13)]},
    {"name": "Panel", "widgets": [
        _w("t1", "date", "big", 0, 0, 8, 7, frame="dark", header=False),
        _w("t2", "agenda", "next", 8, 0, 16, 7, header=False),
        _w("t3", "agenda", "strip", 0, 7, 24, 3, header=False),
        _w("t4", "habits", "rings", 0, 10, 24, 6, header=False),
        _w("t5", "tickets", "number", 0, 16, 8, 6, frame="box", header=False),
        _w("t6", "tasks", "number", 8, 16, 8, 6, frame="box", header=False),
        _w("t7", "reading", "number", 16, 16, 8, 6, frame="box", header=False),
        _w("t8", "tickets", "list", 0, 22, 12, 16, size="s"),
        _w("t9", "money", "list", 12, 22, 12, 16, size="s")]},
    {"name": "Hábitos", "widgets": [
        _w("t1", "habits", "bars", 0, 0, 24, 18),
        _w("t2", "habits", "tracker", 0, 18, 24, 9, header=False),
        _w("t3", "agenda", "next", 0, 27, 24, 11)]},
    {"name": "Horizontal", "rotation": 270, "widgets": [
        _w("t1", "date", "line", 0, 0, 20, 2, size="l", header=False),
        _w("t2", "agenda", "full", 0, 2, 20, 22),
        _w("t3", "habits", "rings", 20, 0, 18, 8),
        _w("t4", "tasks", "list", 20, 8, 18, 8, size="s"),
        _w("t5", "tickets", "list", 20, 16, 18, 8, size="s")]},
    {"name": "Tablero horizontal", "rotation": 270, "widgets": [
        _w("t1", "date", "big", 0, 0, 8, 7, frame="dark", header=False),
        _w("t2", "agenda", "next", 8, 0, 18, 7, header=False),
        _w("t3", "tickets", "number", 26, 0, 6, 7, frame="box", header=False, size="s"),
        _w("t4", "tasks", "number", 32, 0, 6, 7, frame="box", header=False, size="s"),
        _w("t5", "agenda", "strip", 0, 7, 38, 3, header=False),
        _w("t6", "habits", "bars", 0, 10, 19, 14, size="s"),
        _w("t7", "tickets", "list", 19, 10, 19, 14, size="s")]},
]


# --- data ------------------------------------------------------------------------------

@dataclass
class Data:
    now: datetime
    presets: dict[tuple[str, int], dict] = field(default_factory=dict)
    habits: list[dict] = field(default_factory=list)
    reading: dict | None = None
    sources: dict[str, dict] = field(default_factory=dict)
    change_at: datetime | None = None


def _days(w: dict) -> int:
    return w.get("days", 1) if w["type"] == "agenda" else 0


async def load(request, owner: str, ws: list[dict], now: datetime) -> Data:
    """Everything the widgets need, each thing asked for once. A failure shows in its widget only."""
    from .feed import source_data
    from .presets import Ctx, preset_screen
    from .reading import READING_TEMPLATE, _mylife_habits, today_rows

    ctx, out, types = Ctx(request, owner, now), Data(now), {w["type"] for w in ws}
    keys = list({(w["type"], _days(w)) for w in ws if KINDS[w["type"]].preset})
    screens = await asyncio.gather(*(
        preset_screen(ctx, {"type": KINDS[t].preset, "options": {**KINDS[t].options, **({"days": n} if n else {})}}) for t, n in keys))
    out.presets = dict(zip(keys, screens))
    if types & {"habits", "reading"}:
        try:
            out.habits = await today_rows(ctx)
            # The reading habit, when there is one, is always the first row.
            if out.habits and (out.habits[0]["unit"] == "min" and "reading" in types):
                known = await _mylife_habits(ctx)
                own = next((h.get("name") for h in known if h.get("templateId") == READING_TEMPLATE), None)
                if own in (None, out.habits[0]["name"]):
                    out.reading = out.habits[0]
        except Exception:
            log.exception("Habits for the widgets failed")
    ids = list({w["sourceId"] for w in ws if w["type"] == "data" and w.get("sourceId")})
    if ids:
        found = await request.app.state.db.sources.find({"_id": {"$in": ids}, "ownerSub": owner}).to_list(MAX_WIDGETS)
        out.sources = {r["id"]: r for r in await asyncio.gather(*(source_data(request, s) for s in found))}
    changes = [c for s in out.presets.values() if s.get("agenda") and (c := agenda.next_change(s["agenda"]["items"], now))]
    out.change_at = min(changes, default=None)
    return out


async def catalog(request, owner: str, now: datetime) -> list[dict]:
    from .presets import APPS, Ctx
    ctx = Ctx(request, owner, now)
    connected = {a: await ctx.connection(a) is not None for a in APPS}
    return [{"type": t, "label": k.label, "title": k.title, "w": k.size[0], "h": k.size[1],
             "styles": [{"key": s, "label": n, **({"w": k.sizes[s][0], "h": k.sizes[s][1]} if s in k.sizes else {})} for s, n in k.styles.items()],
             "missing": APPS[k.app]["name"] if k.app and not connected[k.app] else None} for t, k in KINDS.items()]


# --- drawing ---------------------------------------------------------------------------

_TURN = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}  # Pillow turns the other way


def turn(img: Image.Image, rotation: int) -> Image.Image:
    """Turned clockwise: the panel as the person sees it, holding the reader that way."""
    return img.transpose(_TURN[rotation]) if rotation else img


def compose(ws: list[dict], data: Data, rotation: int = 0) -> Image.Image:
    """The whole panel, always 480×800. Its foot is left for the reader's own status band."""
    cols, rows = grid(rotation)
    img = Image.new("L", (cols * CELL, rows * CELL), 255)
    for w in ws:
        img.paste(draw_safely(w, data), (w["x"] * CELL, w["y"] * CELL))
    panel = Image.new("L", (COLS * CELL, 800), 255)
    panel.paste(turn(img, -rotation % 360), (0, 0))
    return panel


def draw_safely(w: dict, data: Data) -> Image.Image:
    """One widget that can't be drawn must never take the whole screen with it."""
    try:
        return draw_widget(w, data)
    except Exception:
        log.exception("Widget %s/%s failed", w.get("type"), w.get("style"))
        img = Image.new("L", (w["w"] * CELL, w["h"] * CELL), 255)
        ImageDraw.Draw(img).text((8, 8), "No se pudo dibujar", font=font(14), fill=0)
        return img


def _title(w: dict, data: Data) -> str:
    """A data widget is called like its data."""
    known = data.sources.get(w.get("sourceId")) if w["type"] == "data" else None
    return known["name"] if known else KINDS[w["type"]].title


def draw_widget(w: dict, data: Data) -> Image.Image:
    W, H = w["w"] * CELL, w["h"] * CELL
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)
    frame = w.get("frame", "none")
    pad = 10 if frame == "none" else 14
    x0, x1, y, end = pad, W - pad, 6 if frame == "none" else 11, H - (4 if frame == "none" else 9)
    body_f = font(SIZES[w.get("size", "m")])
    if w.get("header", True):
        f = font(body_f.size + 3, True)
        d.text((x0, y), fit(d, w.get("title") or _title(w, data), f, x1 - x0), font=f, fill=0)
        y += f.size + 6
        d.rectangle((x0, y, x1, y + 1), fill=0)
        y += 7
    if end - y >= 12:  # else the title alone fills it
        DRAW[w["type"]](d, w, data, (x0, x1, y, end), body_f)
    if frame == "dark":
        img = img.point(lambda v: 255 - v)
        # Rounded, with paper at the corners.
        mask = Image.new("L", (W, H), 0)
        ImageDraw.Draw(mask).rounded_rectangle((3, 3, W - 4, H - 4), 10, fill=255)
        img = Image.composite(img, Image.new("L", (W, H), 255), mask)
    elif frame == "box":
        d.rounded_rectangle((3, 3, W - 4, H - 4), 10, outline=0, width=2)
    return img


def _lines(d, box, lines: list[str], f) -> None:
    x0, x1, y, end = box
    for ln in lines:
        step = f.size + 6 if ln.strip() else f.size // 2
        if y + step > end + 3:
            break
        if ln.strip():
            text_line(d, x0, x1, y, ln, f)
        y += step


def _grow(d, text: str, width: int, height: int, bold: bool = True, most: int = 96):
    """The biggest font this text fits with."""
    size = max(min(int(height), most), 12)
    while size > 12 and d.textlength(text, font=font(size, bold)) > width:
        size -= 2
    return font(size, bold)


def _stat(d, box, value: str, label: str, note: str, f) -> None:
    x0, x1, y, end = box
    under = [t for t in (label, note) if t]
    room = end - y
    while under and room - len(under) * (f.size + 4) < 24:
        under.pop()
    big = _grow(d, value, x1 - x0, room - len(under) * (f.size + 4) - 6)
    block = big.size + 6 + len(under) * (f.size + 4)
    y += max((room - block) // 2, 0)
    cx = (x0 + x1) / 2
    d.text((cx, y), value, font=big, fill=0, anchor="ma")
    y += big.size + 6
    for t in under:
        small = f.size  # a smaller label beats a cut one
        while small > 12 and d.textlength(t, font=font(small)) > x1 - x0:
            small -= 1
        d.text((cx, y), fit(d, t, font(small), x1 - x0), font=font(small), fill=0, anchor="ma")
        y += f.size + 4


def _ring(d, cx: float, cy: float, r: float, pct: int, done: bool, f, text: str | None = None) -> None:
    r = max(r, 5)
    thick = min(max(int(r * 0.24), 4), int(r) - 1)
    box = (cx - r, cy - r, cx + r, cy + r)
    if done:
        d.ellipse(box, fill=0)
        k = r * 0.42
        d.line([(cx - k, cy + k * 0.1), (cx - k * 0.2, cy + k * 0.8), (cx + k, cy - k * 0.7)], fill=255, width=max(int(r * 0.17), 3), joint="curve")
        return
    d.ellipse(box, outline=0, width=1)
    d.ellipse((cx - r + thick, cy - r + thick, cx + r - thick, cy + r - thick), outline=0, width=1)
    if pct > 0:
        d.arc(box, -90, -90 + 360 * min(pct, 100) / 100, fill=0, width=thick)
    label = text or f"{pct}%"
    if d.textlength(label, font=f) <= 2 * (r - thick) - 2:
        d.text((cx, cy), label, font=f, fill=0, anchor="mm")


def _habits(d, w, data: Data, box, f) -> None:
    x0, x1, y, end = box
    pick = w.get("pick")
    rows = [r for r in data.habits if not pick or r["name"] in pick]
    if not rows:
        return _lines(d, box, ["Sin hábitos para hoy."], f)
    today, style = data.now.date(), w["style"]
    view = habits.habits_block(rows, today)["view"]
    items = view["items"]
    if style in ("bars", "lines"):
        plain = [{**i, "cells": None} for i in items]
        # `draw` puts them on one line each when they don't fit, or here when asked to.
        room = end - y if style == "bars" else min(end - y, len(items) * habits._bar_h(f) - 1)
        habits.draw(d, {**view, "items": plain}, x0, x1, y, y + room, font, fit, f)
    elif style == "tracker":
        tracked = [i for i in items if i["cells"]]
        if not tracked:
            return _lines(d, box, ["Aún sin historial."], f)
        habits._tracker(d, tracked, today, x0, x1, y, end, font, fit, f)
    elif style == "week":
        _week(d, items, today, box, f)
    else:
        _rings(d, items, box, f)


def _two_lines(d, text: str, f, width: int) -> list[str]:
    first, *rest = plain(text).split() or [""]
    while rest and d.textlength(f"{first} {rest[0]}", font=f) <= width:
        first += " " + rest.pop(0)
    return [first, " ".join(rest)] if rest else [first]


def _rings(d, items: list[dict], box, f) -> None:
    x0, x1, y, end = box
    W, H, n = x1 - x0, end - y, len(items)
    # Long names go on two smaller lines when the rings share one row.
    two = any(d.textlength(plain(i["name"]), font=f) > W / n - 6 for i in items)
    if two:
        f = font(max(f.size - 3, 12))
    name_h = (2 if two else 1) * (f.size + 1) + 2
    # The split in rows and columns that makes the biggest rings.
    best = max(((min(W / c - 10, H / -(-n // c) - name_h - 6), c) for c in range(1, n + 1)), key=lambda t: t[0])
    dia, cols = min(best[0], 96), best[1]
    if dia < 22:  # too tight for names under them
        name_h, dia = 0, max(min(W / n - 6, H - 4, 60), 10)
        cols = n
    rows = -(-n // cols)
    cw, ch = W / cols, min(dia + name_h + 8, H / rows)
    for k, i in enumerate(items):
        cx, top = x0 + cw * (k % cols + 0.5), y + ch * (k // cols) + 2
        _ring(d, cx, top + dia / 2, dia / 2, i["pct"], i["done"], font(max(int(dia * 0.24), 11), True))
        if name_h:
            for j, part in enumerate(_two_lines(d, i["name"], f, int(cw - 4)) if two else [i["name"]]):
                d.text((cx, top + dia + 2 + j * (f.size + 1)), fit(d, part, f, int(cw - 4)), font=f, fill=0, anchor="ma")


def _week(d, items: list[dict], today, box, f) -> None:
    x0, x1, y, end = box
    pitch = min(f.size + 9, (x1 - x0) * 0.6 / 7)
    r, left, head = max(pitch / 2 - 2, 2), x1 - 7 * pitch, font(13)
    for c in range(7):
        day = today - timedelta(days=6 - c)
        d.text((left + pitch * (c + 0.5), y), "LMXJVSD"[day.weekday()], font=head if c < 6 else font(13, True), fill=0, anchor="ma")
    y += 18
    step = max(f.size + 7, pitch)
    for i in items:
        if y + step > end + 3:
            break
        cy = y + step / 2
        d.text((x0, cy), fit(d, i["name"], f, int(left - x0 - 8)), font=f, fill=0, anchor="lm")
        cells = (i["cells"] or [None] * 6 + [1.0 if i["done"] else i["pct"] / 100])[-7:]
        for c, v in enumerate(cells):
            cx = left + pitch * (c + 0.5)
            if v is None:
                d.point((cx, cy), fill=0)
                continue
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=0 if v == 1.0 else 255, outline=0)
            if 0 < v < 1:
                d.pieslice((cx - r, cy - r, cx + r, cy + r), -90, -90 + 360 * v, fill=0)
        y += step


def _reading(d, w, data: Data, box, f) -> None:
    x0, x1, y, end = box
    r = data.reading
    if r is None:
        return _lines(d, box, ["Sin lecturas aún."], f)
    of = f"de {habits._fmt(r['target'])} min"
    streak = f"racha {r['streak']} días" if r.get("streak", 0) > 1 else ""
    if w["style"] == "ring":
        rad = min(x1 - x0, end - y) / 2 - 1
        value = f"{habits._fmt(r['value'])}′"
        _ring(d, (x0 + x1) / 2, (y + end) / 2, rad, r["pct"], r["done"], font(max(int(rad * 0.55), 12), True), value)
    elif w["style"] == "bar":
        value = f"{habits._fmt(r['value'])}/{habits._fmt(r['target'])} min"
        text_line(d, x0, x1, y, f"{streak or 'Hoy'}  {value}", f)
        habits._bar(d, x0, x1, y + f.size + 7, 11, r["pct"])
    else:
        _stat(d, box, habits._fmt(r["value"]), f"{of} leídos", streak, f)


def _agenda(d, w, data: Data, box, f) -> None:
    x0, x1, y, end = box
    s = data.presets[("agenda", _days(w))]
    if not s.get("agenda"):  # it couldn't be fetched
        return _lines(d, box, s["lines"], f)
    block = agenda.agenda_block(s, data.now)
    view, style = block["view"], w["style"]
    if style == "strip":
        if not view["strip"]:
            return _lines(d, box, ["Nada en las próximas 6 horas."], f)
        return agenda._draw_strip(d, view["strip"], x0, x1, y + max((end - y - agenda.STRIP_H) // 2, 0), font)
    if style == "list":
        return _lines(d, box, [ln for ln in block["lines"] if not ln.startswith("cinta ")], f)
    if style == "next":
        view = {**view, "strip": None, "rows": [] if view["cards"] else view["rows"]}
    agenda.draw(d, view, x0, x1, y, end, font, fit, f)


def _preset(d, w, data: Data, box, f) -> None:
    s = data.presets[(w["type"], 0)]
    if w["style"] == "number" and s.get("stat"):
        st = s["stat"]
        return _stat(d, box, st["value"], st["label"], st["note"], f)
    _lines(d, box, s["lines"], f)


def _date(d, w, data: Data, box, f) -> None:
    x0, x1, y, end = box
    day = data.now.date()
    weekday, month = WEEKDAYS[day.weekday()], MONTHS[day.month - 1]
    if w["style"] == "line":
        text = f"{weekday} {day.day} de {month}"
        d.text((x0, (y + end) / 2), fit(d, text, font(f.size, True), x1 - x0), font=font(f.size, True), fill=0, anchor="lm")
    elif w["style"] == "month":
        weeks = calendar.Calendar().monthdayscalendar(day.year, day.month)
        cw, ch = (x1 - x0) / 7, (end - y) / (len(weeks) + 1)
        tf = font(max(min(int(min(cw * 0.62, ch * 0.8)), 24), 9))
        for c, name in enumerate("LMXJVSD"):
            d.text((x0 + cw * (c + 0.5), y + ch / 2), name, font=font(tf.size, True), fill=0, anchor="mm")
        for r, week in enumerate(weeks, 1):
            for c, n in enumerate(week):
                if not n:
                    continue
                cx, cy = x0 + cw * (c + 0.5), y + ch * (r + 0.5)
                if n == day.day:
                    k = min(cw, ch) / 2
                    d.ellipse((cx - k, cy - k, cx + k, cy + k), fill=0)
                d.text((cx, cy), str(n), font=tf, fill=255 if n == day.day else 0, anchor="mm")
    else:
        _stat(d, box, str(day.day), weekday, month, f)


def _text(d, w, data: Data, box, f) -> None:
    """Free text, wrapped to the widget's width."""
    out = []
    for raw in (w.get("body") or "Escribe algo en el panel de la derecha.").splitlines():
        line = ""
        for word in raw.split():
            if line and d.textlength(f"{line} {word}", font=f) > box[1] - box[0]:
                out.append(line)
                line = word
            else:
                line = f"{line} {word}".strip()
        out.append(line)
    _lines(d, box, out, f)


def _data(d, w, data: Data, box, f) -> None:
    from .feed import data_screen
    if not w.get("sourceId"):
        return _lines(d, box, ["Elige qué dato mostrar."], f)
    result = data.sources.get(w["sourceId"])
    if not result or not result["ok"] or (w["style"] == "list" and not result.get("fields")):
        return _lines(d, box, data_screen({}, result)["lines"], f)
    try:
        charts.draw(d, w, to_table(result["data"], result.get("fields")), data.now, box, f)
    except charts.Say as why:
        _text(d, {"body": str(why)}, data, box, f)


DRAW = {t: _preset for t in KINDS} | {
    "habits": _habits, "agenda": _agenda, "reading": _reading, "date": _date, "text": _text, "data": _data}
