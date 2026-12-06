"""The person's reading on their e-readers, for their other apps (the Negentropix iPhone app)."""

from datetime import UTC, datetime, time, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from ..auth import ReadingPrincipal
from ..config import Settings, get_settings
from ..presets import Ctx
from ..reading import minutes_by_day, reading_today

router = APIRouter(prefix="/api/reading", tags=["reading"])


@router.get("/summary")
async def summary(
    principal: ReadingPrincipal,
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    tz: str | None = None,
    days: Annotated[int, Query(ge=1, le=60)] = 14,
) -> dict:
    """Today vs the goal and the streak, minutes per day, and the latest sessions:

        {"today": {"minutes", "pages", "goal", "streak", "done"},
         "days": [{"date": "2026-12-05", "minutes": 35, "pages": 18}],   # oldest first, every day
         "recent": [{"title", "author", "start", "end", "minutes", "pages", "endPct"}]}
    """
    try:
        zone = ZoneInfo(tz or settings.default_timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown time zone") from None
    now = datetime.now(UTC).astimezone(zone)
    ctx = Ctx(request, principal.sub, now)
    db = request.app.state.db
    first = now.date() - timedelta(days=days - 1)
    lo = int(datetime.combine(first, time(), zone).timestamp())
    sessions = await db.readingSessions.find({"ownerSub": principal.sub, "start": {"$gte": lo}}).sort("start", -1).to_list(2000)
    by_day = minutes_by_day(sessions, zone)
    today = await reading_today(ctx) or {"minutes": 0, "pages": 0, "goal": 30, "streak": 0, "done": False}
    return {
        "today": today,
        "days": [{"date": (d := first + timedelta(days=i)).isoformat(), "minutes": by_day.get(d, (0, 0))[0] // 60,
                  "pages": by_day.get(d, (0, 0))[1]} for i in range(days)],
        "recent": [{"title": s.get("title") or "", "author": s.get("author") or "", "start": s["start"], "end": s["end"],
                    "minutes": int(s.get("secs") or 0) // 60, "pages": int(s.get("pages") or 0),
                    "endPct": round(int(s.get("endBp") or 0) / 100)} for s in sessions[:10]],
    }
