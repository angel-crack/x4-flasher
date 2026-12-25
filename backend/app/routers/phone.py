"""The owner's phone as the reader's Bluetooth bridge (see ble.py)."""

import base64
import binascii
import json
import logging
import zlib
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from ..auth import ReadingPrincipal
from ..ble import ack_mac, auth_mac, ble_key, kid, put_mac
from ..config import Settings, get_settings
from ..feed import sleep_on
from ..home import build_home
from ..presets import Ctx
from ..reading import parse_upload, relay, store
from ..sleep import refresh_seconds, remember_shown, sleep_picture
from ..tabs import build_tab

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/phone", tags=["phone"])

HEX = r"^[0-9a-f]+$"


async def _device(request: Request, owner: str, key_id: str) -> dict:
    """The person's own reader with this key id (404 for anyone else's)."""
    async for d in request.app.state.db.devices.find({"ownerSub": owner, "tokenHash": {"$exists": True}}):
        if kid(d["tokenHash"]) == key_id:
            return d
    raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown reader")


@router.get("/devices")
async def devices(principal: ReadingPrincipal, request: Request) -> list[dict]:
    """The person's readers, with the key id each one shows over Bluetooth."""
    out = []
    async for d in request.app.state.db.devices.find({"ownerSub": principal.sub, "tokenHash": {"$exists": True}}):
        seen = d.get("lastSeenAt")
        out.append({"id": d["_id"], "name": d.get("name", ""), "kid": kid(d["tokenHash"]),
                    "lastSeenAt": seen.replace(tzinfo=UTC).isoformat() if isinstance(seen, datetime) else None,
                    "battery": d.get("battery")})
    return out


class AuthIn(BaseModel):
    kid: str = Field(min_length=16, max_length=16, pattern=HEX)
    nonce: str = Field(min_length=32, max_length=32, pattern=HEX)


@router.post("/auth")
async def auth(body: AuthIn, principal: ReadingPrincipal, request: Request) -> dict:
    """The MAC that lets the phone talk to the reader for this one connection (its nonce)."""
    d = await _device(request, principal.sub, body.kid)
    return {"deviceId": d["_id"], "name": d.get("name", ""), "mac": auth_mac(ble_key(d["tokenHash"]), body.nonce)}


class SyncIn(BaseModel):
    kid: str = Field(min_length=16, max_length=16, pattern=HEX)
    nonce: str = Field(min_length=32, max_length=32, pattern=HEX)
    n: int = Field(default=0, ge=0, le=1000)           # sessions in the reader's batch (what it drops on the ack)
    body64: str = Field(default="", max_length=200_000)  # the batch exactly as the reader sent it, base64
    etag: str = Field(default="", max_length=80)        # the sleep picture the reader has
    battery: int | None = Field(default=None, ge=0, le=100)
    firmware: str = Field(default="", max_length=60)


@router.post("/sync")
async def sync(body: SyncIn, principal: ReadingPrincipal, request: Request,
               settings: Annotated[Settings, Depends(get_settings)]) -> dict:
    """Stores the reader's sessions and answers with what to write back to it, each with its MAC:

        {"stored", "skipped", "relayed", "ack": {"n", "mac"} | null,
         "payloads": [{"what": "home" | "trabajo" | "vida" | "sleep" | "meta", "body": "<json>", "mac"}]}
    """
    d = await _device(request, principal.sub, body.kid)
    key = ble_key(d["tokenHash"])
    now = datetime.now(UTC)
    db = request.app.state.db
    seen: dict = {"lastSeenAt": now, "lastSync": {"via": "bluetooth", "at": now}}
    if body.firmware:
        seen["firmware"] = body.firmware[:60]
    if body.battery is not None:
        seen["battery"] = body.battery
    await db.devices.update_one({"_id": d["_id"]}, {"$set": seen})

    stored = skipped = relayed = 0
    ack = None
    if body.n:
        try:
            sessions, skipped = parse_upload(base64.b64decode(body.body64, validate=True))
        except (ValueError, binascii.Error):
            sessions = None  # a damaged batch: the reader drops it like a refused upload
        if sessions:
            stored = await store(db, d["ownerSub"], d["_id"], sessions)
            relayed = await relay(Ctx(request, d["ownerSub"], now))
        ack = {"n": body.n, "mac": ack_mac(key, body.nonce, body.n)}

    payloads: dict[str, dict] = {}
    try:
        payloads["home"] = await build_home(request, d, settings, now)
        for name in ("trabajo", "vida"):
            payloads[name] = await build_tab(request, d, settings, now, name, "all")
    except Exception:
        log.exception("Phone sync: building the reader's screens failed")
    payloads["sleep"] = await _sleep(request, d, settings, now, body)
    payloads["meta"] = {"now": int(now.timestamp())}

    out = []
    for what, value in payloads.items():
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
        out.append({"what": what, "body": text, "mac": put_mac(key, body.nonce, what, text)})
    return {"stored": stored, "skipped": skipped, "relayed": relayed, "ack": ack, "payloads": out}


async def _sleep(request: Request, d: dict, settings: Settings, now: datetime, body: SyncIn) -> dict:
    """{"on": false} | {"on", "refresh", "etag"[, "z"]}: z (base64 zlib of the 1-bit picture)
    only when it differs from the reader's."""
    refresh = refresh_seconds(d)
    if not sleep_on(d):
        return {"on": False, "refresh": refresh}
    try:
        pic = await sleep_picture(request, d, settings, now, body.battery)
    except Exception:
        log.exception("Phone sync: sleep picture failed")
        return {"on": True, "refresh": refresh, "etag": body.etag}
    refresh = refresh_seconds(d, pic["changeAt"], now)
    await remember_shown(request.app.state.db, d, pic, body.etag, via="bluetooth", battery=body.battery, refresh=refresh, now=now)
    etag = f'"{pic["etag"]}"'
    out = {"on": True, "refresh": refresh, "etag": etag}
    if body.etag.strip().strip('"') != pic["etag"]:
        out["z"] = base64.b64encode(zlib.compress(pic["bits"], 9)).decode()
    return out

