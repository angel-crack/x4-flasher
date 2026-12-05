"""Connections, data items and data screens, against a real MongoDB.

Runs when TEST_MONGO_URI is set. Outgoing HTTP (Auth0, connected APIs) goes to
an httpx MockTransport; sign-in is dev mode (X-Dev-User).
"""

import json
import os
import time
import uuid
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from pymongo import MongoClient

from tests.test_api import ME, OTHER, pair

MONGO_URI = os.environ.get("TEST_MONGO_URI")
pytestmark = pytest.mark.skipif(not MONGO_URI, reason="set TEST_MONGO_URI to run API tests against MongoDB")

DOMAIN = "tenant.example.auth0.com"


class FakeWorld:
    """Auth0 plus two remote APIs, answering on a mock transport."""

    def __init__(self):
        self.calls: list[httpx.Request] = []
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.refresh_count = 0
        self.nonce = ""

    def id_token(self) -> str:
        now = int(time.time())
        claims = {"sub": "auth0|me", "aud": "connect-id", "iss": f"https://{DOMAIN}/", "iat": now, "exp": now + 600,
                  "nonce": self.nonce, "https://negentropix.app/email": "me@example.com"}
        return jwt.encode(claims, self.key, algorithm="RS256", headers={"kid": "k1"})

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        url = str(request.url)
        if url == f"https://{DOMAIN}/.well-known/jwks.json":
            jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
            return httpx.Response(200, json={"keys": [jwk | {"kid": "k1", "use": "sig", "alg": "RS256"}]})
        if url == f"https://{DOMAIN}/oauth/token":
            form = parse_qs(request.content.decode())
            if form["client_secret"] != ["connect-secret"]:
                return httpx.Response(401, json={"error": "access_denied"})
            if form["grant_type"] == ["authorization_code"]:
                return httpx.Response(200, json={"access_token": "at-1", "expires_in": 3600, "refresh_token": "rt-1", "id_token": self.id_token()})
            if form["grant_type"] == ["refresh_token"]:
                self.refresh_count += 1
                if form["refresh_token"] != [f"rt-{self.refresh_count}"]:
                    return httpx.Response(403, json={"error": "invalid_grant", "error_description": "Unknown or invalid refresh token."})
                return httpx.Response(200, json={"access_token": f"at-{self.refresh_count + 1}", "expires_in": 3600,
                                                 "refresh_token": f"rt-{self.refresh_count + 1}"})
        if url.startswith("https://api.example.com/"):
            if request.headers.get("authorization", "").startswith("Bearer at-"):
                return httpx.Response(200, json={"token": request.headers["authorization"][7:],
                                                 "items": [{"title": "Ticket A"}, {"title": "Ticket B"}]})
            return httpx.Response(401, json={"detail": "no"})
        if url.startswith("https://open.example.com/"):
            if url.endswith("/big"):
                return httpx.Response(200, json={"blob": "x" * 20_000})
            return httpx.Response(200, json={"temp": 21, "key": request.headers.get("x-api-key")})
        return httpx.Response(404)


@pytest.fixture
def world():
    return FakeWorld()


@pytest.fixture
def client(monkeypatch, tmp_path, world):
    db_name = f"eink_test_{uuid.uuid4().hex[:8]}"
    (tmp_path / "index.html").write_text("<!doctype html><title>eink</title>")
    for k, v in {
        "ENVIRONMENT": "test", "AUTH_MODE": "dev", "MONGO_URI": MONGO_URI, "MONGO_DB": db_name,
        "ALLOWED_EMAILS": "me@example.com,other@example.com", "STATIC_DIR": str(tmp_path),
        "TOKEN_KEY": Fernet.generate_key().decode(), "ALLOW_PRIVATE_TARGETS": "true", "PUBLIC_URL": "http://testserver",
        "AUTH0_DOMAIN": DOMAIN, "AUTH0_CONNECT_CLIENT_ID": "connect-id", "AUTH0_CONNECT_CLIENT_SECRET": "connect-secret",
    }.items():
        monkeypatch.setenv(k, v)
    from app.config import get_settings
    from app.main import create_app

    get_settings.cache_clear()
    app = create_app()
    app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(world.handler))
    with TestClient(app) as c:
        yield c
    get_settings.cache_clear()
    MongoClient(MONGO_URI).drop_database(db_name)


def http_connection(c, **extra):
    body = {"name": "Weather", "kind": "http", "baseUrl": "https://open.example.com/", "headerName": "X-Api-Key", "secret": "k123"} | extra
    r = c.post("/api/connections", json=body, headers=ME)
    assert r.status_code == 201, r.text
    return r.json()


def test_config_says_connect_is_enabled(client):
    assert client.get("/api/config").json()["connectEnabled"] is True


def test_http_connection_secret_is_write_only(client):
    conn = http_connection(client)
    assert conn["baseUrl"] == "https://open.example.com" and conn["hasSecret"] and "secret" not in conn
    r = client.post(f"/api/connections/{conn['id']}/test", json={"path": "/now"}, headers=ME).json()
    assert r == {"ok": True, "status": 200, "data": {"temp": 21, "key": "k123"}}
    keep = {"name": "W2", "kind": "http", "baseUrl": "https://open.example.com", "headerName": "X-Api-Key"}
    assert client.put(f"/api/connections/{conn['id']}", json=keep, headers=ME).json()["hasSecret"]
    assert not client.put(f"/api/connections/{conn['id']}", json=keep | {"secret": ""}, headers=ME).json()["hasSecret"]


def test_bad_urls_paths_and_isolation(client):
    assert client.post("/api/connections", json={"name": "x", "kind": "http", "baseUrl": "ftp://a.b"}, headers=ME).status_code == 422
    assert client.post("/api/connections", json={"name": "x", "kind": "auth0", "baseUrl": "https://a.b"}, headers=ME).status_code == 422
    conn = http_connection(client)
    r = client.post(f"/api/connections/{conn['id']}/test", json={"path": "https://evil.example/"}, headers=ME).json()
    assert r["ok"] is False and "path" in r["error"]
    assert client.get("/api/connections", headers=OTHER).json() == []
    assert client.post(f"/api/connections/{conn['id']}/test", json={"path": "/"}, headers=OTHER).status_code == 404


def test_data_screens_in_the_feed(client, world):
    conn = http_connection(client)
    temp = client.post("/api/sources", json={"name": "Temp", "connectionId": conn["id"], "path": "/now", "select": "/temp", "refreshSeconds": 60}, headers=ME)
    assert temp.status_code == 201, temp.text
    temp = temp.json()
    big = client.post("/api/sources", json={"name": "Big", "connectionId": conn["id"], "path": "/big", "maxBytes": 1024}, headers=ME).json()
    whole = client.post("/api/sources", json={"name": "Todo", "connectionId": conn["id"], "path": "/now"}, headers=ME).json()

    pv = client.post(f"/api/sources/{temp['id']}/preview", headers=ME).json()
    assert pv["data"] == 21 and pv["screen"]["lines"] == ["21"]

    device, token = pair(client)
    # A data screen must point at one of my data items.
    bad = {"settings": {"screens": [{"type": "data"}]}}
    assert client.patch(f"/api/devices/{device['id']}", json=bad, headers=ME).status_code == 422
    screens = [{"type": "status"}, {"type": "data", "sourceId": temp["id"], "title": "Afuera"},
               {"type": "data", "sourceId": big["id"]}, {"type": "data", "sourceId": whole["id"]}]
    assert client.patch(f"/api/devices/{device['id']}", json={"settings": {"screens": screens}}, headers=ME).status_code == 200
    assert client.patch(f"/api/devices/{device['id']}", json={"settings": {"screens": screens}}, headers=OTHER).status_code == 404

    auth = {"Authorization": f"Bearer {token}"}
    feed = client.get("/api/device/feed", headers=auth).json()
    _, t, b, w = feed["screens"]
    assert t == {"type": "data", "app": "", "title": "Afuera", "lines": ["21"], "data": 21}
    assert b["error"] and "selection" in b["error"] and b["lines"][0].startswith("No se pudo")
    assert w["lines"] == ["temp: 21", "key: k123"]

    # Cached: reading again within refreshSeconds makes no outgoing call.
    n = len(world.calls)
    client.get("/api/device/feed", headers=auth)
    assert len(world.calls) == n
    # Editing the data item invalidates its cache.
    client.put(f"/api/sources/{temp['id']}", json={"name": "Temp", "connectionId": conn["id"], "path": "/now", "select": "/key"}, headers=ME)
    assert client.get(f"/api/devices/{device['id']}/feed", headers=ME).json()["screens"][1]["data"] == "k123"

    # A connection in use can't be deleted; deleting a data item drops its screens.
    assert client.delete(f"/api/connections/{conn['id']}", headers=ME).status_code == 409
    client.delete(f"/api/sources/{big['id']}", headers=ME)
    left = client.get("/api/devices", headers=ME).json()[0]["settings"]["screens"]
    assert [s.get("sourceId") for s in left] == [None, temp["id"], whole["id"]]


def test_to_lines():
    from app.feed import to_lines

    assert to_lines([{"title": "A"}, {"name": "B"}, {"x": 1, "y": [1]}, 3]) == ["• A", "• B", "• x: 1", "• 3"]
    assert to_lines({"a": None, "b": True, "c": [1, 2]}) == ["a: —", "b: sí", "c: 2 elementos"]
    assert to_lines("x\ny") == ["x", "y"]
    assert len(to_lines(list(range(100)))) == 40
    assert to_lines("z" * 500)[0].endswith("…")


# --- Auth0: connecting Negentropix / MyLife ----------------------------------------

def start_connect(c, world, conn_id):
    r = c.post(f"/api/connections/{conn_id}/connect", headers=ME)
    assert r.status_code == 200, r.text
    q = parse_qs(urlsplit(r.json()["url"]).query)
    assert q["client_id"] == ["connect-id"] and q["code_challenge_method"] == ["S256"]
    assert q["redirect_uri"] == ["http://testserver/api/connections/callback"] and "offline_access" in q["scope"][0]
    world.nonce = q["nonce"][0]
    return q


def test_auth0_connection_refreshes_and_rotates(client, world):
    conn = client.post("/api/connections", json={"name": "Negentropix", "kind": "auth0", "baseUrl": "https://api.example.com", "audience": "https://api.example.com"}, headers=ME).json()
    assert conn["connected"] is False
    assert client.post(f"/api/connections/{conn['id']}/test", json={"path": "/me"}, headers=ME).json()["ok"] is False

    q = start_connect(client, world, conn["id"])
    assert q["audience"] == ["https://api.example.com"]
    cb = client.get(f"/api/connections/callback?state={q['state'][0]}&code=abc", follow_redirects=False)
    assert cb.status_code == 303 and cb.headers["location"] == f"/#/devices?connected={conn['id']}"
    listed = client.get("/api/connections", headers=ME).json()[0]
    assert listed["connected"] and listed["accountEmail"] == "me@example.com"
    # The state works once.
    again = client.get(f"/api/connections/callback?state={q['state'][0]}&code=abc", follow_redirects=False)
    assert "connectError" in again.headers["location"]

    r = client.post(f"/api/connections/{conn['id']}/test", json={"path": "/me"}, headers=ME).json()
    assert r["ok"] and r["data"]["token"] == "at-1"
    db = MongoClient(MONGO_URI)[client.app.state.settings.mongo_db]
    for expected in ("at-2", "at-3"):  # expired access token → refresh, storing the rotated refresh token
        db.connections.update_one({"_id": conn["id"]}, {"$unset": {"accessExpiresAt": ""}})
        r = client.post(f"/api/connections/{conn['id']}/test", json={"path": "/me"}, headers=ME).json()
        assert r["data"]["token"] == expected
    assert world.refresh_count == 2

    src = client.post("/api/sources", json={"name": "Tickets", "connectionId": conn["id"], "path": "/tickets", "select": "/items"}, headers=ME).json()
    assert client.post(f"/api/sources/{src['id']}/preview", headers=ME).json()["screen"]["lines"] == ["• Ticket A", "• Ticket B"]

    assert client.post(f"/api/connections/{conn['id']}/disconnect", headers=ME).json()["connected"] is False


def test_callback_needs_the_same_browser(client, world):
    conn = client.post("/api/connections", json={"name": "N", "kind": "auth0", "baseUrl": "https://api.example.com", "audience": "https://api.example.com"}, headers=ME).json()
    q = start_connect(client, world, conn["id"])
    client.cookies.clear()  # another browser (e.g. a link someone sent you)
    cb = client.get(f"/api/connections/callback?state={q['state'][0]}&code=abc", follow_redirects=False)
    assert "connectError" in cb.headers["location"]
    assert client.get("/api/connections", headers=ME).json()[0]["connected"] is False
