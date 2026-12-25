"""Today's habits on the sleep screen: a progress bar each, like Dawn's widget,
and under them the habit tracker: one row per habit, one square per day.
"""

from datetime import date, timedelta

from PIL import ImageDraw

DAYS = 30  # as in Dawn's own grid
MAX_HABITS = 8
HEAD_H = 20  # the tracker's dates


def _fmt(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else f"{v:.1f}"


def tracker(history: list[dict], today: date) -> tuple[list[float | None], int | None]:
    """The last DAYS days, oldest first, as 0…1 (None: before the first record), and the % of
    days done. Today only counts once it is done: the day isn't over."""
    by_day = {h["date"]: h for h in history}
    first = min(by_day, default=None)
    cells: list[float | None] = []
    for i in range(DAYS - 1, -1, -1):
        key = (today - timedelta(days=i)).isoformat()
        h = by_day.get(key)
        cells.append(None if first is None or key < first else 0.0 if h is None else 1.0 if h["done"] else min(h.get("ratio") or 0.0, 0.99))
    counted = [c for c in cells[:-1] if c is not None] + ([1.0] if cells[-1] == 1.0 else [])
    return cells, round(100 * sum(c == 1.0 for c in counted) / len(counted)) if counted else None


def habits_block(rows: list[dict], today: date) -> dict:
    """`rows` from reading.habit_rows → a block for sleep.render (`lines` feed the ETag)."""
    items, lines = [], []
    for r in rows[:MAX_HABITS]:
        value = ("Hecho" if r["done"] else "Pendiente") if r.get("boolean") else f"{_fmt(r['value'])}/{_fmt(r['target'])} {r['unit']}".rstrip()
        cells, pct = tracker(r["history"], today) if r.get("history") else (None, None)
        items.append({"name": r["name"], "value": value, "pct": r["pct"], "done": r["done"], "cells": cells, "kept": pct})
        lines.append(f"{r['name']} {value} {r['pct']} " + ",".join("-" if c is None else f"{c:.1f}" for c in cells or []))
    lines.append(today.isoformat())  # the tracker moves one square every day
    return {"title": "Hábitos de hoy", "lines": lines, "view": {"kind": "habits", "items": items, "today": today}}


# --- drawing ---------------------------------------------------------------------------

def _bar_h(body_f) -> int:
    return body_f.size + 26


def _tracker_h(items: list[dict], body_f) -> int:
    n = sum(1 for i in items if i["cells"])
    return 6 + HEAD_H + n * (body_f.size + 4) if n else 0


def height(view: dict, body_f) -> int:
    return len(view["items"]) * _bar_h(body_f) + _tracker_h(view["items"], body_f)


def draw(d: ImageDraw.ImageDraw, view: dict, x0: int, x1: int, y: int, end: int, font, fit, body_f) -> None:
    items, room = view["items"], end - y
    grid_h, line_h = _tracker_h(items, body_f), body_f.size + 7
    # Name over its bar when it fits; else everything on one line, so the tracker still does.
    tall = len(items) * _bar_h(body_f) + grid_h <= room
    step = _bar_h(body_f) if tall else line_h
    bold = font(body_f.size, True)
    for i in items:
        if y + step > end:
            return
        vf = bold if i["done"] else body_f
        vw = d.textlength(i["value"], font=vf)
        d.text((x1 - vw, y), i["value"], font=vf, fill=0)
        if tall:
            d.text((x0, y), fit(d, i["name"], body_f, int(x1 - x0 - vw - 12)), font=body_f, fill=0)
            _bar(d, x0, x1, y + body_f.size + 7, 11, i["pct"])
        else:
            split = x0 + min(150, int((x1 - x0) * 0.36))
            d.text((x0, y), fit(d, i["name"], body_f, split - x0 - 8), font=body_f, fill=0)
            _bar(d, split, max(int(x1 - max(vw, min(90, (x1 - x0) * 0.22)) - 10), split + 40), y + body_f.size // 2 - 3, 10, i["pct"])
        y += step
    if grid_h:
        _tracker(d, [i for i in items if i["cells"]], view["today"], x0, x1, y + 6, end, font, fit, body_f)


def _bar(d: ImageDraw.ImageDraw, x0: int, x1: int, y: int, h: int, pct: int) -> None:
    d.rounded_rectangle((x0, y, x1, y + h), h // 2, fill=255, outline=0, width=1)
    if pct > 0:
        d.rounded_rectangle((x0, y, max(x0 + round((x1 - x0) * pct / 100), x0 + h), y + h), h // 2, fill=0)


def _tracker(d: ImageDraw.ImageDraw, items: list[dict], today: date, x0: int, x1: int, y: int, end: int, font, fit, body_f) -> None:
    row_h = body_f.size + 4
    rows = (end - y - HEAD_H) // row_h
    if rows < 1:
        return
    small = font(max(body_f.size - 4, 13))
    # Narrow widgets show fewer days; the % is always the whole month's.
    pitch, right = 9, 46
    n = max(min((x1 - x0 - right - min(120, int((x1 - x0) * 0.275))) // pitch, DAYS), 1)
    left = x1 - right - n * pitch
    # Mondays carry their date; today a mark.
    for c in range(n):
        day = today - timedelta(days=n - 1 - c)
        if day.weekday() == 0 and c < n - 2:
            d.text((left + c * pitch, y), str(day.day), font=font(13), fill=0)
    tx = left + (n - 1) * pitch + 3
    d.polygon([(tx - 5, y + 9), (tx + 5, y + 9), (tx, y + 16)], fill=0)
    y += HEAD_H
    for i in items[:rows]:
        d.text((x0, y), fit(d, i["name"], small, left - x0 - 8), font=small, fill=0)
        cy = y + (small.size - 7) // 2 + 1
        for c, v in enumerate(i["cells"][-n:]):
            x = left + c * pitch
            if v is None:
                d.point((x + 3, cy + 3), fill=0)
                continue
            d.rectangle((x, cy, x + 7, cy + 7), fill=0 if v == 1.0 else 255, outline=0)
            if 0 < v < 1:
                d.rectangle((x, cy + 7 - max(round(6 * v), 1), x + 7, cy + 7), fill=0)
        if i["kept"] is not None:
            text = f"{i['kept']}%"
            d.text((x1 - d.textlength(text, font=small), y), text, font=small, fill=0)
        y += row_h
