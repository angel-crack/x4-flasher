"""The phone as the reader's Bluetooth bridge: keys and MACs, then the API."""

import base64
import hashlib
import hmac
import json
import os
import zlib
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.ble import ack_mac, auth_mac, ble_key, kid, put_mac
from app.security import hash_token
from tests.test_connections import client, world  # noqa: F401 (fixtures)

BOG = ZoneInfo("America/Bogota")


def reader_side(token: str) -> tuple[bytes, str]:
    """What the firmware computes (src/network/BleSync.cpp), written out independently."""
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    key = hmac.new(token_hash.encode(), b"negx-ble-v1", hashlib.sha256).digest()
    return key, hashlib.sha256(f"kid|{token_hash}".encode()).hexdigest()[:16]


def test_key_and_macs_match_the_reader():
    token = "eink_test-token"
    key, key_id = reader_side(token)
    assert ble_key(hash_token(token)) == key and kid(hash_token(token)) == key_id
    nonce = "0" * 32
    assert auth_mac(key, nonce) == hmac.new(key, f"auth|{nonce}".encode(), hashlib.sha256).hexdigest()
    assert ack_mac(key, nonce, 3) == hmac.new(key, f"ack|{nonce}|3".encode(), hashlib.sha256).hexdigest()
    body = '{"título":"Café"}'
    assert put_mac(key, nonce, "home", body) == hmac.new(key, f"put|{nonce}|home|{body}".encode(), hashlib.sha256).hexdigest()
    assert len(key_id) == 16 and kid(hash_token("other")) != key_id


needs_mongo = pytest.mark.skipif(not os.environ.get("TEST_MONGO_URI"), reason="set TEST_MONGO_URI")


@needs_mongo
def test_phone_bridge(client):
    from tests.test_api import ME, OTHER, pair

    _, token = pair(client)
    key, key_id = reader_side(token)
    nonce = "ab" * 16

    devices = client.get("/api/phone/devices", headers=ME).json()
    assert [d["kid"] for d in devices] == [key_id]
    assert client.get("/api/phone/devices", headers=OTHER).json() == []
    assert client.get("/api/phone/devices").status_code == 401

    a = client.post("/api/phone/auth", json={"kid": key_id, "nonce": nonce}, headers=ME)
    assert a.status_code == 200 and a.json()["mac"] == auth_mac(key, nonce)
    assert client.post("/api/phone/auth", json={"kid": key_id, "nonce": nonce}, headers=OTHER).status_code == 404

    now = int(datetime.now(BOG).timestamp())
    s = {"id": "cccccccc00000001", "doc": "d" * 32, "title": "Noches blancas", "author": "Dostoyevski",
         "start": now - 1500, "end": now - 100, "secs": 20 * 60, "pages": 14, "startBp": 100, "endBp": 900}
    batch = json.dumps({"sessions": [s, {**s, "id": "bad"}]}).encode()
    body = {"kid": key_id, "nonce": nonce, "n": 2, "body64": base64.b64encode(batch).decode(), "battery": 80}
    r = client.post("/api/phone/sync", json=body, headers=ME).json()
    assert r["stored"] == 1 and r["skipped"] == 1
    assert r["ack"] == {"n": 2, "mac": ack_mac(key, nonce, 2)}
    got = {p["what"]: p for p in r["payloads"]}
    assert set(got) == {"home", "trabajo", "vida", "sleep", "meta"}
    for p in r["payloads"]:
        assert p["mac"] == put_mac(key, nonce, p["what"], p["body"])
    assert json.loads(got["home"]["body"])["reading"]["minutes"] == 20
    assert json.loads(got["sleep"]["body"])["on"] is False  # sleep screen not turned on

    # The same batch again (the reader never got the ack): stored once, acked again.
    assert client.post("/api/phone/sync", json=body, headers=ME).json()["stored"] == 0
    # The sessions reached the summary like a direct upload.
    assert client.get("/api/reading/summary", headers=ME).json()["today"]["minutes"] == 20

    # Sleep picture on: sent compressed, then not again once the reader has it.
    screens = [{"type": "text", "title": "Hola", "body": "a\nb", "sleep": True}]
    client.patch(f"/api/devices/{devices[0]['id']}", json={"settings": {"screens": screens, "sleep": {"enabled": True, "refreshMinutes": 15}}},
                 headers=ME)
    sleep_of = lambda res: json.loads({p["what"]: p for p in res["payloads"]}["sleep"]["body"])  # noqa: E731
    sl = sleep_of(client.post("/api/phone/sync", json={**body, "n": 0}, headers=ME).json())
    assert sl["on"] and sl["refresh"] == 900 and len(zlib.decompress(base64.b64decode(sl["z"]))) == 48000
    assert "z" not in sleep_of(client.post("/api/phone/sync", json={**body, "n": 0, "etag": sl["etag"]}, headers=ME).json())

    assert client.post("/api/phone/sync", json={**body, "kid": "0" * 16}, headers=ME).status_code == 404
