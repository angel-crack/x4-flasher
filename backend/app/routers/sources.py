"""Data items ("sources"): one call to a connection (path + optional JSON selection).
A reader shows one through a screen of type "data" (see feed.py)."""

from datetime import datetime
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from ..auth import CurrentPrincipal
from ..deps import iso, new_id, not_found, now
from ..charts import SIZES as CHART_SIZES
from ..compute import Recipe, inputs_of, to_table
from ..config import Settings, get_settings
from ..feed import MAX_DEPTH, calculate, data_screen, read_inputs, source_data
from ..sleep import png_url
from ..widgets import Data, Widget, draw_safely

router = APIRouter(prefix="/api/sources", tags=["sources"])


MAX_BYTES = 65_536


class SourceField(BaseModel):
    """A field kept from each record, and how to write it (see feed.format_value)."""
    key: str = Field(min_length=1, max_length=60)
    label: str = Field(min_length=1, max_length=60)
    type: str = Field(default="text", max_length=20)


class SourceIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    connectionId: str = Field(min_length=1, max_length=40)
    path: str = Field(min_length=1, max_length=500, pattern=r"^/")
    # JSON Pointer to keep only part of the answer, e.g. /items
    select: str = Field(default="", max_length=200, pattern=r"^(/.*)?$")
    refreshSeconds: int = Field(default=300, ge=30, le=86_400)
    # The X4 has little RAM: refuse answers bigger than this (after the selection).
    maxBytes: int = Field(default=8_192, ge=256, le=MAX_BYTES)
    # Data from an app's catalog (see apps.py): which one, and the fields chosen.
    dataset: str | None = Field(default=None, max_length=60)
    fields: list[SourceField] = Field(default_factory=list, max_length=40)


def public(doc: dict) -> dict:
    return {k: doc.get(k) for k in ("name", "connectionId", "path", "select", "refreshSeconds", "maxBytes", "dataset", "fields", "from", "steps")} | {
        "id": doc["_id"], "createdAt": iso(doc.get("createdAt")),
    }


async def _get(request: Request, principal, source_id: str) -> dict:
    doc = await request.app.state.db.sources.find_one({"_id": source_id, "ownerSub": principal.sub})
    if doc is None:
        raise not_found("Data source not found")
    return doc


async def _check_connection(request: Request, principal, conn_id: str) -> None:
    if not await request.app.state.db.connections.find_one({"_id": conn_id, "ownerSub": principal.sub}, {"_id": 1}):
        raise HTTPException(422, detail="Unknown connection")


@router.get("")
async def list_sources(request: Request, principal: CurrentPrincipal) -> list[dict]:
    docs = await request.app.state.db.sources.find({"ownerSub": principal.sub}).sort("name", 1).to_list(500)
    return [public(d) for d in docs]


@router.post("", status_code=201)
async def create(body: SourceIn, request: Request, principal: CurrentPrincipal) -> dict:
    await _check_connection(request, principal, body.connectionId)
    doc = {"_id": new_id("src"), "ownerSub": principal.sub, "rev": 1, "createdAt": now(), **body.model_dump()}
    await request.app.state.db.sources.insert_one(doc)
    return public(doc)


@router.put("/{source_id}")
async def update(source_id: str, body: SourceIn, request: Request, principal: CurrentPrincipal) -> dict:
    await _get(request, principal, source_id)
    await _check_connection(request, principal, body.connectionId)
    db = request.app.state.db
    # rev invalidates the cached answer (another path or selection).
    await db.sources.update_one({"_id": source_id}, {"$set": {**body.model_dump(), "updatedAt": now()}, "$inc": {"rev": 1}})
    return public(await db.sources.find_one({"_id": source_id}))


@router.delete("/{source_id}", status_code=204)
async def delete(source_id: str, request: Request, principal: CurrentPrincipal) -> None:
    await _get(request, principal, source_id)
    db = request.app.state.db
    used = await db.sources.find({"ownerSub": principal.sub, "$or": [{"from": source_id}, {"steps.sourceId": source_id}]}, {"name": 1}).to_list(20)
    if used:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Lo usa {', '.join('«' + s['name'] + '»' for s in used)}. Elimina antes ese cálculo.")
    await db.sources.delete_one({"_id": source_id})
    await db.sourceCache.delete_one({"_id": source_id})
    # Screens that showed it go away too.
    await db.devices.update_many({"ownerSub": principal.sub}, {"$pull": {"settings.screens": {"type": "data", "sourceId": source_id}}})


@router.post("/{source_id}/preview")
async def preview(source_id: str, request: Request, principal: CurrentPrincipal) -> dict:
    """Fetched now: the data and the screen a reader would draw from it."""
    source = await _get(request, principal, source_id)
    result = await source_data(request, source, force=True)
    return result | {"screen": data_screen({"type": "data", "sourceId": source_id}, result)}


# --- calculated data (see compute.py) ---------------------------------------------------------

SettingsDep = Annotated[Settings, Depends(get_settings)]
SAMPLE = 20


class DerivedIn(Recipe):
    name: str = Field(min_length=1, max_length=60)


async def _calculate(request: Request, principal, recipe: Recipe, settings: Settings):
    steps = [s.model_dump() for s in recipe.steps]
    inputs = await read_inputs(request, principal.sub, inputs_of(recipe.source, steps))
    return inputs, *calculate(recipe.source, steps, inputs, datetime.now(ZoneInfo(settings.default_timezone)))


@router.post("/compute")
async def compute(body: Recipe, request: Request, principal: CurrentPrincipal, settings: SettingsDep) -> dict:
    """Unsaved steps, tried with the data of now: what comes out and the fields each step can use."""
    inputs, table, stages, wrong = await _calculate(request, principal, body, settings)
    seen = {i: to_table(r["data"], r.get("fields")) if r["ok"] else None for i, r in inputs.items()}
    return {
        "inputs": {i: {"name": inputs[i]["name"], "total": len(t.rows) if t else 0, "fields": t.fields if t else []} for i, t in seen.items()},
        "stages": stages, "fields": table.fields if table else [], "rows": table.rows[:SAMPLE] if table else [],
        "total": len(table.rows) if table else 0, "record": bool(table and table.record),
        "error": wrong[1] if wrong else None, "step": wrong[0] if wrong else None,
    }


async def _derived_doc(body: DerivedIn, request: Request, principal, settings: Settings, own_id: str | None = None) -> dict:
    db, steps = request.app.state.db, [s.model_dump() for s in body.steps]
    # Never made from itself, nor from too long a chain.
    level, depth = inputs_of(body.source, steps), 1
    while level:
        if own_id in level:
            raise HTTPException(422, "Un dato no puede calcularse a partir de sí mismo")
        if depth > MAX_DEPTH:
            raise HTTPException(422, "Demasiados datos encadenados")
        found = await db.sources.find({"_id": {"$in": level}, "ownerSub": principal.sub, "from": {"$ne": None}}, {"from": 1, "steps": 1}).to_list(100)
        level, depth = [i for s in found for i in inputs_of(s["from"], s["steps"])], depth + 1
    _, _, _, wrong = await _calculate(request, principal, body, settings)
    if wrong:
        raise HTTPException(422, wrong[1] if wrong[0] is None else f"Paso {wrong[0] + 1}: {wrong[1]}")
    return {"name": body.name.strip(), "from": body.source, "steps": steps}


@router.post("/derived", status_code=201)
async def create_derived(body: DerivedIn, request: Request, principal: CurrentPrincipal, settings: SettingsDep) -> dict:
    doc = {"_id": new_id("src"), "ownerSub": principal.sub, "rev": 1, "createdAt": now(), **await _derived_doc(body, request, principal, settings)}
    await request.app.state.db.sources.insert_one(doc)
    return public(doc)


@router.put("/derived/{source_id}")
async def update_derived(source_id: str, body: DerivedIn, request: Request, principal: CurrentPrincipal, settings: SettingsDep) -> dict:
    if not (await _get(request, principal, source_id)).get("from"):
        raise HTTPException(422, "Ese dato no es un cálculo")
    db = request.app.state.db
    await db.sources.update_one({"_id": source_id}, {"$set": {**await _derived_doc(body, request, principal, settings, source_id), "updatedAt": now()}, "$inc": {"rev": 1}})
    return public(await db.sources.find_one({"_id": source_id}))


# --- seeing one drawn --------------------------------------------------------------------------

@router.get("/{source_id}/fields")
async def fields(source_id: str, request: Request, principal: CurrentPrincipal) -> dict:
    """What a widget can be fed with from this data."""
    r = await source_data(request, await _get(request, principal, source_id))
    t = to_table(r["data"], r.get("fields")) if r["ok"] else None
    return {"fields": t.fields if t else [], "total": len(t.rows) if t else 0, "record": bool(t and t.record), "error": r.get("error")}


@router.post("/{source_id}/picture")
async def picture(source_id: str, body: Widget, request: Request, principal: CurrentPrincipal, settings: SettingsDep) -> dict:
    """A data widget exactly as the reader would draw it, before it is in any design."""
    r = await source_data(request, await _get(request, principal, source_id))
    w = body.model_dump(exclude_none=True) | {"type": "data", "sourceId": source_id}
    if w["style"] not in CHART_SIZES:
        w["style"] = "list"
    return {"png": png_url(draw_safely(w, Data(datetime.now(ZoneInfo(settings.default_timezone)), sources={source_id: r})))}
