"""Endpoints the reader itself calls (no Auth0: pairing secret, then device token)."""

import logging
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from ..config import Settings, get_settings
from ..feed import build_feed, sleep_on
from ..connectors import ConnectorError
from ..home import build_home
from ..presets import Ctx
from ..reading import parse_upload, relay, store
from ..tabs import TABS, NotFound, build_item, build_tab
from ..sleep import FORMAT, refresh_seconds, remember_shown, sleep_picture
from ..security import hash_token, new_code, new_token

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/device", tags=["device"])


class PairRequest(BaseModel):
    model: str = Field(default="", max_length=40)
    firmware: str = Field(default="", max_length=60)


@router.post("/pair", status_code=status.HTTP_201_CREATED)
async def start_pairing(body: PairRequest, request: Request, settings: Annotated[Settings, Depends(get_settings)]) -> dict:
    """The reader asks for a code to show on screen, then polls with the secret."""
    db = request.app.state.db
    now = datetime.now(UTC)
    poll_secret = secrets.token_urlsafe(24)
    pairing_id = f"pair_{secrets.token_hex(8)}"
    for _ in range(5):  # codes are unique while they live; retry on the rare clash
        code = new_code()
        try:
            await db.pairings.insert_one({
                "_id": pairing_id, "code": code, "pollSecretHash": hash_token(poll_secret),
                "model": body.model, "firmware": body.firmware,
                "createdAt": now, "expiresAt": now + timedelta(seconds=settings.pairing_ttl_seconds),
            })
            break
        except Exception as exc:  # DuplicateKeyError on code
            if "duplicate key" not in str(exc).lower():
                raise
    else:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Try again")
    return {"pairingId": pairing_id, "code": code, "pollSecret": poll_secret, "expiresIn": settings.pairing_ttl_seconds, "pollSeconds": 5}


@router.get("/pair/{pairing_id}")
async def poll_pairing(pairing_id: str, request: Request, x_pair_secret: Annotated[str, Header()]) -> dict:
    db = request.app.state.db
    p = await db.pairings.find_one({"_id": pairing_id})
    if not p or p["expiresAt"] < datetime.now(UTC) or not secrets.compare_digest(p["pollSecretHash"], hash_token(x_pair_secret)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Pairing not found or expired")
    if not p.get("deviceToken"):
        return {"status": "pending"}
    # The token is handed over exactly once; only its hash stays (on the device).
    await db.pairings.delete_one({"_id": pairing_id})
    return {"status": "paired", "deviceId": p["deviceId"], "token": p["deviceToken"]}


async def current_device(request: Request, authorization: Annotated[str | None, Header()] = None) -> dict:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing device token")
    token = authorization.split(" ", 1)[1].strip()
    device = await request.app.state.db.devices.find_one({"tokenHash": hash_token(token)})
    if not device:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Unknown device token")
    return device


@router.get("/feed")
async def feed(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    device: Annotated[dict, Depends(current_device)],
    x_firmware: Annotated[str | None, Header()] = None,
    x_battery: Annotated[int | None, Header()] = None,
) -> dict:
    now = datetime.now(UTC)
    seen = {"lastSeenAt": now}
    if x_firmware:
        seen["firmware"] = x_firmware[:60]
    if x_battery is not None and 0 <= x_battery <= 100:
        seen["battery"] = x_battery
    await request.app.state.db.devices.update_one({"_id": device["_id"]}, {"$set": seen})
    return await build_feed(request, device, settings, now)


@router.get("/home")
async def home(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    device: Annotated[dict, Depends(current_device)],
    x_firmware: Annotated[str | None, Header()] = None,
    x_battery: Annotated[int | None, Header()] = None,
) -> dict:
    """The hub UI's start screen (Hoy) and its Trabajo / Vida tabs; see home.py."""
    now = datetime.now(UTC)
    seen = {"lastSeenAt": now}
    if x_firmware:
        seen["firmware"] = x_firmware[:60]
    if x_battery is not None and 0 <= x_battery <= 100:
        seen["battery"] = x_battery
    await request.app.state.db.devices.update_one({"_id": device["_id"]}, {"$set": seen})
    return await build_home(request, device, settings, now)


async def _seen(request: Request, device: dict, now: datetime, firmware: str | None, battery: int | None) -> None:
    seen: dict = {"lastSeenAt": now}
    if firmware:
        seen["firmware"] = firmware[:60]
    if battery is not None and 0 <= battery <= 100:
        seen["battery"] = battery
    await request.app.state.db.devices.update_one({"_id": device["_id"]}, {"$set": seen})


@router.get("/tab/{name}")
async def tab(
    name: str,
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    device: Annotated[dict, Depends(current_device)],
    tenant: str = "all",
    x_firmware: Annotated[str | None, Header()] = None,
    x_battery: Annotated[int | None, Header()] = None,
) -> dict:
    """The hub UI's Trabajo / Vida tab as typed blocks; see tabs.py."""
    if name not in TABS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown tab")
    now = datetime.now(UTC)
    await _seen(request, device, now, x_firmware, x_battery)
    return await build_tab(request, device, settings, now, name, tenant[:64])


@router.get("/item/{kind}/{item_id}")
async def item(
    kind: str,
    item_id: str,
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    device: Annotated[dict, Depends(current_device)],
) -> dict:
    """One ticket (with its GCI), task or event for a detail screen, from the person's own tenants."""
    if kind not in ("ticket", "task", "event"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown kind")
    try:
        return await build_item(request, device, settings, datetime.now(UTC), kind, item_id[:64])
    except NotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found") from None
    except ConnectorError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None


@router.get("/ticket/{item_id}")
async def ticket(
    item_id: str,
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    device: Annotated[dict, Depends(current_device)],
) -> dict:
    return await item("ticket", item_id, request, settings, device)


@router.post("/reading-sessions")
async def reading_sessions(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    device: Annotated[dict, Depends(current_device)],
) -> dict:
    """Finished reading sessions from the reader (retries are harmless: ids are unique).
    They are relayed to MyLife right away when possible, else on a later upload. Sessions
    that don't validate are skipped, not refused with the batch (see parse_upload)."""
    try:
        sessions, skipped = parse_upload(await request.body())
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None
    if skipped:
        log.info("Reading upload: skipped %d invalid session(s)", skipped)
    stored = await store(request.app.state.db, device["ownerSub"], device["_id"], sessions)
    relayed = await relay(Ctx(request, device["ownerSub"], datetime.now(UTC)))
    return {"received": len(sessions) + skipped, "stored": stored, "skipped": skipped, "relayed": relayed}


@router.get("/sleep-image")
async def sleep_image(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    device: Annotated[dict, Depends(current_device)],
    battery: int | None = None,
    if_none_match: Annotated[str | None, Header()] = None,
    x_firmware: Annotated[str | None, Header()] = None,
) -> Response:
    """The sleep screen as raw 1-bit pixels (format in sleep.py). 304 when unchanged;
    204 when the sleep screen is off. X-Refresh-Seconds says when to ask again."""
    now = datetime.now(UTC)
    battery = battery if battery is not None and 0 <= battery <= 100 else None
    seen: dict = {"lastSeenAt": now}
    if x_firmware:
        seen["firmware"] = x_firmware[:60]
    if battery is not None:
        seen["battery"] = battery
    await request.app.state.db.devices.update_one({"_id": device["_id"]}, {"$set": seen})

    headers = {"X-Refresh-Seconds": str(refresh_seconds(device)), "Cache-Control": "no-store"}
    if not sleep_on(device):
        return Response(status_code=204, headers=headers)
    pic = await sleep_picture(request, device, settings, now, battery)
    refresh = refresh_seconds(device, pic["changeAt"], now)
    headers["X-Refresh-Seconds"] = str(refresh)
    headers["ETag"] = f'"{pic["etag"]}"'
    await remember_shown(request.app.state.db, device, pic, if_none_match or "", via="wifi", battery=battery, refresh=refresh, now=now)
    if if_none_match and if_none_match.strip().strip('"') == pic["etag"]:
        return Response(status_code=304, headers=headers)
    headers["X-Image-Format"] = FORMAT
    return Response(pic["bits"], media_type="application/octet-stream", headers=headers)


def issue_device_token() -> tuple[str, str]:
    token = new_token("eink")
    return token, hash_token(token)
