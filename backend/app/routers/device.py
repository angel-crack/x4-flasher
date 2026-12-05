"""Endpoints the reader itself calls (no Auth0: pairing secret, then device token)."""

import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from ..config import Settings, get_settings
from ..feed import build_feed, sleep_on
from ..home import build_home
from ..sleep import FORMAT, sleep_picture, sleep_settings
from ..security import hash_token, new_code, new_token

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

    sl = sleep_settings(device)
    headers = {"X-Refresh-Seconds": str(sl["refreshMinutes"] * 60), "Cache-Control": "no-store"}
    if not sleep_on(device):
        return Response(status_code=204, headers=headers)
    pic = await sleep_picture(request, device, settings, now, battery)
    headers["ETag"] = f'"{pic["etag"]}"'
    if if_none_match and if_none_match.strip().strip('"') == pic["etag"]:
        return Response(status_code=304, headers=headers)
    headers["X-Image-Format"] = FORMAT
    return Response(pic["bits"], media_type="application/octet-stream", headers=headers)


def issue_device_token() -> tuple[str, str]:
    token = new_token("eink")
    return token, hash_token(token)
