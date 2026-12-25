"""The person's saved sleep-screen designs: named, sorted in categories, usable on any of their readers.

A reader in use keeps its own copy of the widgets (`settings.sleep.layout`, with
the `designId` it came from), so drawing its picture needs nothing else; saving
a design refreshes the copies.
"""

import hashlib
import json

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator, model_validator

from ..auth import CurrentPrincipal
from ..deps import iso, new_id, now
from ..widgets import MAX_WIDGETS, OUTSIDE, Rotation, Widget, check_fit

router = APIRouter(prefix="/api/designs", tags=["designs"])

MAX_DESIGNS = 40


def _clean(v: str | None) -> str | None:
    return " ".join(v.split()) if isinstance(v, str) else v


class DesignIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    category: str = Field(default="", max_length=40)
    rotation: Rotation = 0
    widgets: list[Widget] = Field(min_length=1, max_length=MAX_WIDGETS)

    _tidy = field_validator("name", "category", mode="before")(_clean)

    @model_validator(mode="after")
    def inside(self) -> "DesignIn":
        check_fit(self.widgets, self.rotation)
        return self


class DesignPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    category: str | None = Field(default=None, max_length=40)
    rotation: Rotation | None = None
    widgets: list[Widget] | None = Field(default=None, min_length=1, max_length=MAX_WIDGETS)

    _tidy = field_validator("name", "category", mode="before")(_clean)


def public(d: dict) -> dict:
    return {"id": d["_id"], "name": d["name"], "category": d.get("category", ""), "rotation": d.get("rotation", 0), "widgets": d["widgets"], "updatedAt": iso(d.get("updatedAt"))}


async def owned_design(request: Request, owner: str, design_id: str) -> dict:
    d = await request.app.state.db.sleepDesigns.find_one({"_id": design_id, "ownerSub": owner})
    if not d:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ese diseño ya no existe.")
    return d


async def all_designs(request: Request, owner: str) -> list[dict]:
    """The library. A design saved on a reader before there was one joins it here."""
    db = request.app.state.db
    old = db.devices.find({"ownerSub": owner, "settings.sleep.layout.widgets.0": {"$exists": True}, "settings.sleep.layout.designId": {"$exists": False}})
    async for dev in old:
        ws = dev["settings"]["sleep"]["layout"]["widgets"]
        # The id comes from the content, so two visits at once add it only once.
        key = "dsg_" + hashlib.sha256(json.dumps([dev["_id"], ws], sort_keys=True).encode()).hexdigest()[:16]
        await db.sleepDesigns.update_one({"_id": key}, {"$setOnInsert": {
            "ownerSub": owner, "name": f"Diseño de {dev.get('name') or 'mi lector'}"[:60], "category": "", "rotation": dev["settings"]["sleep"]["layout"].get("rotation", 0), "widgets": ws, "createdAt": now(), "updatedAt": now()}}, upsert=True)
        await db.devices.update_one({"_id": dev["_id"], "settings.sleep.layout.widgets": ws}, {"$set": {"settings.sleep.layout.designId": key}})
    return await db.sleepDesigns.find({"ownerSub": owner}).sort([("category", 1), ("name", 1)]).to_list(MAX_DESIGNS * 2)


@router.get("")
async def list_designs(request: Request, principal: CurrentPrincipal) -> list[dict]:
    return [public(d) for d in await all_designs(request, principal.sub)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create(body: DesignIn, request: Request, principal: CurrentPrincipal) -> dict:
    db = request.app.state.db
    if await db.sleepDesigns.count_documents({"ownerSub": principal.sub}) >= MAX_DESIGNS:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Caben {MAX_DESIGNS} diseños: borra alguno primero.")
    doc = {"_id": new_id("dsg"), "ownerSub": principal.sub, **body.model_dump(exclude_none=True), "createdAt": now(), "updatedAt": now()}
    await db.sleepDesigns.insert_one(doc)
    return public(doc)


@router.patch("/{design_id}")
async def update(design_id: str, body: DesignPatch, request: Request, principal: CurrentPrincipal) -> dict:
    """Changes a design; readers using it get the new widgets on their next wake."""
    d = await owned_design(request, principal.sub, design_id)
    db, changes = request.app.state.db, body.model_dump(exclude_none=True) | {"updatedAt": now()}
    if "widgets" in changes or "rotation" in changes:
        full = d | changes
        try:
            check_fit([Widget(**w) for w in full["widgets"]], full.get("rotation", 0))
        except ValueError as e:
            raise HTTPException(422, OUTSIDE) from e
    await db.sleepDesigns.update_one({"_id": design_id}, {"$set": changes})
    if "widgets" in changes or "rotation" in changes:
        await db.devices.update_many({"ownerSub": principal.sub, "settings.sleep.layout.designId": design_id},
                                     {"$set": {"settings.sleep.layout.widgets": full["widgets"], "settings.sleep.layout.rotation": full.get("rotation", 0)}})
    return public(d | changes)


@router.delete("/{design_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove(design_id: str, request: Request, principal: CurrentPrincipal) -> None:
    await owned_design(request, principal.sub, design_id)
    db = request.app.state.db
    used = await db.devices.find_one({"ownerSub": principal.sub, "settings.sleep.layout.designId": design_id, "settings.sleep.layout.on": True}, {"name": 1})
    if used:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Lo está usando «{used.get('name') or 'un lector'}». Cambia antes su pantalla.")
    # A reader that has it switched off must not bring it back to the library.
    await db.devices.update_many({"ownerSub": principal.sub, "settings.sleep.layout.designId": design_id}, {"$unset": {"settings.sleep.layout": ""}})
    await db.sleepDesigns.delete_one({"_id": design_id})
