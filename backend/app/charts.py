"""A data item drawn as a number, bars, a line… for the 1-bit panel: no greys, so
what tells things apart is position, length, texture and the words beside them."""

import math
from datetime import datetime

from PIL import Image, ImageDraw

from . import habits
from .compute import DATES, NUMERIC, Table, day, num
from .drawing import fit, font

STYLES = {"list": "Lista", "table": "Tabla", "number": "Número", "progress": "Barras de progreso", "ring": "Anillo",
          "bars": "Barras", "columns": "Columnas", "line": "Línea", "donut": "Dona"}
SIZES = {"list": (12, 7), "table": (24, 10), "number": (8, 6), "progress": (12, 8), "ring": (7, 7),
         "bars": (24, 9), "columns": (24, 11), "line": (24, 10), "donut": (24, 9)}
HOWS = {"sum": "Suma", "avg": "Promedio", "max": "Máximo", "min": "Mínimo", "first": "Primero", "last": "Último", "count": "Cuántos"}


class Say(Exception):
    """Why there is nothing to draw, for the person."""


def say(value: object, kind: str, now: datetime) -> str:
    from .feed import format_value
    return format_value(value, kind, now)


def short(value: float, kind: str, now: datetime) -> str:
    """For tight places: $1,2 M, 185 k."""
    for size, unit in ((1e9, "MM"), (1e6, "M"), (1e4, "k")):
        if kind in ("number", "money") and abs(value) >= size:
            scaled = abs(value) / (1e3 if unit == "k" else size)
            text = f"{scaled:.1f}".rstrip("0").rstrip(".") if scaled < 100 else f"{scaled:.0f}"
            return f"{'-' if value < 0 else ''}{'$' if kind == 'money' else ''}{text.replace('.', ',')} {unit}"
    return say(round(value, 1), kind, now)


# --- which fields ----------------------------------------------------------------------------

def label_field(w: dict, t: Table) -> dict | None:
    return t.field(w.get("labelField")) or next((f for f in t.fields if f["type"] not in (*NUMERIC, "boolean")), None)


def value_field(w: dict, t: Table) -> dict:
    f = t.field(w.get("valueField"))
    f = f if f and f["type"] in NUMERIC else next((f for f in t.fields if f["type"] in NUMERIC), None)
    if f is None:
        raise Say("Este dato no trae números: usa Lista o Tabla.")
    return f


def goal_field(w: dict, t: Table, value: dict) -> dict | None:
    if w.get("goal"):
        return None
    f = t.field(w.get("goalField"))
    if f and f["type"] in NUMERIC:
        return f
    return next((f for f in t.fields if f is not value and f["type"] in NUMERIC and any(k in f["label"].lower() for k in ("meta", "objetivo", "límite", "tope"))), None)


def goal_of(w: dict, row: dict, field: dict | None, value: dict) -> float | None:
    if w.get("goal"):
        return w["goal"]
    if field:
        return num(row.get(field["key"]))
    return 100 if value["type"] == "percent" else None


def points(w: dict, t: Table, now: datetime) -> tuple[list[tuple[str, float, object]], str, bool]:
    """[(label, value, raw label)], the kind of number, and whether they go along time (then, oldest first)."""
    if t.record:  # several numbers of one thing: those that can share an axis
        first = value_field(w, t)
        row = t.rows[0] if t.rows else {}
        return [(f["label"], v, None) for f in t.fields if f["type"] == first["type"] and (v := num(row.get(f["key"]))) is not None], first["type"], False
    value, label = value_field(w, t), label_field(w, t)
    out = []
    for i, r in enumerate(t.rows, 1):
        v = num(r.get(value["key"]))
        if v is not None:
            raw = r.get(label["key"]) if label else i
            out.append((say(raw, label["type"], now) or "—" if label else str(i), v, raw))
    timed = bool(label and label["type"] in DATES)
    if timed:
        out = sorted((p for p in out if day(p[2], now.tzinfo)), key=lambda p: str(p[2]))
    return out, value["type"], timed


def one(w: dict, t: Table) -> tuple[float | int | None, str, str]:
    """The single number of a table: (value, kind, what it is)."""
    how = w.get("how")
    f = value_field(w, t) if how != "count" and any(x["type"] in NUMERIC for x in t.fields) else None
    # Plain numbers (a severity, a day of the month) rarely add up to anything: count, unless told to.
    if f is None or (not how and not w.get("valueField") and f["type"] == "number" and len(t.rows) > 1):
        return len(t.rows), "number", "registro" if len(t.rows) == 1 else "registros"
    values = [v for r in t.rows if (v := num(r.get(f["key"]))) is not None]
    if not values:
        return None, f["type"], f["label"]
    if len(t.rows) == 1:
        return values[0], f["type"], f["label"]
    how = how or ("avg" if f["type"] == "percent" else "sum")
    v = {"sum": sum(values), "avg": sum(values) / len(values), "max": max(values), "min": min(values), "first": values[0], "last": values[-1]}[how]
    return round(v, 2), f["type"], f["label"] if how in ("first", "last") else f"{HOWS[how].lower()} de {f['label'].lower()}"


# --- drawing ---------------------------------------------------------------------------------

def draw(d: ImageDraw.ImageDraw, w: dict, t: Table, now: datetime, box, f) -> None:
    if not t.rows:
        raise Say("Nada por ahora.")
    DRAW[w["style"]](d, w, t, now, box, f)


def _number(d, w, t, now, box, f) -> None:
    from .widgets import _stat
    v, kind, what = one(w, t)
    if v is None:
        raise Say("Sin valor por ahora.")
    text = say(v, kind, now)
    if d.textlength(text, font=font(26, True)) > box[1] - box[0]:
        text = short(v, kind, now)
    goal = w.get("goal") or None
    _stat(d, box, text, what, f"de {say(goal, kind, now)}" if goal else "", f)


def _ring(d, w, t, now, box, f) -> None:
    from .widgets import _ring as ring
    x0, x1, y, end = box
    v, kind, _ = one(w, t)
    value = value_field(w, t)
    if not w.get("how") and len(t.rows) > 1 and value["type"] == "number":
        v = sum(num(r.get(value["key"])) or 0 for r in t.rows)
    gf = goal_field(w, t, value)
    goal = goal_of(w, t.rows[0], gf, value) if len(t.rows) == 1 or not gf else sum(num(r.get(gf["key"])) or 0 for r in t.rows)
    if v is None or not goal:
        raise Say("Elige una meta para el anillo.")
    pct = max(round(v / goal * 100), 0)
    under = f"{short(v, kind, now)} de {short(goal, kind, now)}" if kind != "percent" else ""
    under = under if under and end - y > 70 and d.textlength(under, font=f) <= x1 - x0 else ""
    room = end - y - (f.size + 6 if under else 0)
    rad = min(x1 - x0, room) / 2 - 1
    # The figure stays when it's over the goal: a tick would hide by how much.
    ring(d, (x0 + x1) / 2, y + room / 2, rad, pct, False, font(max(int(rad * 0.5), 12), True))
    if under:
        d.text(((x0 + x1) / 2, end - f.size - 3), under, font=f, fill=0, anchor="ma")


def _progress(d, w, t, now, box, f) -> None:
    x0, x1, y, end = box
    value, label = value_field(w, t), label_field(w, t)
    gf = goal_field(w, t, value)
    rows = [(r, v, g) for r in t.rows if (v := num(r.get(value["key"]))) is not None and (g := goal_of(w, r, gf, value))]
    if not rows:
        raise Say("Elige una meta: un número o un campo.")
    step = f.size + 24
    fits = max((end - y + 6) // step, 1)
    shown = rows if len(rows) <= fits else rows[:fits]
    step = min((end - y + 6) // len(shown), step + 14)
    for r, v, goal in shown:
        name = say(r.get(label["key"]), label["type"], now) if label else value["label"]
        text = say(v, value["type"], now) if value["type"] == "percent" and goal == 100 else f"{short(v, value['type'], now)} / {short(goal, value['type'], now)}"
        tw = d.textlength(text, font=f)
        d.text((x1 - tw, y), text, font=f, fill=0)
        d.text((x0, y), fit(d, name, f, int(x1 - x0 - tw - 12)), font=f, fill=0)
        if y + f.size + 17 <= end + 3:
            habits._bar(d, x0, x1, y + f.size + 6, 11, min(max(v / goal * 100, 0), 100))
        y += step


def _bars(d, w, t, now, box, f) -> None:
    x0, x1, y, end = box
    ps, kind, _ = points(w, t, now)
    if not ps:
        raise Say("Sin valores por ahora.")
    step = f.size + 9
    fits = max((end - y + 4) // step, 1)
    more = len(ps) - fits + 1 if len(ps) > fits else 0
    shown = ps[: fits - 1] if more and fits > 1 else ps[:fits]
    step = min((end - y + 4) // (len(shown) + (1 if more else 0)), step + 12)
    texts = [say(v, kind, now) for _, v, _ in shown]
    if max(d.textlength(s, font=f) for s in texts) > (x1 - x0) * 0.33:
        texts = [short(v, kind, now) for _, v, _ in shown]
    vw = int(max(d.textlength(s, font=f) for s in texts))
    lw = int(min(max(d.textlength(p[0], font=f) for p in shown), (x1 - x0) * 0.36))
    a, b = x0 + lw + 10, x1 - vw - 8
    lo, hi = min(0, *(p[1] for p in ps)), max(0, *(p[1] for p in ps))
    at = lambda v: a + (v - lo) / ((hi - lo) or 1) * (b - a)  # noqa: E731
    thick = min(max(int(step * 0.5), 6), 20)
    top = y
    for (name, v, _), text in zip(shown, texts, strict=True):
        cy = y + step / 2 - 2
        d.text((x0, cy), fit(d, name, f, lw + 4), font=f, fill=0, anchor="lm")
        if b - a > 12 and v:
            p, q = sorted((at(0), at(v)))
            d.rounded_rectangle((p, cy - thick / 2, max(q, p + 2), cy + thick / 2), 4, fill=0, corners=(v < 0, v > 0, v > 0, v < 0))
        d.text((x1, cy), text, font=f, fill=0, anchor="rm")
        y += step
    d.line((at(0), top, at(0), y - 5), fill=0, width=1)
    if more and fits > 1:
        d.text((x0, y + step / 2 - 2), f"y {len(ps) - len(shown)} más", font=font(max(f.size - 2, 12)), fill=0, anchor="lm")


def _ticks(d, xs: list[float], names: list[str], y: float, f, x0: float, x1: float) -> None:
    """Names under an axis; when they don't all fit, evenly fewer, always with the last."""
    widest = max(d.textlength(n, font=f) for n in names) + 10
    gap = (xs[-1] - xs[0]) / (len(xs) - 1) if len(xs) > 1 else widest
    every = max(math.ceil(widest / max(gap, 1)), 1)
    for i in range(len(xs) - 1, -1, -every):
        text = fit(d, names[i], f, int(x1 - x0))
        half = d.textlength(text, font=f) / 2
        cx = min(max(xs[i], x0 + half), x1 - half)
        d.text((cx, y), text, font=f, fill=0, anchor="ma")


def _columns(d, w, t, now, box, f) -> None:
    x0, x1, y, end = box
    ps, kind, timed = points(w, t, now)
    if not ps:
        raise Say("Sin valores por ahora.")
    sf = font(max(f.size - 3, 12))
    fits = max((x1 - x0) // 9, 1)
    ps = ps[-fits:] if timed else ps[:fits]
    pitch = min((x1 - x0) / len(ps), 90)
    left = x0 + ((x1 - x0) - pitch * len(ps)) / 2
    wide = max(min(pitch - 3, pitch * 0.72, 46), 3)
    texts = [short(v, kind, now) for _, v, _ in ps]
    top, base = y + sf.size + 5, end - sf.size - 6
    lo, hi = min(0, *(p[1] for p in ps)), max(0, *(p[1] for p in ps))
    if lo < 0:
        base -= sf.size + 3
    at = lambda v: base - (v - lo) / ((hi - lo) or 1) * (base - top)  # noqa: E731
    xs = [left + pitch * (i + 0.5) for i in range(len(ps))]
    all_fit = max(d.textlength(s, font=sf) for s in texts) <= pitch - 4
    peak = max(range(len(ps)), key=lambda i: abs(ps[i][1]))
    for i, (cx, (_, v, _)) in enumerate(zip(xs, ps, strict=True)):
        p, q = sorted((at(0), at(v)))
        if v:
            d.rounded_rectangle((cx - wide / 2, min(p, q - 2), cx + wide / 2, q), min(4, wide / 2 - 1), fill=0, corners=(v > 0, v > 0, v < 0, v < 0))
        if all_fit or i == peak:
            half = d.textlength(texts[i], font=sf) / 2
            tx = min(max(cx, x0 + half), x1 - half)
            d.text((tx, p - sf.size - 4 if v >= 0 else q + 2), texts[i], font=sf, fill=0, anchor="ma")
    d.line((x0, at(0), x1, at(0)), fill=0, width=1)
    names = [p[0] for p in ps]
    if not timed and pitch >= 26:  # categories: each one keeps its name, even if cut
        names = [fit(d, n, sf, int(pitch - 5)) for n in names]
        for cx, name in zip(xs, names, strict=True):
            d.text((cx, end - sf.size - 2), name, font=sf, fill=0, anchor="ma")
    else:
        _ticks(d, xs, names, end - sf.size - 2, sf, x0, x1)


def _line(d, w, t, now, box, f) -> None:
    x0, x1, y, end = box
    ps, kind, timed = points(w, t, now)
    if len(ps) < 2:
        raise Say("Una línea necesita al menos dos valores.")
    sf = font(max(f.size - 3, 12))
    lo, hi = min(p[1] for p in ps), max(p[1] for p in ps)
    if kind == "percent" or 0 < lo <= hi * 0.5:
        lo = 0  # far from flat: from zero, so its height means something
    names = [short(lo, kind, now), short(hi, kind, now)]
    last = short(ps[-1][1], kind, now)
    a = x0 + max(d.textlength(n, font=sf) for n in names) + 8
    b = x1 - d.textlength(last, font=font(f.size, True)) - 12
    top, base = y + sf.size / 2 + 1, end - sf.size - 8
    if b - a < 40 or base - top < 20:
        raise Say("Agranda el widget para ver la línea.")
    at = lambda v: base - (v - lo) / ((hi - lo) or 1) * (base - top)  # noqa: E731
    if timed:
        days = [day(p[2], now.tzinfo).toordinal() for p in ps]
        if len(set(days)) < len(days):  # several in one day: by order
            days = list(range(len(ps)))
    else:
        days = list(range(len(ps)))
    xs = [a + (n - days[0]) / (days[-1] - days[0]) * (b - a) for n in days]
    for v, name in ((lo, names[0]), (hi, names[1]))[: 2 if hi > lo else 1]:
        d.text((a - 8, at(v)), name, font=sf, fill=0, anchor="rm")
        for x in range(int(a), int(b), 5):  # a light guide
            d.point((x, at(v)), fill=0)
    pts = [(x, at(p[1])) for x, p in zip(xs, ps, strict=True)]
    d.line(pts, fill=0, width=3, joint="curve")
    if min(q - p for p, q in zip(xs, xs[1:], strict=False)) >= 14:
        for x, cy in pts[:-1]:
            d.ellipse((x - 3, cy - 3, x + 3, cy + 3), fill=255, outline=0, width=2)
    x, cy = pts[-1]
    d.ellipse((x - 5, cy - 5, x + 5, cy + 5), fill=0, outline=255, width=1)
    d.text((x + 10, cy), last, font=font(f.size, True), fill=0, anchor="lm")
    _ticks(d, xs, [p[0] for p in ps], end - sf.size - 2, sf, x0, x1)


def _texture(k: int, size: tuple[int, int]) -> Image.Image:
    """Five fills that stay apart in pure black and white."""
    img = Image.new("L", size, 0 if k == 0 else 255)
    d = ImageDraw.Draw(img)
    W, H = size
    if k == 1:
        for x in range(-H, W, 7):
            d.line((x, H, x + H, 0), fill=0, width=2)
    elif k == 2:
        for i, y in enumerate(range(2, H, 5)):
            for x in range(2 + (i % 2) * 3, W, 6):
                d.rectangle((x, y, x + 1, y + 1), fill=0)
    elif k == 4:
        for y in range(1, H, 5):
            d.line((0, y, W, y), fill=0, width=2)
    return img  # 3 is plain paper


def _fill(d, k: int, mask: Image.Image, at: tuple[int, int]) -> None:
    d._image.paste(_texture(k, mask.size), at, mask)


def _donut(d, w, t, now, box, f) -> None:
    x0, x1, y, end = box
    ps, kind, _ = points(w, t, now)
    ps = [p for p in ps if p[1]]
    if not ps:
        raise Say("Sin valores por ahora.")
    if len({p[1] > 0 for p in ps}) > 1:
        raise Say("Una dona no puede mezclar positivos y negativos: usa Barras.")
    parts = sorted(((n, abs(v)) for n, v, _ in ps), key=lambda p: -p[1])
    if len(parts) > 5:
        parts = [*parts[:4], ("Otros", sum(v for _, v in parts[4:]))]
    total, W, H = sum(v for _, v in parts), x1 - x0, end - y
    step = f.size + 7
    side = W >= H * 1.25  # the names beside it, or under it
    dia = int(min(H, W * 0.42)) if side else int(min(W, H - len(parts) * step - 6))
    if dia < 40:
        raise Say("Agranda el widget para ver la dona.")
    ox, oy = (x0, y + (H - dia) // 2) if side else (int((x0 + x1 - dia) / 2), y)
    big = 3
    start = -90.0
    for k, (_, v) in enumerate(parts):
        sweep = 360 * v / total
        for grow, fill in ((0, None), (2, k)):  # the outline, then the texture inside it
            mask = Image.new("L", (dia * big, dia * big), 0)
            m = ImageDraw.Draw(mask)
            hole = dia * 0.29
            pad = math.degrees((1.5 + grow) / (dia * 0.4)) if len(parts) > 1 else 0
            if sweep > 2 * pad:
                m.pieslice((grow * big, grow * big, (dia - grow) * big - 1, (dia - grow) * big - 1), start + pad, start + sweep - pad, fill=255)
            c = dia * big / 2
            r = (hole + grow) * big
            m.ellipse((c - r, c - r, c + r, c + r), fill=0)
            mask = mask.resize((dia, dia), Image.Resampling.LANCZOS).point(lambda p: 255 if p > 127 else 0)
            if fill is None:
                d._image.paste(0, (ox, oy), mask)
            else:
                _fill(d, fill, mask, (ox, oy))
        start += sweep
    whole = short(total, kind, now)
    cf = font(max(int(dia * 0.13), 12), True)
    if kind != "percent" and d.textlength(whole, font=cf) < dia * 0.54:
        d.text((ox + dia / 2, oy + dia / 2), whole, font=cf, fill=0, anchor="mm")
    lx = x0 + dia + 18 if side else x0
    ly = y + max((H - len(parts) * step) // 2, 0) if side else y + dia + 8
    for k, (name, v) in enumerate(parts):
        if ly + f.size > end + 3:
            break
        s = f.size - 2
        d.rectangle((lx, ly + 1, lx + s, ly + 1 + s), fill=0)
        if k:
            _fill(d, k, Image.new("L", (s - 3, s - 3), 255), (int(lx) + 2, int(ly) + 3))
        text = f"{v / total * 100:.0f} %"
        tw = d.textlength(text, font=f)
        d.text((x1 - tw, ly), text, font=f, fill=0)
        d.text((lx + s + 8, ly), fit(d, name, f, int(x1 - tw - 10 - lx - s - 8)), font=f, fill=0)
        ly += step


def columns_of(w: dict, t: Table) -> list[dict]:
    chosen = [f for k in w.get("columns") or [] if (f := t.field(k))]
    return chosen or t.fields


def _table(d, w, t, now, box, f) -> None:
    x0, x1, y, end = box
    fields, W, gap = columns_of(w, t)[:8], x1 - x0, 14
    bold = font(max(f.size - 2, 12), True)
    rows = [[say(r.get(c["key"]), c["type"], now) or "—" for c in fields] for r in t.rows[: (end - y) // (f.size + 7) + 1]]
    want = [max([d.textlength(c["label"], font=bold), *(d.textlength(r[i], font=f) for r in rows)]) for i, c in enumerate(fields)]
    # Numbers keep their width; words share what's left. The last columns go if there is no room.
    least = 60 if w.get("columns") else 150  # chosen by hand, they are squeezed before being dropped
    while len(fields) > 1:
        words = [i for i, c in enumerate(fields) if c["type"] not in NUMERIC]
        fixed = sum(want[i] for i in range(len(fields)) if i not in words) + gap * (len(fields) - 1)
        if W - fixed >= sum(min(want[i], least) for i in words):
            break
        fields.pop()
    words = [i for i, c in enumerate(fields) if c["type"] not in NUMERIC]
    widths = want[: len(fields)]
    over = sum(widths) + gap * (len(fields) - 1) - W
    while over > 0.5 and words:
        i = max(words, key=lambda k: widths[k])
        cut = min(over, max(widths[i] * 0.1, 1))
        widths[i] -= cut
        over -= cut
        if widths[i] < 20:
            words.remove(i)
    spare = max(W - sum(widths) - gap * (len(fields) - 1), 0) / max(len(fields) - 1, 1)
    lefts, x = [], x0
    for k in widths:
        lefts.append(x)
        x += k + gap + spare
    def row(texts: list[str], ff) -> None:
        for c, text, left, k in zip(fields, texts, lefts, widths, strict=False):
            text = fit(d, text, ff, int(k) + 1)
            right = c["type"] in NUMERIC and len(fields) > 1
            d.text((left + k if right else left, y), text, font=ff, fill=0, anchor="ra" if right else "la")
    row([c["label"] for c in fields], bold)
    y += bold.size + 5
    d.line((x0, y, x1, y), fill=0, width=1)
    y += 5
    for r in rows:
        if y + f.size > end + 3:
            break
        row(r, f)
        y += f.size + 7


def _list(d, w, t, now, box, f) -> None:
    from .feed import field_lines
    from .widgets import _lines
    _lines(d, box, field_lines(t.rows[0] if t.record else t.rows, columns_of(w, t), now), f)


DRAW = {"list": _list, "table": _table, "number": _number, "progress": _progress, "ring": _ring, "bars": _bars, "columns": _columns, "line": _line, "donut": _donut}
