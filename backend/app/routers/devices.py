"""Managing readers from the web app (signed-in person)."""

import secrets
import zlib
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator, model_validator

from ..auth import CurrentPrincipal
from .. import pages, widgets as designer
from ..config import Settings, get_settings
from ..feed import SCREEN_TYPES, build_feed, sleep_on
from ..presets import PRESETS, clean_options
from ..sleep import DEFAULT_REFRESH_MINUTES, MAX_BLOCKS, REFRESH_CHOICES, from_bits, png_url, reader_footer, sleep_picture
from ..security import normalize_code
from .designs import all_designs, owned_design, public as public_design
from .device import issue_device_token

router = APIRouter(prefix="/api/devices", tags=["devices"])


def public(d: dict) -> dict:
    return {
        "id": d["_id"], "name": d.get("name", ""), "model": d.get("model", ""), "firmware": d.get("firmware", ""),
        "battery": d.get("battery"), "createdAt": d.get("createdAt"), "lastSeenAt": d.get("lastSeenAt"),
        "settings": d.get("settings") or {},
    }


async def owned(request: Request, principal, device_id: str) -> dict:
    d = await request.app.state.db.devices.find_one({"_id": device_id, "ownerSub": principal.sub})
    if not d:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Device not found")
    return d


@router.get("")
async def list_devices(request: Request, principal: CurrentPrincipal) -> list[dict]:
    cur = request.app.state.db.devices.find({"ownerSub": principal.sub}).sort("createdAt", 1)
    return [public(d) async for d in cur]


@router.get("/screen-types")
async def screen_types(principal: CurrentPrincipal) -> list[dict]:
    return [{"type": k, "label": v} for k, v in SCREEN_TYPES.items()]


class ClaimRequest(BaseModel):
    code: str = Field(min_length=4, max_length=20)
    name: str = Field(default="Mi X4 Pro", max_length=60)


@router.post("/claim", status_code=status.HTTP_201_CREATED)
async def claim(body: ClaimRequest, request: Request, principal: CurrentPrincipal) -> dict:
    """Links the reader showing `code` to the signed-in person."""
    db = request.app.state.db
    now = datetime.now(UTC)
    p = await db.pairings.find_one({"code": normalize_code(body.code), "expiresAt": {"$gt": now}, "deviceId": {"$exists": False}})
    if not p:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Código no válido o caducado. Pide uno nuevo en el lector.")
    token, token_hash = issue_device_token()
    device = {
        "_id": f"dev_{secrets.token_hex(8)}", "ownerSub": principal.sub, "name": body.name.strip() or "Mi X4 Pro",
        "model": p.get("model", ""), "firmware": p.get("firmware", ""), "tokenHash": token_hash,
        "createdAt": now, "lastSeenAt": None, "settings": {},
    }
    # Claim atomically so two people typing the same code can't both get it.
    res = await db.pairings.update_one(
        {"_id": p["_id"], "deviceId": {"$exists": False}},
        {"$set": {"deviceId": device["_id"], "deviceToken": token}},
    )
    if res.modified_count != 1:
        raise HTTPException(status.HTTP_409_CONFLICT, "Ese código ya se usó.")
    await db.devices.insert_one(device)
    return public(device)


class Screen(BaseModel):
    type: str = Field(max_length=40)
    title: str | None = Field(default=None, max_length=80)
    body: str | None = Field(default=None, max_length=4000)
    # type "data": which data item it shows.
    sourceId: str | None = Field(default=None, max_length=40)
    # Ready-made screens: their settings (e.g. {"limit": 5}), see presets.py.
    options: dict[str, int] | None = None
    # Also drawn on the sleep screen (at most 4, see sleep.py).
    sleep: bool | None = None

    @field_validator("type")
    @classmethod
    def known(cls, v: str) -> str:
        if v not in SCREEN_TYPES:
            raise ValueError(f"unknown screen type {v}")
        return v

    @model_validator(mode="after")
    def tidy(self) -> "Screen":
        preset = PRESETS.get(self.type)
        self.options = clean_options(preset, self.options) if preset and preset.options else None
        return self


class SleepLayout(BaseModel):
    """The person's own design of the sleep screen; kept while `on` is false."""
    on: bool = True
    designId: str | None = Field(default=None, max_length=40)  # see designs.py
    rotation: designer.Rotation = 0
    widgets: list[designer.Widget] = Field(default_factory=list, max_length=designer.MAX_WIDGETS)

    @model_validator(mode="after")
    def inside(self) -> "SleepLayout":
        designer.check_fit(self.widgets, self.rotation)
        return self


class SleepSettings(BaseModel):
    layout: SleepLayout | None = None
    enabled: bool = False
    refreshMinutes: int = DEFAULT_REFRESH_MINUTES

    @field_validator("refreshMinutes")
    @classmethod
    def choice(cls, v: int) -> int:
        if v not in REFRESH_CHOICES:
            raise ValueError(f"refreshMinutes must be one of {REFRESH_CHOICES}")
        return v


class DeviceSettings(BaseModel):
    refreshMinutes: int | None = Field(default=None, ge=1, le=1440)
    timezone: str | None = Field(default=None, max_length=60)
    screens: list[Screen] | None = Field(default=None, max_length=20)
    sleep: SleepSettings | None = None

    @model_validator(mode="after")
    def few_sleep_blocks(self) -> "DeviceSettings":
        if self.screens and sum(1 for s in self.screens if s.sleep) > MAX_BLOCKS:
            raise ValueError(f"En reposo caben {MAX_BLOCKS} pantallas como máximo")
        return self


class DevicePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    settings: DeviceSettings | None = None


async def _check_data_screens(request: Request, principal, screens: list[Screen]) -> None:
    ids = {sc.sourceId for sc in screens if sc.type == "data"}
    if None in ids:
        raise HTTPException(422, "Elige qué dato muestra cada pantalla de tipo dato.")
    found = {d["_id"] for d in await request.app.state.db.sources.find({"_id": {"$in": list(ids)}, "ownerSub": principal.sub}, {"_id": 1}).to_list(50)}
    if ids - found:
        raise HTTPException(422, "Una pantalla usa un dato que no existe.")


@router.patch("/{device_id}")
async def update(device_id: str, body: DevicePatch, request: Request, principal: CurrentPrincipal) -> dict:
    d = await owned(request, principal, device_id)
    if body.settings is not None and body.settings.screens is not None:
        await _check_data_screens(request, principal, body.settings.screens)
    changes: dict = {}
    if body.name is not None:
        changes["name"] = body.name.strip()
    if body.settings is not None:
        before = d.get("settings") or {}
        merged = {**before, **body.settings.model_dump(exclude_none=True)}
        # Saving other sleep settings must not lose the design.
        if "sleep" in merged and "layout" not in merged["sleep"] and (kept := (before.get("sleep") or {}).get("layout")):
            merged["sleep"]["layout"] = kept
        changes["settings"] = merged
    if changes:
        await request.app.state.db.devices.update_one({"_id": device_id}, {"$set": changes})
        d.update(changes)
    return public(d)


@router.delete("/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove(device_id: str, request: Request, principal: CurrentPrincipal) -> None:
    """Forgets the reader; its token stops working immediately."""
    await owned(request, principal, device_id)
    await request.app.state.db.devices.delete_one({"_id": device_id})
    await request.app.state.db.sleepShown.delete_one({"_id": device_id})


@router.get("/{device_id}/feed")
async def preview(device_id: str, request: Request, principal: CurrentPrincipal, settings: Annotated[Settings, Depends(get_settings)]) -> dict:
    """Exactly what the reader would get now (doesn't touch lastSeenAt)."""
    return await build_feed(request, await owned(request, principal, device_id), settings, datetime.now(UTC))


@router.get("/{device_id}/sleep-shown")
async def sleep_shown(device_id: str, request: Request, principal: CurrentPrincipal,
                      settings: Annotated[Settings, Depends(get_settings)]) -> dict:
    """What the reader has on its panel while it sleeps: the last picture it was given, not a
    new drawing. `live: false` = it hasn't asked for one yet, so this is how it would look."""
    d = await owned(request, principal, device_id)
    layout = ((d.get("settings") or {}).get("sleep") or {}).get("layout") or {}
    design = await request.app.state.db.sleepDesigns.find_one({"_id": layout.get("designId"), "ownerSub": principal.sub}, {"name": 1}) if layout.get("on") else None
    about = {"design": (design or {}).get("name"), "custom": bool(layout.get("on"))}
    if not sleep_on(d):
        return {"on": False, **about}
    now = datetime.now(UTC)
    s = await request.app.state.db.sleepShown.find_one({"_id": device_id})
    if not s:
        pic = await sleep_picture(request, d, settings, now, d.get("battery"), preview=True)
        return {"on": True, **about, "live": False, "png": pic["png"], "rotation": pic.get("rotation", 0)}
    img = from_bits(zlib.decompress(s["bits"]))
    due = s["contactAt"] + timedelta(seconds=s["refreshSeconds"])
    return {"on": True, **about, "live": True, "png": png_url(designer.turn(reader_footer(img, s["via"], s["battery"]), s.get("rotation", 0))), "rotation": s.get("rotation", 0), "via": s["via"],
            "sentAt": s["sentAt"], "contactAt": s["contactAt"], "nextAt": due, "confirmed": s["confirmed"],
            # One missed wake can be bad luck; after that the reader itself says "Unsync".
            "late": now > due + timedelta(seconds=max(s["refreshSeconds"], 300))}


def _now(d: dict, settings: Settings) -> datetime:
    return datetime.now(ZoneInfo((d.get("settings") or {}).get("timezone") or settings.default_timezone))


@router.get("/{device_id}/sleep-design")
async def sleep_design(device_id: str, request: Request, principal: CurrentPrincipal,
                       settings: Annotated[Settings, Depends(get_settings)]) -> dict:
    """All the designer needs to start: the saved designs, the one in use, the widgets there are and the templates."""
    d = await owned(request, principal, device_id)
    designs = await all_designs(request, principal.sub)
    d = await owned(request, principal, device_id)  # again: joining the library may have named its design
    layout = ((d.get("settings") or {}).get("sleep") or {}).get("layout") or {}
    return {"on": bool(layout.get("on")), "designId": layout.get("designId"), "designs": [public_design(x) for x in designs],
            "templates": designer.TEMPLATES, "grid": {"cols": designer.COLS, "rows": designer.ROWS, "cell": designer.CELL},
            "catalog": await designer.catalog(request, principal.sub, _now(d, settings))}


@router.post("/{device_id}/sleep-gallery")
async def sleep_gallery(device_id: str, request: Request, principal: CurrentPrincipal,
                        settings: Annotated[Settings, Depends(get_settings)]) -> dict:
    """Every saved design and template drawn with today's data: {"designs": {id: PNG}, "templates": {name: PNG}}."""
    d = await owned(request, principal, device_id)
    designs = await all_designs(request, principal.sub)
    data = await designer.load(request, principal.sub, [w for x in designs + designer.TEMPLATES for w in x["widgets"]], _now(d, settings))

    def small(x: dict) -> str:
        r = x.get("rotation", 0)
        return png_url(designer.turn(designer.compose(x["widgets"], data, r), r), 2)

    return {"designs": {x["_id"]: small(x) for x in designs}, "templates": {t["name"]: small(t) for t in designer.TEMPLATES}}


class UseIn(BaseModel):
    """The design to show, or none for the automatic screen."""
    designId: str | None = Field(default=None, max_length=40)


@router.post("/{device_id}/sleep-use")
async def sleep_use(device_id: str, body: UseIn, request: Request, principal: CurrentPrincipal) -> dict:
    """Puts a saved design on the reader (its next wake shows it) and turns the sleep screen on."""
    d = await owned(request, principal, device_id)
    sleep = {"refreshMinutes": DEFAULT_REFRESH_MINUTES, "enabled": False, **((d.get("settings") or {}).get("sleep") or {})}
    if body.designId:
        design = await owned_design(request, principal.sub, body.designId)
        sleep |= {"enabled": True, "layout": {"on": True, "designId": design["_id"], "rotation": design.get("rotation", 0), "widgets": design["widgets"]}}
    elif sleep.get("layout"):
        sleep["layout"] = {**sleep["layout"], "on": False}
    d["settings"] = {**(d.get("settings") or {}), "sleep": sleep}
    await request.app.state.db.devices.update_one({"_id": device_id}, {"$set": {"settings.sleep": sleep}})
    return public(d)


class DraftIn(BaseModel):
    widgets: list[designer.Widget] = Field(max_length=designer.MAX_WIDGETS)


@router.post("/{device_id}/sleep-draft")
async def sleep_draft(device_id: str, body: DraftIn, request: Request, principal: CurrentPrincipal,
                      settings: Annotated[Settings, Depends(get_settings)]) -> dict:
    """Each widget of an unsaved design drawn with the person's data, exactly as the reader would get it."""
    d = await owned(request, principal, device_id)
    ws = [w.model_dump(exclude_none=True) for w in body.widgets]
    data = await designer.load(request, principal.sub, ws, _now(d, settings))
    return {"pictures": {w["id"]: png_url(designer.draw_safely(w, data)) for w in ws}, "habits": [h["name"] for h in data.habits]}


class PageIn(BaseModel):
    screen: Screen
    page: int = Field(default=1, ge=1, le=20)
    total: int = Field(default=1, ge=1, le=20)


@router.post("/{device_id}/page-preview")
async def page_preview(device_id: str, body: PageIn, request: Request, principal: CurrentPrincipal,
                       settings: Annotated[Settings, Depends(get_settings)]) -> dict:
    """An unsaved page of "Pantallas eink" with today's data, as the reader draws it."""
    d = await owned(request, principal, device_id)
    d = {**d, "settings": {**(d.get("settings") or {}), "screens": [body.screen.model_dump(exclude_none=True)]}}
    feed = await build_feed(request, d, settings, datetime.now(UTC))
    return {"png": png_url(pages.render(feed["screens"][0], body.page, body.total))}


class SleepPreviewIn(BaseModel):
    """Unsaved settings from the dialog; missing ones fall back to the saved ones."""
    screens: list[Screen] | None = Field(default=None, max_length=20)


@router.post("/{device_id}/sleep-preview")
async def sleep_preview(device_id: str, body: SleepPreviewIn, request: Request, principal: CurrentPrincipal,
                        settings: Annotated[Settings, Depends(get_settings)]) -> dict:
    """The sleep image as a PNG (data URL) for the web, from the dialog's current choices."""
    d = await owned(request, principal, device_id)
    if body.screens is not None:
        await _check_data_screens(request, principal, body.screens)
        d = {**d, "settings": {**(d.get("settings") or {}), "screens": [s.model_dump(exclude_none=True) for s in body.screens]}}
    pic = await sleep_picture(request, d, settings, datetime.now(UTC), d.get("battery"), preview=True)
    return {"png": pic["png"], "blocks": pic["count"]}

