"""Ready-made screens: which exist, and a preview with the person's real data."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..auth import CurrentPrincipal
from ..presets import APPS, PRESETS, Ctx, describe, preset_screen, zone

router = APIRouter(prefix="/api/presets", tags=["presets"])


@router.get("")
async def list_presets(request: Request, principal: CurrentPrincipal) -> list[dict]:
    """Every preset, with `connected` telling whether its app is connected yet."""
    ctx = Ctx(request, principal.sub, datetime.now(UTC))
    connected = {app: await ctx.connection(app) is not None for app in APPS}
    return [p | {"connected": connected[p["app"]]} for p in describe()]


class PreviewIn(BaseModel):
    type: str = Field(max_length=40)
    options: dict[str, int] | None = None
    timezone: str | None = Field(default=None, max_length=60)


@router.post("/preview")
async def preview(body: PreviewIn, request: Request, principal: CurrentPrincipal) -> dict:
    if body.type not in PRESETS:
        raise HTTPException(404, "Unknown preset")
    tz = zone(body.timezone, ZoneInfo(request.app.state.settings.default_timezone))
    ctx = Ctx(request, principal.sub, datetime.now(UTC).astimezone(tz))
    return await preset_screen(ctx, {"type": body.type, "options": body.options}, force=True)
