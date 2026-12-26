"""Calling the user's other apps on their behalf.

A connection is either:
- `auth0`: an API in the same Auth0 tenant (Negentropix, MyLife). The user
  authorizes it once from the web; we keep the refresh token (encrypted) and get
  short-lived access tokens from it, so the calls run as that user.
- `http`: any HTTPS API, optionally with a fixed header (e.g. an API key).
"""

import asyncio
import ipaddress
import json
import logging
import socket
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

import httpx

from .auth0 import Auth0Client, Auth0Error
from .config import Settings
from .secrets_box import SecretBox

log = logging.getLogger(__name__)

MAX_RESPONSE_BYTES = 512 * 1024
_locks: dict[str, asyncio.Lock] = {}


class ConnectorError(Exception):
    """A problem worth showing to the user (and to the device, per source)."""


def join_url(base_url: str, path: str) -> str:
    path = path.strip() or "/"
    if not path.startswith("/") or "://" in path or path.startswith("//"):
        raise ConnectorError("The path must start with / (e.g. /api/health)")
    return base_url.rstrip("/") + path


async def check_target(url: str, settings: Settings) -> None:
    """Production only talks to public HTTPS hosts: the server shares a private
    network with MongoDB and other services that must stay unreachable."""
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise ConnectorError("Only http(s) URLs are supported")
    if settings.allow_private_targets:
        return
    if parts.scheme != "https":
        raise ConnectorError("Only https URLs are allowed")
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ConnectorError(f"Can't resolve {parts.hostname}") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise ConnectorError(f"{parts.hostname} resolves to a private address")


async def access_headers(conn: dict, db, auth0: Auth0Client | None, box: SecretBox) -> dict[str, str]:
    if conn["kind"] == "http":
        if conn.get("secretSealed") and conn.get("headerName"):
            value = box.open(conn["secretSealed"])
            if value is None:
                raise ConnectorError("The saved key can't be read anymore; enter it again")
            return {conn["headerName"]: value}
        return {}

    # auth0: reuse the access token while it lasts, otherwise refresh it.
    lock = _locks.setdefault(conn["_id"], asyncio.Lock())
    async with lock:
        fresh = await db.connections.find_one({"_id": conn["_id"]}) or conn
        now = datetime.now(UTC)
        if fresh.get("accessSealed") and fresh.get("accessExpiresAt") and fresh["accessExpiresAt"] > now + timedelta(seconds=60):
            token = box.open(fresh["accessSealed"])
            if token:
                return {"Authorization": f"Bearer {token}"}
        if not fresh.get("refreshSealed"):
            raise ConnectorError("Not connected yet: press Connect in the web")
        refresh_token = box.open(fresh["refreshSealed"])
        if refresh_token is None or auth0 is None:
            raise ConnectorError("The saved authorization can't be used; press Connect again")
        try:
            tok = await auth0.refresh(refresh_token)
        except Auth0Error as exc:
            await db.connections.update_one({"_id": conn["_id"]}, {"$set": {"lastError": f"Auth0: {exc}"}})
            raise ConnectorError(f"Auth0 refused the saved authorization ({exc}); press Connect again") from exc
        update = {
            "accessSealed": box.seal(tok["access_token"]),
            "accessExpiresAt": now + timedelta(seconds=int(tok.get("expires_in", 3600))),
        }
        if tok.get("refresh_token"):  # rotation: the old one is now spent
            update["refreshSealed"] = box.seal(tok["refresh_token"])
        await db.connections.update_one({"_id": conn["_id"]}, {"$set": update})
        return {"Authorization": f"Bearer {tok['access_token']}"}


async def fetch(conn: dict, path: str, *, db, http: httpx.AsyncClient, auth0: Auth0Client | None, box: SecretBox,
                settings: Settings, max_bytes: int = MAX_RESPONSE_BYTES, method: str = "GET",
                json_body: object = None) -> tuple[int, object]:
    """GET (or `method` with a JSON body) base_url + path. Returns (HTTP status, parsed JSON or text)."""
    if conn.get("off"):
        raise ConnectorError(f"{conn.get('name', 'La app')} está apagada en Conexiones")
    url = join_url(conn["baseUrl"], path)
    await check_target(url, settings)
    headers = {"Accept": "application/json", "User-Agent": "x4-cloud/1"}
    headers.update(await access_headers(conn, db, auth0, box))
    try:
        async with http.stream(method, url, headers=headers, json=json_body, timeout=settings.fetch_timeout_seconds,
                               follow_redirects=False) as r:
            body = b""
            async for chunk in r.aiter_bytes():
                body += chunk
                if len(body) > max_bytes:
                    raise ConnectorError(f"Response larger than {max_bytes // 1024} KB")
            status, ctype = r.status_code, r.headers.get("content-type", "")
    except httpx.HTTPError as exc:
        raise ConnectorError(f"Request failed ({exc.__class__.__name__})") from exc
    if conn["kind"] == "auth0" and status == 401:
        # Token revoked or expired early: drop it so the next call refreshes.
        await db.connections.update_one({"_id": conn["_id"]}, {"$unset": {"accessSealed": "", "accessExpiresAt": ""}})
    text = body.decode("utf-8", errors="replace")
    if "json" in ctype:
        try:
            return status, json.loads(text)
        except ValueError:
            pass
    return status, text


def select(data: object, pointer: str) -> object:
    """A JSON Pointer (RFC 6901), e.g. /items/0/title. Empty means everything."""
    if not pointer:
        return data
    if not pointer.startswith("/"):
        raise ConnectorError("The selection must start with / (e.g. /items)")
    cur = data
    for raw in pointer.split("/")[1:]:
        key = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, list):
            try:
                cur = cur[int(key)]
            except (ValueError, IndexError) as exc:
                raise ConnectorError(f"Selection: no item {key!r}") from exc
        elif isinstance(cur, dict):
            if key not in cur:
                raise ConnectorError(f"Selection: no field {key!r}")
            cur = cur[key]
        else:
            raise ConnectorError(f"Selection: can't go into {key!r}")
    return cur
