"""The agenda on the sleep screen, as something that moves along with the day.

A sliding strip of hours (now stays put, the events come towards it), then what
is on now, what comes next, and the rest. Finished events drop off. The reader
only redraws when `lines` change (they feed the picture's ETag), so the strip
moves in 15-minute steps, and only while there is an event on it.
"""

import re
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from PIL import ImageDraw

from .presets import _tenant_codes, events_on, parse_dt, short_date

LOOK_AHEAD_DAYS = 7
STEP_MINUTES = 15
BEHIND, AHEAD = timedelta(hours=1), timedelta(hours=6)
STRIP_H = 48
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]")  # the font has none


def _plus(d: datetime, delta: timedelta) -> datetime:
    """Real elapsed time, also across a clock change."""
    return (d.astimezone(UTC) + delta).astimezone(d.tzinfo)


def agenda_items(events: list[dict], tenants: list[dict], today: date, tz: ZoneInfo) -> list[dict]:
    """Plain, cacheable occurrences around today: {start, end, title, allDay} (ISO; all day: the date)."""
    codes = _tenant_codes(tenants)
    out = []
    # Some days back, for events still running that started before today.
    for i in range(-LOOK_AHEAD_DAYS, LOOK_AHEAD_DAYS + 1):
        day = today + timedelta(days=i)
        for t, e in events_on(events, day, tz):
            all_day = bool(e.get("allDay"))
            if (t is None and not all_day) or (all_day and i < 0):
                continue  # already listed on the day it started
            title = " ".join(EMOJI.sub("", str(e.get("title") or "")).split()) or "Sin título"
            code = codes.get(e.get("tenantId"), "")
            if code and len(codes) > 1:
                title += f" [{code}]"
            if all_day:
                out.append({"start": day.isoformat(), "end": day.isoformat(), "title": title, "allDay": True})
                continue
            start = datetime.combine(day, t, tz)
            s, en = parse_dt(e.get("start")), parse_dt(e.get("end"))
            end = _plus(start, en - s) if s and en and en > s else start
            if end.date() >= today:
                out.append({"start": start.isoformat(), "end": end.isoformat(), "title": title, "allDay": False})
    return out


def _timed(items: list[dict], tz: ZoneInfo) -> list[tuple[datetime, datetime, str]]:
    out = [(datetime.fromisoformat(i["start"]).astimezone(tz), datetime.fromisoformat(i["end"]).astimezone(tz), i["title"])
           for i in items if not i["allDay"]]
    return sorted(out, key=lambda x: (x[0], x[1], x[2]))


def next_change(items: list[dict], now: datetime) -> datetime | None:
    """When something next starts or ends: the moment the picture goes stale."""
    return min((d for s, e, _ in _timed(items, now.tzinfo) for d in (s, e) if d > now), default=None)


def _day(d: date, today: date) -> str:
    return "" if d == today else "mañana " if d == today + timedelta(days=1) else short_date(d) + " "


def _span(s: datetime, e: datetime) -> str:
    return f"{s:%H:%M}–{e:%H:%M}" if e > s else f"{s:%H:%M}"


def agenda_block(screen: dict, now: datetime) -> dict:
    """The preset's screen (with its `agenda`) → a block for sleep.render: `view` to draw, `lines` for the ETag."""
    data, today = screen["agenda"], now.date()
    timed = _timed(data["items"], now.tzinfo)
    live = sorted((x for x in timed if x[0] <= now < x[1]), key=lambda x: x[1])
    ahead = [x for x in timed if x[0] > now]
    last_day = today + timedelta(days=data["days"] - 1)

    cards, rows = [], []
    if live:
        s, e, title = live[0]
        cards.append({"label": f"AHORA · hasta {_day(e.date(), today)}{e:%H:%M}", "title": title})
        rows += [f"ahora, hasta {e:%H:%M} · {t}" for _, e, t in live[1:]]
    if ahead:
        s, e, title = ahead[0]
        cards.append({"label": f"SIGUE · {_day(s.date(), today)}{_span(s, e)}", "title": title})
        rows += [f"{_day(s.date(), today)}{s:%H:%M} · {t}" for s, _, t in ahead[1:] if s.date() <= last_day]
    for i in data["items"]:
        d = date.fromisoformat(i["start"]) if i["allDay"] else None
        if d and d <= last_day:
            rows.append(f"{_day(d, today)}todo el día · {i['title']}")

    step = now.replace(minute=now.minute // STEP_MINUTES * STEP_MINUTES, second=0, microsecond=0)
    lo, hi = _plus(step, -BEHIND), _plus(step, AHEAD)
    on_strip = [(s, e) for s, e, _ in timed if s < hi and e > lo]
    strip = None
    if any(e > now for _, e in on_strip):
        strip = {"now": step, "lo": lo, "hi": hi, "events": on_strip}

    lines = [f"{c['label']} · {c['title']}" for c in cards] + rows
    if strip:
        lines.append(f"cinta {step.isoformat()} " + " ".join(_span(s, e) for s, e in on_strip))
    return {"type": screen["type"], "title": screen["title"], "lines": lines or ["Nada en los próximos días."],
            "view": {"kind": "agenda", "cards": cards, "rows": rows, "strip": strip}}


# --- drawing ---------------------------------------------------------------------------

def _card_h(body_f) -> int:
    return body_f.size * 2 + 18


def height(view: dict, body_f) -> int:
    """The room it would like (the title aside)."""
    return ((STRIP_H + 8 if view["strip"] else 0) + len(view["cards"]) * (_card_h(body_f) + 6)
            + max(len(view["rows"]), 0 if view["cards"] else 1) * (body_f.size + 7))


def draw(d: ImageDraw.ImageDraw, view: dict, x0: int, x1: int, y: int, end: int, font, fit, body_f) -> None:
    cards, rows, strip = view["cards"], view["rows"], view["strip"]
    card_h, line_h = _card_h(body_f), body_f.size + 7
    # What's on and what's next matter more than the strip.
    if strip and y + STRIP_H + 8 + len(cards) * (card_h + 6) - 6 <= end:
        _draw_strip(d, strip, x0, x1, y, font)
        y += STRIP_H + 8
    label_f, title_f = font(body_f.size - 3, True), font(body_f.size + 1, True)
    for i, c in enumerate(cards):
        if y + card_h > end + 2:
            break
        ink = 255 if i == 0 else 0  # the first one, white on black
        d.rounded_rectangle((x0, y, x1, y + card_h - 1), 8, fill=0 if i == 0 else 255, outline=0, width=2)
        d.text((x0 + 12, y + 5), fit(d, c["label"], label_f, x1 - x0 - 24), font=label_f, fill=ink)
        d.text((x0 + 12, y + 8 + label_f.size), fit(d, c["title"], title_f, x1 - x0 - 24), font=title_f, fill=ink)
        y += card_h + 6
    if not cards and not rows:
        rows = ["Nada en los próximos días."]
    room = max((end - y) // line_h, 0)
    if len(rows) > room > 0:
        rows = rows[: room - 1] + [f"…y {len(rows) - room + 1} más"]
    for r in rows[:room]:
        d.text((x0 + 4, y), fit(d, r, body_f, x1 - x0 - 4), font=body_f, fill=0)
        y += line_h


def _draw_strip(d: ImageDraw.ImageDraw, strip: dict, x0: int, x1: int, y: int, font) -> None:
    lo, hi, now = strip["lo"], strip["hi"], strip["now"]
    at = lambda t: x0 + round((min(max(t, lo), hi) - lo) / (hi - lo) * (x1 - x0))  # noqa: E731
    f = font(14)
    top, base = y + 20, y + STRIP_H - 4
    hour = lo.replace(minute=0)
    while hour <= hi:
        if hour >= lo:
            x, text = at(hour), f"{hour:%H}"
            w = d.textlength(text, font=f)
            if x0 <= x - w / 2 and x + w / 2 <= x1 and abs(x - at(now)) > 18:
                d.text((x - w / 2, y), text, font=f, fill=0)
            d.line((x, base, x, base + 4), fill=0)
        hour = _plus(hour, timedelta(hours=1))
    d.line((x0, base, x1, base), fill=0, width=2)
    for s, e in strip["events"]:
        a, b = at(s), max(at(e), at(s) + 5)
        done = e <= now
        # 1 px of paper around each one keeps back-to-back meetings apart.
        d.rectangle((a, top, b, base - 3), fill=255 if done else 0, outline=0 if done else 255)
    x = at(now)
    d.rectangle((x - 3, y + 8, x + 3, base + 3), fill=255)
    d.rectangle((x - 1, y + 8, x + 1, base + 3), fill=0)
    d.polygon([(x - 8, y + 2), (x + 8, y + 2), (x, y + 13)], fill=0)
