"""The Negentropix Systems apps in the web: on or off, and what each one can bring.

    GET  /api/apps                               the apps, on or off
    PUT  /api/apps/{key} {on}                    turn on / off; {connectionId} back means "authorize it first"
    GET  /api/apps/{key}/catalog                 what the app says it has
    POST /api/apps/{key}/catalog/{id}/preview    your data right now, with the chosen parameters
    POST /api/apps/{key}/catalog/{id}/save       keep it as one of "Tus datos"
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from ..apps import APPS, app_connection, app_url, dataset_path, is_on, is_soon, json_size, read_catalog, read_dataset
from ..auth import CurrentPrincipal
from ..config import Settings, get_settings
from ..connectors import ConnectorError
from ..deps import new_id, not_found, now
from .sources import MAX_BYTES, SourceField, public

router = APIRouter(prefix="/api/apps", tags=["apps"])
SettingsDep = Annotated[Settings, Depends(get_settings)]
PREVIEW_ITEMS = 20


class OnIn(BaseModel):
    on: bool


class DatasetIn(BaseModel):
    params: dict[str, int | str] = Field(default_factory=dict, max_length=8)


class SaveIn(DatasetIn):
    name: str = Field(min_length=1, max_length=60)
    fields: list[str] = Field(min_length=1, max_length=40)


def _known(key: str) -> dict:
    if key not in APPS:
        raise not_found("Esa app no existe")
    return APPS[key]


def _view(key: str, conn: dict | None, settings: Settings) -> dict:
    return {
        "key": key, "name": APPS[key]["name"], "description": APPS[key]["description"], "soon": is_soon(key, settings), "on": is_on(conn),
        "authorized": bool(conn and conn.get("refreshSealed")), "connectionId": conn["_id"] if conn else None,
        "account": (conn or {}).get("accountEmail"), "lastError": (conn or {}).get("lastError") if is_on(conn) else None,
    }


@router.get("")
async def list_apps(request: Request, principal: CurrentPrincipal, settings: SettingsDep) -> list[dict]:
    db = request.app.state.db
    return [_view(key, await app_connection(db, principal.sub, key), settings) for key in APPS]


@router.put("/{key}")
async def switch(key: str, body: OnIn, request: Request, principal: CurrentPrincipal, settings: SettingsDep) -> dict:
    """Off keeps the authorization, so turning it on again is one click; meanwhile nothing is read from it."""
    app, db = _known(key), request.app.state.db
    if is_soon(key, settings):
        raise HTTPException(status.HTTP_409_CONFLICT, f"{app['name']} todavía no está disponible")
    conn = await app_connection(db, principal.sub, key)
    if conn is None and body.on:
        conn = {"_id": new_id("con"), "ownerSub": principal.sub, "createdAt": now(), "name": app["name"], "kind": "auth0",
                "baseUrl": app_url(key, settings), "audience": app["audience"], "headerName": ""}
        await db.connections.insert_one(conn)
    if conn is not None:
        await db.connections.update_one({"_id": conn["_id"]}, {"$unset": {"off": ""}} if body.on else {"$set": {"off": True}})
        ids = [s["_id"] for s in await db.sources.find({"connectionId": conn["_id"]}, {"_id": 1}).to_list(500)]
        await db.sourceCache.delete_many({"_id": {"$in": ids}})
    return _view(key, await app_connection(db, principal.sub, key), settings)


async def _on(request: Request, principal, key: str) -> dict:
    app = _known(key)
    conn = await app_connection(request.app.state.db, principal.sub, key)
    if not is_on(conn):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Enciende {app['name']} primero")
    return conn


async def _dataset(request: Request, key: str, conn: dict, dataset_id: str):
    try:
        found = await read_catalog(request, key, conn)
    except ConnectorError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    d = next((d for d in found if d.id == dataset_id), None)
    if d is None:
        raise not_found("Ese conjunto de datos ya no está en el catálogo")
    return d


@router.get("/{key}/catalog")
async def catalog(key: str, request: Request, principal: CurrentPrincipal) -> dict:
    conn = await _on(request, principal, key)
    try:
        return {"datasets": [d.model_dump() for d in await read_catalog(request, key, conn)]}
    except ConnectorError as exc:
        return {"datasets": [], "error": str(exc)}


@router.post("/{key}/catalog/{dataset_id}/preview")
async def preview(key: str, dataset_id: str, body: DatasetIn, request: Request, principal: CurrentPrincipal, settings: SettingsDep) -> dict:
    conn = await _on(request, principal, key)
    d = await _dataset(request, key, conn, dataset_id)
    try:
        data = await read_dataset(request, key, conn, d, dataset_path(d, body.params, settings.default_timezone))
    except ConnectorError as exc:
        return {"error": str(exc)}
    items = data if isinstance(data, list) else [data]
    return {"items": items[:PREVIEW_ITEMS], "total": len(items)}


@router.post("/{key}/catalog/{dataset_id}/save", status_code=201)
async def save(key: str, dataset_id: str, body: SaveIn, request: Request, principal: CurrentPrincipal, settings: SettingsDep) -> dict:
    conn = await _on(request, principal, key)
    d = await _dataset(request, key, conn, dataset_id)
    fields = [SourceField(**f.model_dump(include={"key", "label", "type"})).model_dump() for f in d.fields if f.key in body.fields]
    if not fields:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Elige al menos un campo")
    path = dataset_path(d, body.params, settings.default_timezone)
    try:
        data = await read_dataset(request, key, conn, d, path)
    except ConnectorError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    doc = {"_id": new_id("src"), "ownerSub": principal.sub, "rev": 1, "createdAt": now(), "name": body.name.strip(), "connectionId": conn["_id"],
           "path": path, "select": "/items" if d.shape == "list" else "/item", "refreshSeconds": 300,
           "maxBytes": min(MAX_BYTES, max(8192, json_size(data) * 2)), "dataset": d.id, "fields": fields}
    await request.app.state.db.sources.insert_one(doc)
    return public(doc)
