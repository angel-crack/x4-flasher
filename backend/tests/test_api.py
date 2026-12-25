"""End-to-end API checks against a real MongoDB.

Runs when TEST_MONGO_URI is set, e.g.
TEST_MONGO_URI="mongodb://localhost:27018/?directConnection=true"; skipped otherwise.
"""

import os
import uuid

import pytest
from fastapi.testclient import TestClient
from pymongo import MongoClient

MONGO_URI = os.environ.get("TEST_MONGO_URI")
pytestmark = pytest.mark.skipif(not MONGO_URI, reason="set TEST_MONGO_URI to run API tests against MongoDB")

ME = {"X-Dev-User": "me@example.com"}
OTHER = {"X-Dev-User": "other@example.com"}


@pytest.fixture
def client(monkeypatch, tmp_path):
    db_name = f"eink_test_{uuid.uuid4().hex[:8]}"
    (tmp_path / "index.html").write_text("<!doctype html><title>eink</title>")
    for k, v in {
        "ENVIRONMENT": "test", "AUTH_MODE": "dev", "MONGO_URI": MONGO_URI, "MONGO_DB": db_name,
        "ALLOWED_EMAILS": "me@example.com,other@example.com", "STATIC_DIR": str(tmp_path),
    }.items():
        monkeypatch.setenv(k, v)
    from app.config import get_settings
    from app.main import create_app

    get_settings.cache_clear()
    with TestClient(create_app()) as c:
        yield c
    get_settings.cache_clear()
    MongoClient(MONGO_URI).drop_database(db_name)


def pair(client, name="Lector"):
    start = client.post("/api/device/pair", json={"model": "x4-pro", "firmware": "crossink 1.6.1"})
    assert start.status_code == 201
    s = start.json()
    poll = lambda: client.get(f"/api/device/pair/{s['pairingId']}", headers={"X-Pair-Secret": s["pollSecret"]})
    assert poll().json() == {"status": "pending"}
    claimed = client.post("/api/devices/claim", json={"code": s["code"].lower(), "name": name}, headers=ME)
    assert claimed.status_code == 201, claimed.text
    done = poll().json()
    assert done["status"] == "paired" and done["token"].startswith("eink_")
    assert poll().status_code == 404  # handed over once
    return claimed.json(), done["token"]


def test_health_and_static(client):
    assert client.get("/api/health").json() == {"ok": True}
    assert "eink" in client.get("/").text
    assert client.get("/api/config").json()["authMode"] == "dev"


def test_pairing_and_feed(client):
    device, token = pair(client)
    assert device["model"] == "x4-pro" and device["name"] == "Lector"
    feed = client.get("/api/device/feed", headers={"Authorization": f"Bearer {token}", "X-Firmware": "crossink 1.6.2", "X-Battery": "87"})
    assert feed.status_code == 200
    f = feed.json()
    assert f["v"] == 1 and f["device"]["id"] == device["id"] and f["screens"][0]["type"] == "status"
    listed = client.get("/api/devices", headers=ME).json()
    assert listed[0]["firmware"] == "crossink 1.6.2" and listed[0]["battery"] == 87 and listed[0]["lastSeenAt"]


def test_bad_codes_and_tokens(client):
    assert client.post("/api/devices/claim", json={"code": "ZZZZZZ"}, headers=ME).status_code == 404
    assert client.get("/api/device/feed").status_code == 401
    assert client.get("/api/device/feed", headers={"Authorization": "Bearer eink_nope"}).status_code == 401
    s = client.post("/api/device/pair", json={}).json()
    assert client.get(f"/api/device/pair/{s['pairingId']}", headers={"X-Pair-Secret": "wrong"}).status_code == 404
    client.post("/api/devices/claim", json={"code": s["code"]}, headers=ME)
    assert client.post("/api/devices/claim", json={"code": s["code"]}, headers=OTHER).status_code == 404


def test_settings_preview_isolation_and_delete(client):
    device, token = pair(client)
    patch = {"name": "Mesa", "settings": {"refreshMinutes": 30, "screens": [{"type": "text", "title": "Hola", "body": "a\nb"}, {"type": "life.money"}]}}
    r = client.patch(f"/api/devices/{device['id']}", json=patch, headers=ME)
    assert r.status_code == 200 and r.json()["name"] == "Mesa"
    assert client.patch(f"/api/devices/{device['id']}", json={"settings": {"screens": [{"type": "nope"}]}}, headers=ME).status_code == 422
    f = client.get(f"/api/devices/{device['id']}/feed", headers=ME).json()
    assert f["refreshMinutes"] == 30 and f["screens"][0]["lines"] == ["a", "b"] and f["screens"][1]["type"] == "life.money"
    # Other people can't see or touch it.
    assert client.get("/api/devices", headers=OTHER).json() == []
    assert client.patch(f"/api/devices/{device['id']}", json={"name": "x"}, headers=OTHER).status_code == 404
    assert client.delete(f"/api/devices/{device['id']}", headers=OTHER).status_code == 404
    assert client.delete(f"/api/devices/{device['id']}", headers=ME).status_code == 204
    assert client.get("/api/device/feed", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_stranger_is_refused(client):
    assert client.get("/api/devices", headers={"X-Dev-User": "stranger@example.com"}).status_code == 403


def _png_bits(url):
    import base64
    import io

    from PIL import Image

    from app.sleep import to_bits
    return to_bits(Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))))


def test_sleep_image(client):
    device, token = pair(client)
    assert client.get(f"/api/devices/{device['id']}/sleep-shown", headers=ME).json() == {"on": False, "design": None, "custom": False}
    auth = {"Authorization": f"Bearer {token}"}
    # Off by default: 204, the reader goes back to its normal sleep screen.
    r = client.get("/api/device/sleep-image", headers=auth)
    assert r.status_code == 204 and r.headers["X-Refresh-Seconds"] == "300"
    assert client.get("/api/device/sleep-image").status_code == 401

    screens = [{"type": "text", "title": "Hola", "body": "a\nb", "sleep": True}, {"type": "status"}]
    r = client.patch(f"/api/devices/{device['id']}", json={"settings": {"screens": screens, "sleep": {"enabled": True, "refreshMinutes": 15}}}, headers=ME)
    assert r.status_code == 200, r.text
    feed = client.get("/api/device/feed", headers=auth).json()
    assert feed["sleep"] == {"enabled": True, "refreshSeconds": 900}

    r = client.get("/api/device/sleep-image?battery=87", headers=auth)
    assert r.status_code == 200 and len(r.content) == 48000
    assert r.headers["X-Image-Format"] == "1bpp-msb-480x800" and r.headers["X-Refresh-Seconds"] == "900"
    etag = r.headers["ETag"]
    # The web shows those same pixels (but the footer, which the reader draws itself).
    shown = client.get(f"/api/devices/{device['id']}/sleep-shown", headers=ME).json()
    assert shown["live"] and shown["via"] == "wifi" and not shown["confirmed"] and not shown["late"]
    assert _png_bits(shown["png"])[:766 * 60] == r.content[:766 * 60]
    assert client.get(f"/api/devices/{device['id']}/sleep-shown", headers=OTHER).status_code == 404
    assert any(r.content) and not all(b == 0xFF for b in r.content)  # some ink, mostly paper
    # Same data → 304; new data → new image.
    assert client.get("/api/device/sleep-image?battery=85", headers={**auth, "If-None-Match": etag}).status_code == 304
    again = client.get(f"/api/devices/{device['id']}/sleep-shown", headers=ME).json()
    assert again["confirmed"] and again["sentAt"] == shown["sentAt"] and again["contactAt"] > shown["contactAt"]
    assert client.get("/api/devices", headers=ME).json()[0]["battery"] == 85
    screens[0]["body"] = "c"
    client.patch(f"/api/devices/{device['id']}", json={"settings": {"screens": screens, "sleep": {"enabled": True}}}, headers=ME)
    # Saved in the web but not fetched yet: the panel still has the old picture.
    assert client.get(f"/api/devices/{device['id']}/sleep-shown", headers=ME).json()["png"] == again["png"]
    r = client.get("/api/device/sleep-image?battery=85", headers={**auth, "If-None-Match": etag})
    assert r.status_code == 200 and r.headers["ETag"] != etag

    # Preview (owner only) of unsaved screens, as a PNG.
    p = client.post(f"/api/devices/{device['id']}/sleep-preview", json={"screens": screens}, headers=ME)
    assert p.status_code == 200 and p.json()["png"].startswith("data:image/png;base64,") and p.json()["blocks"] == 1
    assert client.post(f"/api/devices/{device['id']}/sleep-preview", json={}, headers=OTHER).status_code == 404

    # Validation: at most 4 blocks, known intervals only.
    too_many = [{"type": "text", "title": str(i), "body": "x", "sleep": True} for i in range(5)]
    assert client.patch(f"/api/devices/{device['id']}", json={"settings": {"screens": too_many}}, headers=ME).status_code == 422
    assert client.patch(f"/api/devices/{device['id']}", json={"settings": {"sleep": {"enabled": True, "refreshMinutes": 7}}}, headers=ME).status_code == 422
