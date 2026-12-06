"""The reader's "Hoy" start screen and its Trabajo / Vida tabs, in one small JSON.

GET /api/device/home answers with what the hub UI on the X4 Pro needs, so the
reader can cache it on the SD card and draw the tabs offline:

    {"v": 1, "ts": 1765000000, "updatedAt": "08:15",
     "nextEvent": {"title": "...", "start": "09:30", "end": "10:00", "day": "hoy",
                   "startTs": 1765000000, "tenant": "RU"} | null,
     "criticalTickets": 1 | null, "openTickets": 4 | null,
     "budgetPct": 62 | null, "spent": "$1.234.567" | null,
     "pending": [{"title": "...", "tag": "RU"}],
     "reading": {"minutes": 18, "pages": 12, "goal": 30, "streak": 3, "done": false} | null,
     "screens": [{"app": "negentropix", "title": "...", "lines": ["..."]}]}

A value is null when its app isn't connected or didn't answer. `budgetPct` is
this budget period's spending as a share of its income (MyLife has no budget
amount); null while the period has no income yet.
"""

import asyncio
import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import Request

from .config import Settings
from .connectors import ConnectorError
from .feed import build_feed
from .reading import reading_today
from .presets import (
    STATUS_ORDER, Ctx, _currency, _list, _since, _tenant_codes, clip, events_on, is_spending, money, parse_dt,
    period_bounds, preset_screen, tx_date,
)

log = logging.getLogger(__name__)

CACHE_SECONDS = 300
ERROR_CACHE_SECONDS = 60
PENDING = 3
TITLE_CHARS = 60

# Shown in a tab when the reader has no screen of that app chosen (and the app is connected).
DEFAULT_TAB_SCREENS = {
    "negentropix": ["negentropix.agenda", "negentropix.tickets", "negentropix.tasks"],
    "mylife": ["life.money", "life.balances", "life.recent", "life.debts"],
}


# --- pure helpers (tested with sample payloads) ------------------------------------------

def next_event(events: list[dict], tenants: list[dict], now: datetime) -> dict | None:
    """The next timed event that hasn't started yet, today or tomorrow."""
    codes = _tenant_codes(tenants)
    tz = now.tzinfo
    for offset, label in ((0, "hoy"), (1, "mañana")):
        day = now.date() + timedelta(days=offset)
        for t, e in events_on(events, day, tz):
            if t is None:
                continue
            start = datetime.combine(day, t, tz)
            if start < now:
                continue
            end = _event_end(e, start)
            return {
                "title": clip(e.get("title") or "Sin título", TITLE_CHARS),
                "start": start.strftime("%H:%M"),
                "end": end.astimezone(tz).strftime("%H:%M") if end else "",
                "day": label,
                "startTs": int(start.timestamp()),
                "tenant": codes.get(e.get("tenantId"), ""),
            }
    return None


def _event_end(e: dict, start: datetime) -> datetime | None:
    s, en = parse_dt(e.get("start")), parse_dt(e.get("end"))
    if s is None or en is None or en < s:
        return None
    return start + (en - s)  # same length as the first occurrence (repeats keep their duration)


def ticket_counts(cases: list[dict]) -> tuple[int, int]:
    """(critical, open): severity 1 among the cases that aren't closed."""
    open_ = [c for c in cases or [] if isinstance(c, dict) and c.get("status") != "closed"]
    return sum(1 for c in open_ if c.get("severity") == 1), len(open_)


def pending_items(items: list[dict], me_id: str | None, tenants: list[dict], limit: int = PENDING) -> list[dict]:
    """My unfinished work items, in progress first (same order as the "Mis tareas" screen)."""
    codes = _tenant_codes(tenants)
    mine = [w for w in items or [] if isinstance(w, dict) and w.get("status") != "done" and (me_id is None or w.get("assigneeId") == me_id)]
    mine.sort(key=lambda w: w.get("updatedAt") or "", reverse=True)
    mine.sort(key=lambda w: (STATUS_ORDER.get(w.get("status"), 3), w.get("priority") or 4))
    out = []
    for w in mine[:limit]:
        tag = "en curso" if w.get("status") == "inProgress" else codes.get(w.get("tenantId"), "")
        out.append({"title": clip(w.get("title") or f"#{w.get('id')}", TITLE_CHARS), "tag": tag})
    return out


def budget_summary(txs: list[dict], lo: datetime, hi: datetime) -> tuple[int | None, str]:
    """(spent as % of income in the period or None, spent as money)."""
    cur = _currency(txs)
    inside = [t for t in txs if (d := tx_date(t)) is not None and lo <= d < hi]
    spent = sum(int(t["amountMinor"]) for t in inside if is_spending(t))
    income = sum(int(t["amountMinor"]) for t in inside
                 if t.get("direction") == "in" and t.get("amountMinor") is not None and not t.get("transferWalletId")
                 and not t.get("excluded") and not t.get("deletedAt"))
    pct = round(100 * spent / income) if income > 0 else None
    return pct, money(spent, cur)


# --- building it ---------------------------------------------------------------------------

async def _negentropix(ctx: Ctx) -> dict:
    if await ctx.connection("negentropix") is None:
        return {}
    out: dict = {}
    tenants = _list(await ctx.get("negentropix", "/api/tenants"))
    out["nextEvent"] = next_event(_list(await ctx.get("negentropix", "/api/data/events")), tenants, ctx.now)
    out["criticalTickets"], out["openTickets"] = ticket_counts(_list(await ctx.get("negentropix", "/api/data/cases")))
    me = await ctx.get("negentropix", "/api/me")
    items = _list(await ctx.get("negentropix", "/api/data/workItems"))
    out["pending"] = pending_items(items, me.get("id") if isinstance(me, dict) else None, tenants)
    return out


async def _mylife(ctx: Ctx) -> dict:
    if await ctx.connection("mylife") is None:
        return {}
    settings = await ctx.get("mylife", "/v1/money/settings")
    lo, hi = period_bounds(settings if isinstance(settings, dict) else {}, ctx.now)
    pct, spent = budget_summary(_list(await ctx.get("mylife", _since(lo))), lo, hi)
    return {"budgetPct": pct, "spent": spent}


async def _safe(name: str, coro) -> tuple[dict, bool]:
    try:
        return await coro, True
    except Exception as exc:  # one app down must not break the start screen
        if not isinstance(exc, ConnectorError):
            log.exception("Home summary for %s failed", name)
        return {}, False


async def summary(ctx: Ctx) -> dict:
    """The Hoy numbers, cached a few minutes per person + zone + day."""
    key = "home:" + hashlib.sha256(json.dumps([ctx.owner, str(ctx.tz), ctx.now.date().isoformat()]).encode()).hexdigest()[:32]
    db = ctx.request.app.state.db
    now = datetime.now(UTC)
    hit = await db.presetCache.find_one({"_id": key, "expiresAt": {"$gt": now}})
    if hit:
        return hit["screen"]
    (neg, ok1), (life, ok2) = await asyncio.gather(_safe("negentropix", _negentropix(ctx)), _safe("mylife", _mylife(ctx)))
    out = {"nextEvent": None, "criticalTickets": None, "openTickets": None, "budgetPct": None, "spent": None, "pending": []}
    out.update(neg)
    out.update(life)
    ttl = CACHE_SECONDS if ok1 and ok2 else ERROR_CACHE_SECONDS
    await db.presetCache.replace_one({"_id": key}, {"screen": out, "expiresAt": now + timedelta(seconds=ttl)}, upsert=True)
    return out


def _tab_screen(s: dict) -> dict:
    return {"app": s.get("app", ""), "title": s.get("title", ""), "lines": s.get("lines", [])}


async def build_home(request: Request, device: dict, settings: Settings, now_utc: datetime) -> dict:
    feed = await build_feed(request, device, settings, now_utc)
    prefs = device.get("settings") or {}
    now = now_utc.astimezone(ZoneInfo(prefs.get("timezone") or settings.default_timezone))  # same zone as the feed
    ctx = Ctx(request, device["ownerSub"], now)
    screens = [s for s in feed["screens"] if s.get("app")]
    for app, defaults in DEFAULT_TAB_SCREENS.items():
        if any(s["app"] == app for s in screens) or await ctx.connection(app) is None:
            continue
        extra = await asyncio.gather(*(preset_screen(ctx, {"type": t}) for t in defaults))
        screens += [{**s, "app": app} for s in extra]
    return {
        "v": 1,
        "ts": int(now_utc.timestamp()),
        "updatedAt": now.strftime("%H:%M"),
        **await summary(ctx),
        "reading": await reading_today(ctx),  # not cached: it moves as soon as a session comes in
        "screens": [_tab_screen(s) for s in screens],
    }

