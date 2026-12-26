"""Reading sessions from the readers, and today's habits for the hub UI.

The reader uploads finished sessions (POST /api/device/reading-sessions; the
firmware keeps them on its SD card until they are accepted). Each has an id,
so a retried upload stores nothing twice. They are kept here and relayed to
MyLife (POST /v1/reading/sessions, also idempotent), which fills the reading
habit ("negentropix.reading"); sessions MyLife hasn't taken yet are retried on
the next upload.

Today's reading (minutes vs the goal, streak) is computed from the sessions
kept here, so the reader shows it even before MyLife has it. Other habits come
from MyLife (GET /v1/habits/today) when it answers.
"""

import json
import logging
from datetime import date, datetime, time, timedelta

from pydantic import BaseModel, Field, ValidationError
from pymongo.errors import BulkWriteError

from .connectors import ConnectorError
from .presets import Ctx, clip

log = logging.getLogger(__name__)

DEFAULT_GOAL = 30
READING_TEMPLATE = "negentropix.reading"
RELAY_BATCH = 200
STREAK_DAYS = 60


class SessionIn(BaseModel):
    id: str = Field(min_length=8, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    doc: str = Field(default="", max_length=64)
    title: str = Field(default="", max_length=200)
    author: str = Field(default="", max_length=120)
    start: int = Field(gt=1_600_000_000, lt=4_000_000_000)
    end: int = Field(gt=1_600_000_000, lt=4_000_000_000)
    secs: int = Field(ge=0, le=24 * 3600)
    pages: int = Field(default=0, ge=0, le=100_000)
    startBp: int = Field(default=0, ge=0, le=10_000)
    endBp: int = Field(default=0, ge=0, le=10_000)


class SessionsIn(BaseModel):
    sessions: list[SessionIn] = Field(max_length=100)


MAX_UPLOAD = 100


def parse_upload(raw: bytes) -> tuple[list[SessionIn], int]:
    """The reader's upload, leniently: bytes that aren't UTF-8 become U+FFFD, long text is
    cut, and a session that still doesn't validate is skipped rather than refusing the
    whole batch (the reader drops a batch once answered, so one bad session must not keep
    the rest on its SD card forever). Returns (sessions, skipped); ValueError when the
    body isn't {"sessions": [...]} at all."""
    try:
        data = json.loads(raw.decode("utf-8", errors="replace"))
    except ValueError as exc:
        raise ValueError("Not JSON") from exc
    items = data.get("sessions") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise ValueError("Expected {\"sessions\": [...]}")
    return parse_items(items)


def parse_items(items: list) -> tuple[list[SessionIn], int]:
    """Sessions that validate (long text cut first), and how many were skipped."""
    out, skipped = [], 0
    for item in items[:MAX_UPLOAD]:
        if isinstance(item, dict):
            item = {**item, **{k: item[k][:n] for k, n in (("title", 200), ("author", 120)) if isinstance(item.get(k), str)}}
        try:
            out.append(SessionIn.model_validate(item))
        except ValidationError:
            skipped += 1
    return out, skipped + max(0, len(items) - MAX_UPLOAD)


def _public(s: dict) -> dict:
    return {k: s[k] for k in ("id", "doc", "title", "author", "start", "end", "secs", "pages", "startBp", "endBp") if k in s}


async def store(db, owner: str, device_id: str, sessions: list[SessionIn]) -> int:
    """Keeps new sessions (ids already seen are skipped). Returns how many were new."""
    docs = [{**s.model_dump(), "ownerSub": owner, "deviceId": device_id, "relayed": False}
            for s in sessions if s.end >= s.start]
    if not docs:
        return 0
    try:
        res = await db.readingSessions.insert_many(docs, ordered=False)
        return len(res.inserted_ids)
    except BulkWriteError as exc:
        dup = sum(1 for e in exc.details.get("writeErrors", []) if e.get("code") == 11000)
        if dup != len(exc.details.get("writeErrors", [])):
            raise
        return exc.details.get("nInserted", 0)


async def relay(ctx: Ctx) -> int:
    """Sends the sessions MyLife hasn't taken yet. Never raises: MyLife may be down or not have the API yet."""
    db = ctx.request.app.state.db
    try:
        if await ctx.connection("mylife") is None:
            return 0
        pending = await db.readingSessions.find({"ownerSub": ctx.owner, "relayed": False}).sort("start", 1).to_list(RELAY_BATCH)
        if not pending:
            return 0
        status, _ = await ctx.post("mylife", "/v1/reading/sessions", {"sessions": [_public(s) for s in pending]})
        if status in (400, 413, 422):
            # Refused for good: retrying the same batch would block every later session.
            log.warning("MyLife refused %d reading sessions (HTTP %s); not sent again", len(pending), status)
            await db.readingSessions.update_many({"_id": {"$in": [s["_id"] for s in pending]}}, {"$set": {"relayed": "refused"}})
            return 0
        if not 200 <= status < 300:
            log.info("MyLife took no reading sessions (HTTP %s); kept for later", status)
            return 0
        await db.readingSessions.update_many({"_id": {"$in": [s["_id"] for s in pending]}}, {"$set": {"relayed": True}})
        return len(pending)
    except ConnectorError as exc:
        log.info("Reading relay to MyLife failed: %s", exc)
        return 0
    except Exception:
        log.exception("Reading relay to MyLife failed")
        return 0


# --- today ------------------------------------------------------------------------------------

def minutes_by_day(sessions: list[dict], tz) -> dict[date, tuple[int, int]]:
    """{local day: (seconds, pages)}; a session counts on the day it started."""
    out: dict[date, tuple[int, int]] = {}
    for s in sessions:
        d = datetime.fromtimestamp(int(s["start"]), tz).date()
        secs, pages = out.get(d, (0, 0))
        out[d] = (secs + int(s.get("secs") or 0), pages + int(s.get("pages") or 0))
    return out


def by_book(sessions: list[dict], tz) -> list[dict]:
    """One entry per book (sessions oldest first), the last read first. A book is the reader's
    document id, which survives renames; its title is the latest one seen."""
    found: dict[str, dict] = {}
    for s in sessions:
        key = s.get("doc") or s.get("title") or ""
        b = found.setdefault(key, {"id": key, "title": "", "author": "", "secs": 0, "pages": 0, "sessions": 0, "days": set(), "bp": 0, "read": 0, "last": 0})
        b["title"], b["author"] = s.get("title") or b["title"], s.get("author") or b["author"]
        b["secs"] += int(s.get("secs") or 0)
        b["pages"] += int(s.get("pages") or 0)
        b["sessions"] += 1
        b["days"].add(datetime.fromtimestamp(int(s["start"]), tz).date())
        b["bp"] = int(s.get("endBp") or 0)  # where it was left, even after going back
        b["read"] += max(0, b["bp"] - int(s.get("startBp") or 0))
        b["last"] = int(s["end"])
    out = []
    for b in sorted(found.values(), key=lambda b: -b["last"]):
        # Time left at this book's own pace; under 2 % read says nothing yet.
        left = round(b["secs"] / 60 * (10_000 - b["bp"]) / b["read"]) if b["read"] >= 200 and b["bp"] < 9_900 else None
        out.append({"id": b["id"], "title": b["title"], "author": b["author"], "minutes": b["secs"] // 60, "pages": b["pages"],
                    "sessions": b["sessions"], "days": len(b["days"]), "pct": b["bp"] // 100, "last": b["last"],
                    "pagesPerHour": round(b["pages"] * 3600 / b["secs"]) if b["secs"] else 0, "leftMinutes": left})
    return out


def streak(days: dict[date, tuple[int, int]], today: date, goal: int) -> int:
    """Days in a row reaching the goal, up to today (or yesterday while today isn't reached yet)."""
    met = lambda d: days.get(d, (0, 0))[0] >= goal * 60  # noqa: E731
    d = today if met(today) else today - timedelta(days=1)
    n = 0
    while met(d) and n < STREAK_DAYS:
        n += 1
        d -= timedelta(days=1)
    return n


async def _mylife_habits(ctx: Ctx) -> list[dict]:
    """MyLife's habits for today, or [] when it can't say (not connected, older API)."""
    try:
        if await ctx.connection("mylife") is None:
            return []
        tz = str(ctx.tz)
        data = await ctx.get("mylife", f"/v1/habits/today?tz={tz}")
        return [h for h in data if isinstance(h, dict)] if isinstance(data, list) else []
    except ConnectorError:
        return []
    except Exception:
        log.exception("MyLife habits failed")
        return []


async def reading_today(ctx: Ctx, habits: list[dict] | None = None) -> dict | None:
    """{minutes, pages, goal, streak, done}, or None when this person never read on a reader."""
    return (await _reading(ctx, habits))[0]


async def _reading(ctx: Ctx, habits: list[dict] | None) -> tuple[dict | None, dict[date, tuple[int, int]]]:
    """reading_today, and the days it comes from."""
    db = ctx.request.app.state.db
    if habits is None:
        habits = await _mylife_habits(ctx)
    goal = next((int(h.get("target") or DEFAULT_GOAL) for h in habits if h.get("templateId") == READING_TEMPLATE), DEFAULT_GOAL)
    today = ctx.now.date()
    lo = datetime.combine(today - timedelta(days=STREAK_DAYS + 1), time(), ctx.tz)
    sessions = await db.readingSessions.find({"ownerSub": ctx.owner, "start": {"$gte": int(lo.timestamp())}},
                                             {"start": 1, "secs": 1, "pages": 1}).to_list(5000)
    if not sessions and not await db.readingSessions.count_documents({"ownerSub": ctx.owner}, limit=1):
        if not any(h.get("templateId") == READING_TEMPLATE for h in habits):
            return None, {}
    days = minutes_by_day(sessions, ctx.tz)
    secs, pages = days.get(today, (0, 0))
    minutes = secs // 60
    return {"minutes": minutes, "pages": pages, "goal": goal, "streak": streak(days, today, goal), "done": minutes >= goal}, days


def _fmt(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else f"{v:.1f}"


def _history(h: dict, target: float) -> list[dict]:
    """MyLife's recent days (older MyLife servers don't send them) as [{date, done, ratio}]."""
    build = h.get("direction") != "quit" and target > 0
    return [{"date": d["date"], "done": bool(d.get("done")), "ratio": float(d.get("value") or 0) / target if build else 0.0}
            for d in h.get("history") or [] if isinstance(d, dict) and isinstance(d.get("date"), str)]


def habit_rows(reading: dict | None, habits: list[dict], days: dict[date, tuple[int, int]] | None = None) -> list[dict]:
    """Today's habits, the reading one first and from the reader's own data (`days`):
    [{name, value, target, unit, done, pct, streak[, history]}]."""
    rows = []
    if reading is not None:
        mine = next((h for h in habits if h.get("templateId") == READING_TEMPLATE), None)
        rows.append({"name": (mine or {}).get("name") or f"Leer {reading['goal']} min", "value": reading["minutes"],
                     "target": reading["goal"], "unit": "min", "done": reading["done"], "streak": reading["streak"],
                     "pct": min(100, round(100 * reading["minutes"] / reading["goal"])) if reading["goal"] else 0})
        if days:
            goal = reading["goal"] or 1
            rows[0]["history"] = [{"date": d.isoformat(), "done": secs >= goal * 60, "ratio": secs / 60 / goal} for d, (secs, _) in days.items()]
    for h in habits:
        if h.get("templateId") == READING_TEMPLATE:
            continue
        target = float(h.get("target") or 1)
        value = float(h.get("value") or 0)
        quit_ = h.get("direction") == "quit"
        done = bool(h.get("done"))
        rows.append({"name": clip(h.get("name") or "Hábito", 40), "value": value, "target": target, "unit": h.get("unit") or "",
                     "done": done, "streak": int(h.get("streak") or 0), "boolean": h.get("kind") == "boolean",
                     "pct": 100 if done else (0 if quit_ or target <= 0 else min(100, round(100 * value / target)))})
        if history := _history(h, target):
            rows[-1]["history"] = history
    return rows


def habit_blocks(rows: list[dict]) -> list[dict]:
    """Progress blocks for the Vida tab."""
    out = []
    for r in rows:
        if r.get("boolean"):
            sub = "hecho" if r["done"] else "pendiente"
        else:
            sub = f"{_fmt(r['value'])} de {_fmt(r['target'])} {r['unit']}".rstrip()
        if r.get("streak", 0) > 1:
            sub += f" · racha {r['streak']} días"
        out.append({"t": "progress", "label": clip(r["name"], 40), "pct": r["pct"], "sub": sub})
    return out


async def today_rows(ctx: Ctx) -> list[dict]:
    habits = await _mylife_habits(ctx)
    reading, days = await _reading(ctx, habits)
    return habit_rows(reading, habits, days)

