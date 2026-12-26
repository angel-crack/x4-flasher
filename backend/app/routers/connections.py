"""Connections: the person's other apps (Negentropix, MyLife) or any HTTPS API.

Connecting an Auth0 app: POST /{id}/connect (signed in, Bearer) returns the
Auth0 URL and sets a short-lived HttpOnly cookie; Auth0 sends the browser back
to GET /callback, which only finishes when that same browser shows the cookie.
That way nobody can trick you into attaching *your* account to *their* connection.
"""

import logging
import secrets
from datetime import timedelta
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field, field_validator

from ..apps import app_of
from ..auth import CurrentPrincipal
from ..auth0 import Auth0Error, pkce_pair
from ..connectors import ConnectorError, fetch
from ..deps import iso, new_id, not_found, now

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/connections", tags=["connections"])

DEVICES_PAGE = "/#/devices"
BIND_COOKIE = "eink_connect"


PREVIEW_CHARS = 20_000


class ConnectionIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    kind: Literal["auth0", "http"]
    baseUrl: str = Field(min_length=8, max_length=300)
    # auth0: the API identifier (audience) in the tenant, e.g. https://api.negentropix.app
    audience: str = Field(default="", max_length=300)
    # http: an optional fixed header (e.g. X-Api-Key). secret: None keeps the saved one, "" removes it.
    headerName: str = Field(default="", max_length=60, pattern=r"^[A-Za-z0-9-]*$")
    secret: str | None = Field(default=None, max_length=4000)

    @field_validator("baseUrl")
    @classmethod
    def _url(cls, v: str) -> str:
        v = v.strip().rstrip("/")
        if not (v.startswith("https://") or v.startswith("http://")) or "?" in v or "#" in v:
            raise ValueError("Use a URL like https://example.com (no ? or #)")
        return v


class TestIn(BaseModel):
    path: str = Field(default="/", max_length=500)


def public(doc: dict) -> dict:
    return {
        "id": doc["_id"], "app": app_of(doc), "name": doc["name"], "kind": doc["kind"], "baseUrl": doc["baseUrl"],
        "audience": doc.get("audience", ""), "headerName": doc.get("headerName", ""),
        "hasSecret": bool(doc.get("secretSealed")),
        "connected": doc["kind"] == "http" or bool(doc.get("refreshSealed")),
        "connectedAt": iso(doc.get("connectedAt")), "accountEmail": doc.get("accountEmail"),
        "lastError": doc.get("lastError"), "createdAt": iso(doc.get("createdAt")),
    }


async def _get(request: Request, principal, conn_id: str) -> dict:
    doc = await request.app.state.db.connections.find_one({"_id": conn_id, "ownerSub": principal.sub})
    if doc is None:
        raise not_found("Connection not found")
    return doc


def _fields(body: ConnectionIn, box) -> tuple[dict, dict]:
    if body.kind == "auth0" and not body.audience.strip():
        raise HTTPException(422, detail="An Auth0 connection needs the API identifier (audience)")
    set_ = {"name": body.name.strip(), "kind": body.kind, "baseUrl": body.baseUrl,
            "audience": body.audience.strip() if body.kind == "auth0" else "",
            "headerName": body.headerName if body.kind == "http" else "", "updatedAt": now()}
    unset: dict = {}
    if body.kind != "http" or body.secret == "":
        unset["secretSealed"] = ""
    elif body.secret:
        set_["secretSealed"] = box.seal(body.secret)
    return set_, unset


@router.get("")
async def list_connections(request: Request, principal: CurrentPrincipal) -> list[dict]:
    docs = await request.app.state.db.connections.find({"ownerSub": principal.sub}).sort("name", 1).to_list(200)
    return [public(d) for d in docs]


@router.post("", status_code=201)
async def create(body: ConnectionIn, request: Request, principal: CurrentPrincipal) -> dict:
    set_, _ = _fields(body, request.app.state.box)
    doc = {"_id": new_id("con"), "ownerSub": principal.sub, "createdAt": now(), **set_}
    await request.app.state.db.connections.insert_one(doc)
    return public(doc)


@router.put("/{conn_id}")
async def update(conn_id: str, body: ConnectionIn, request: Request, principal: CurrentPrincipal) -> dict:
    old = await _get(request, principal, conn_id)
    set_, unset = _fields(body, request.app.state.box)
    if old["kind"] != body.kind or old.get("audience", "") != set_["audience"]:
        # Another API: the saved authorization no longer applies.
        unset.update(refreshSealed="", accessSealed="", accessExpiresAt="", connectedAt="", accountEmail="")
    update: dict = {"$set": set_}
    if unset:
        update["$unset"] = unset
    db = request.app.state.db
    await db.connections.update_one({"_id": conn_id}, update)
    ids = [d["_id"] for d in await db.sources.find({"connectionId": conn_id}, {"_id": 1}).to_list(500)]
    await db.sourceCache.delete_many({"_id": {"$in": ids}})
    return public(await db.connections.find_one({"_id": conn_id}))


@router.delete("/{conn_id}", status_code=204)
async def delete(conn_id: str, request: Request, principal: CurrentPrincipal) -> None:
    await _get(request, principal, conn_id)
    db = request.app.state.db
    used = await db.sources.find({"ownerSub": principal.sub, "connectionId": conn_id}, {"name": 1}).to_list(50)
    if used:
        names = ", ".join(s["name"] for s in used)
        raise HTTPException(status.HTTP_409_CONFLICT, detail=f"Used by: {names}. Delete those data first.")
    await db.connections.delete_one({"_id": conn_id})


@router.post("/{conn_id}/connect")
async def connect(conn_id: str, request: Request, response: Response, principal: CurrentPrincipal) -> dict:
    """Returns the Auth0 URL to open; the callback stores the refresh token."""
    doc = await _get(request, principal, conn_id)
    if doc["kind"] != "auth0":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Only Auth0 connections are connected this way")
    auth0 = request.app.state.auth0
    if auth0 is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Connecting apps isn't configured on this server (AUTH0_CONNECT_CLIENT_ID)")
    verifier, challenge = pkce_pair()
    state, nonce, bind = secrets.token_urlsafe(24), secrets.token_urlsafe(16), secrets.token_urlsafe(24)
    await request.app.state.db.oauthStates.insert_one({
        "_id": state, "verifier": verifier, "nonce": nonce, "bind": bind, "ownerSub": principal.sub,
        "connectionId": conn_id, "expiresAt": now() + timedelta(minutes=10),
    })
    settings = request.app.state.settings
    response.set_cookie(BIND_COOKIE, bind, max_age=600, httponly=True, secure=settings.public_url.startswith("https://"),
                        samesite="lax", path="/api/connections/callback")
    url = auth0.authorize_url(state=state, challenge=challenge, nonce=nonce, scope="openid email offline_access",
                              audience=doc["audience"])
    return {"url": url}


def _back(**params: str) -> RedirectResponse:
    query = "&".join(f"{k}={quote(v)}" for k, v in params.items())
    r = RedirectResponse(DEVICES_PAGE + ("?" + query if query else ""), status_code=303)
    r.delete_cookie(BIND_COOKIE, path="/api/connections/callback")
    return r


@router.get("/callback", include_in_schema=False)
async def callback(request: Request, state: str = "", code: str = "", error: str = "", error_description: str = ""):
    db = request.app.state.db
    pending = await db.oauthStates.find_one_and_delete({"_id": state}) if state else None
    if pending is None or pending["expiresAt"] <= now():
        return _back(connectError="El enlace de autorización caducó. Pulsa Conectar otra vez.")
    if not secrets.compare_digest(request.cookies.get(BIND_COOKIE, ""), pending["bind"]):
        return _back(connectError="Termina la conexión en el mismo navegador donde pulsaste Conectar.")
    if error or not code:
        return _back(connectError=error_description or error or "Autorización cancelada.")
    auth0 = request.app.state.auth0
    try:
        tokens = await auth0.exchange_code(code, pending["verifier"])
    except Auth0Error as exc:
        log.warning("Connect code exchange failed: %s", exc)
        return _back(connectError=f"Auth0: {exc}")
    if not tokens.get("refresh_token"):
        return _back(connectError="Auth0 no devolvió refresh token: activa Allow Offline Access en esa API.")
    email = None
    if tokens.get("id_token"):
        try:
            claims = await auth0.verify_id_token(tokens["id_token"], pending["nonce"])
            email = claims.get(request.app.state.settings.auth0_email_claim) or claims.get("email")
        except Auth0Error:
            pass
    box = request.app.state.box
    await db.connections.update_one(
        {"_id": pending["connectionId"], "ownerSub": pending["ownerSub"]},
        {"$set": {
            "refreshSealed": box.seal(tokens["refresh_token"]),
            "accessSealed": box.seal(tokens["access_token"]),
            "accessExpiresAt": now() + timedelta(seconds=int(tokens.get("expires_in", 3600))),
            "connectedAt": now(), "accountEmail": email, "lastError": None,
        }, "$unset": {"off": ""}},
    )
    return _back(connected=pending["connectionId"])


@router.post("/{conn_id}/disconnect")
async def disconnect(conn_id: str, request: Request, principal: CurrentPrincipal) -> dict:
    await _get(request, principal, conn_id)
    db = request.app.state.db
    await db.connections.update_one({"_id": conn_id}, {"$unset": {
        "refreshSealed": "", "accessSealed": "", "accessExpiresAt": "", "connectedAt": "", "accountEmail": "",
    }})
    return public(await db.connections.find_one({"_id": conn_id}))


@router.post("/{conn_id}/test")
async def test(conn_id: str, body: TestIn, request: Request, principal: CurrentPrincipal) -> dict:
    """Calls base URL + path right now and shows what came back."""
    doc = await _get(request, principal, conn_id)
    s = request.app.state
    try:
        code, data = await fetch(doc, body.path, db=s.db, http=s.http, auth0=s.auth0, box=s.box, settings=s.settings)
    except ConnectorError as exc:
        return {"ok": False, "error": str(exc)}
    if isinstance(data, str) and len(data) > PREVIEW_CHARS:
        data = data[:PREVIEW_CHARS] + "…"
    return {"ok": code < 400, "status": code, "data": data}
