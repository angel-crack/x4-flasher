"""The Negentropix Systems apps: off by default, their catalog, and keeping a dataset."""

from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest

from tests.test_api import ME, OTHER
from tests.test_connections import client, start_connect, world  # noqa: F401 (fixtures)

CATALOG = {"v": 1, "app": {"id": "mylife"}, "datasets": [
    {"id": "balances", "name": "Saldos", "group": "Dinero", "description": "Cuánto hay.", "shape": "list", "path": "/v1/catalog/balances",
     "fields": [{"key": "name", "label": "Billetera", "type": "text"}, {"key": "kind", "label": "Tipo", "type": "text"}, {"key": "balance", "label": "Saldo", "type": "money"}],
     "params": [{"key": "limit", "label": "Cuántos", "type": "number", "default": 10, "min": 1, "max": 50}]},
    {"id": "spending", "name": "Gastos", "description": "", "shape": "record", "path": "/v1/catalog/spending",
     "fields": [{"key": "spent", "label": "Gastado", "type": "money"}]},
]}


@pytest.fixture
def life(world):  # noqa: F811
    """Dawn's API, on the fake network."""
    state = {"catalog": httpx.Response(200, json=CATALOG), "calls": []}
    before = world.handler

    def handler(request):
        if request.url.host != "life.negentropix.app":
            return before(request)
        state["calls"].append(str(request.url))
        assert request.headers["authorization"].startswith("Bearer at-")
        if request.url.path == "/v1/catalog":
            return state["catalog"]
        if request.url.path == "/v1/catalog/balances":
            return httpx.Response(200, json={"items": [{"name": "Efectivo", "kind": "Efectivo", "balance": 1234567, "secreto": "x"}, {"name": "Banco", "kind": None, "balance": None}]})
        return httpx.Response(200, json={"item": {"spent": 4000.5}})

    world.handler = handler
    return state


def turn_on(client, world, key="mylife"):  # noqa: F811
    app = client.put(f"/api/apps/{key}", json={"on": True}, headers=ME).json()
    if not app["authorized"]:
        q = start_connect(client, world, app["connectionId"])
        client.get(f"/api/connections/callback?state={q['state'][0]}&code=abc", follow_redirects=False)
    return app["connectionId"]


@pytest.fixture
def ready(client, world, life):  # noqa: F811
    # The transport was built from the first handler: point it at the current one.
    client.app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: world.handler(r)))
    return client


def test_apps_come_off_and_switch(ready, world, life):  # noqa: F811
    c = ready
    apps = {a["key"]: a for a in c.get("/api/apps", headers=ME).json()}
    assert list(apps) == ["negentropix", "mylife", "rally"] and not any(a["on"] for a in apps.values())
    assert apps["mylife"]["name"] == "Dawn" and apps["rally"]["soon"]
    assert c.get("/api/apps/mylife/catalog", headers=ME).status_code == 409 and not life["calls"]  # off: nobody calls it
    assert c.put("/api/apps/rally", json={"on": True}, headers=ME).status_code == 409
    assert c.put("/api/apps/otra", json={"on": True}, headers=ME).status_code == 404
    assert c.put("/api/apps/mylife", json={"on": False}, headers=ME).json()["connectionId"] is None  # nothing to turn off

    conn = turn_on(c, world)
    assert next(a for a in c.get("/api/apps", headers=ME).json() if a["key"] == "mylife")["on"]
    assert c.get("/api/connections", headers=ME).json()[0]["app"] == "mylife"
    assert not any(a["on"] for a in c.get("/api/apps", headers=OTHER).json())
    # Off keeps the authorization, but nothing reads from it; on again is one step.
    off = c.put("/api/apps/mylife", json={"on": False}, headers=ME).json()
    assert not off["on"] and off["authorized"]
    r = c.post(f"/api/connections/{conn}/test", json={"path": "/v1/catalog"}, headers=ME).json()
    assert not r["ok"] and "apagada" in r["error"] and not life["calls"]
    assert not any(p["connected"] for p in c.get("/api/presets", headers=ME).json())
    assert c.put("/api/apps/mylife", json={"on": True}, headers=ME).json()["on"]
    # Turning on one that was authorized elsewhere never makes a second connection.
    assert len(c.get("/api/connections", headers=ME).json()) == 1


def test_catalog_preview_and_save(ready, world, life):  # noqa: F811
    c = ready
    turn_on(c, world)
    got = c.get("/api/apps/mylife/catalog", headers=ME).json()["datasets"]
    assert [d["id"] for d in got] == ["balances", "spending"]
    url = "/api/apps/mylife/catalog/balances"
    r = c.post(url + "/preview", json={"params": {"limit": 999, "otra": 1}}, headers=ME).json()
    assert r["total"] == 2 and life["calls"][-1].endswith("/v1/catalog/balances?limit=50&tz=America%2FBogota")

    assert c.post(url + "/save", json={"name": "X", "fields": ["nada"]}, headers=ME).status_code == 422
    src = c.post(url + "/save", json={"name": "Mis saldos", "fields": ["balance", "name"], "params": {"limit": 5}}, headers=ME)
    assert src.status_code == 201, src.text
    src = src.json()
    assert src["dataset"] == "balances" and [f["key"] for f in src["fields"]] == ["name", "balance"]
    shown = c.post(f"/api/sources/{src['id']}/preview", headers=ME).json()
    assert shown["data"][0] == {"name": "Efectivo", "balance": 1234567}  # only the fields chosen
    assert shown["screen"]["lines"] == ["Efectivo  $1.234.567", "Banco"]
    one = c.post("/api/apps/mylife/catalog/spending/save", json={"name": "Gasto", "fields": ["spent"]}, headers=ME).json()
    assert c.post(f"/api/sources/{one['id']}/preview", headers=ME).json()["screen"]["lines"] == ["Gastado  $4.000"]
    # Off: the saved data says so, even right after having been read.
    c.put("/api/apps/mylife", json={"on": False}, headers=ME)
    assert "apagada" in c.post(f"/api/sources/{src['id']}/preview", headers=ME).json()["error"]


@pytest.mark.parametrize(("answer", "says"), [
    (httpx.Response(404, json={}), "todavía no publica"), (httpx.Response(500, json={}), "HTTP 500"),
    (httpx.Response(200, json={"datasets": [{"id": "x", "path": "https://evil.example/"}]}), "formato"), (httpx.Response(200, text="hola"), "formato"),
])
def test_catalog_problems_are_said(ready, world, life, answer, says):  # noqa: F811
    turn_on(ready, world)
    life["catalog"] = answer
    got = ready.get("/api/apps/mylife/catalog", headers=ME).json()
    assert got["datasets"] == [] and says in got["error"]
    assert ready.post("/api/apps/mylife/catalog/balances/preview", json={}, headers=ME).status_code == 502


def test_values_read_well():
    from app.feed import field_lines, format_value
    now = datetime(2026, 12, 26, 10, tzinfo=ZoneInfo("America/Bogota"))
    say = lambda v, k: format_value(v, k, now)  # noqa: E731
    assert [say(1234.5, "number"), say(7, "number"), say(45, "percent"), say(-2000, "money")] == ["1.234,5", "7", "45 %", "-$2.000"]
    assert [say(95, "minutes"), say(120, "minutes"), say(5, "minutes"), say(None, "text"), say("x", "number")] == ["1 h 35 min", "2 h", "5 min", "", "x"]
    assert [say("2026-12-26T20:00:00Z", "datetime"), say("2026-12-27", "date"), say("2027-01-05", "date")] == ["15:00", "mañana", "5 ene 2027"]
    fields = [{"key": "t", "label": "Título", "type": "text"}, {"key": "p", "label": "Pagado", "type": "boolean"}, {"key": "d", "label": "Día de pago", "type": "number"}]
    assert field_lines([{"t": "Arriendo", "p": True, "d": 5}, {"t": "Luz  y gas", "p": False}], fields, now) == ["Arriendo · Pagado  día de pago 5", "Luz y gas"]
    assert field_lines([], fields, now) == ["Nada por ahora."]
