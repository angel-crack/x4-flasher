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
