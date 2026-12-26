"""Data items ("sources"): one call to a connection (path + optional JSON selection).
A reader shows one through a screen of type "data" (see feed.py)."""

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from ..auth import CurrentPrincipal
from ..deps import iso, new_id, not_found, now
from ..feed import data_screen, source_data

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
    return {k: doc.get(k) for k in ("name", "connectionId", "path", "select", "refreshSeconds", "maxBytes", "dataset", "fields")} | {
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
