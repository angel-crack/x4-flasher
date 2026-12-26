"""Trabajo / Vida tabs as typed blocks, and item details: helpers on sample payloads, then the API."""

import os
from datetime import datetime

import httpx
import pytest

from app.presets import period_bounds
from app.tabs import (
    agenda_blocks, balance_rows, debt_blocks, effort, filter_tenant, md_plain, recent_rows, spending_blocks, sprint_blocks,
    task_rows, ticket_detail, ticket_rows,
)
from tests.test_connections import client, world  # noqa: F401 (fixtures)
from tests.test_presets import BOG, TENANTS, WALLETS, iso, tx


def test_cut_drops_emoji():
    from app.tabs import cut
    assert cut("Padel 🎾") == "Padel" and cut("Café ☕️ y más") == "Café y más"


def test_effort_and_markdown():
    assert [effort(x) for x in (0, None, 30, 60, 90, 125, "x")] == ["", "", "30m", "1h", "1h30", "2h05", ""]
    md = "# Título\n\n**Bold** and _it_ with [link](http://x) and `code`\n- uno\n* dos\n- [x] hecho\n> cita\n```\nraw\n```\n\n\n\nfin"
    assert md_plain(md) == "Título\n\nBold and it with link and code\n• uno\n• dos\n• [x] hecho\ncita\nraw\n\nfin"
    assert md_plain("snake_case_name stays") == "snake_case_name stays"
    assert md_plain("x" * 50, limit=10) == "x" * 9 + "…"


def test_agenda_tasks_tickets_sprints():
    now = datetime(2026, 12, 4, 8, 0, tzinfo=BOG)
    events = [
        {"id": "e1", "title": "Cambio CUCM", "tenantId": "cg", "start": iso(2026, 12, 4, 22), "end": iso(2026, 12, 4, 23, 30),
         "allDay": False, "location": "Bridge 5"},
        {"id": "e2", "title": "Feriado", "tenantId": "ru", "start": iso(2026, 12, 4), "end": iso(2026, 12, 4), "allDay": True},
    ]
    got = agenda_blocks(events, TENANTS, now)
    assert got[0] == {"t": "event", "time": "", "end": "", "title": "Feriado", "tenant": "RU", "tenantId": "ru", "location": "", "id": "e2"}
    assert got[1]["time"] == "22:00" and got[1]["end"] == "23:30" and got[1]["location"] == "Bridge 5" and got[1]["tenant"] == "CG"

    items = [
        {"id": 1, "title": "Nueva", "status": "new", "priority": 1, "assigneeId": "me", "tenantId": "ru", "effort": 90, "sprintId": "s1"},
        {"id": 2, "title": "En curso", "status": "inProgress", "priority": 3, "assigneeId": "me", "tenantId": "cg", "effort": 30, "sprintId": "s2"},
        {"id": 3, "title": "Hecha", "status": "done", "priority": 1, "assigneeId": "me", "tenantId": "ru", "effort": 30, "sprintId": "s1"},
        {"id": 4, "title": "Otro", "status": "new", "assigneeId": "you", "tenantId": "ru", "sprintId": "s1", "effort": 0},
    ]
    rows = task_rows(items, "me", TENANTS)
    assert [(r["id"], r["value"], r["badge"]) for r in rows] == [("2", "30m", "en curso"), ("1", "1h30", "RU")]

    cases = [
        {"id": "c1", "title": "Teléfonos caídos", "severity": 2, "status": "inProgress", "tenantId": "ru", "updatedAt": "2026-12-01"},
        {"id": "c2", "title": "Todo caído", "severity": 1, "status": "waitingCustomer", "tenantId": "cg", "updatedAt": "2026-11-01"},
        {"id": "c3", "title": "Viejo", "severity": 1, "status": "closed", "tenantId": "cg"},
    ]
    assert [(r["id"], r["badge"], r["value"]) for r in ticket_rows(cases)] == [("c2", "S1", "Esperando"), ("c1", "S2", "En curso")]

    sprints = [{"id": "s1", "tenantId": "ru", "name": "Sprint 12", "state": "active", "endDate": iso(2026, 12, 12, 23)},
               {"id": "s2", "tenantId": "cg", "name": "S-4", "state": "active"},
               {"id": "s0", "tenantId": "ru", "name": "Old", "state": "completed"}]
    got = sprint_blocks(sprints, items, TENANTS, BOG)
    assert got[0] == {"t": "progress", "label": "RU · Sprint 12", "pct": 25, "sub": "30m de 2h · termina 12 dic", "tenantId": "ru"}
    assert got[1]["pct"] == 0 and got[1]["sub"] == "0h de 30m"

    sections = [{"id": "a", "blocks": got + [{"t": "list", "rows": rows}, {"t": "metric", "label": "x", "value": "1"}]}]
    only_ru = filter_tenant(sections, "ru")[0]["blocks"]
    assert [b["t"] for b in only_ru] == ["progress", "list", "metric"] and only_ru[1]["rows"][0]["id"] == "1"
    assert [b["t"] for b in filter_tenant(sections, "zz")[0]["blocks"]] == ["metric"]


def test_vida_blocks():
    now = datetime(2026, 12, 20, 12, tzinfo=BOG)
    lo, hi = period_bounds({"startDay": 15}, now)
    txs = [
        tx(4_000_000_00, iso(2026, 12, 15, 9), direction="in"),
        tx(750_000_00, iso(2026, 12, 16, 12), categoryId="food"),
        tx(250_000_00, iso(2026, 12, 17, 12), merchant="Uber"),
        tx(500_000_00, iso(2026, 12, 17, 12), transferWalletId="tc"),
    ]
    month, cats = spending_blocks(txs, [{"id": "food", "name": "Comida"}], lo, hi)
    assert month[0] == {"t": "metric", "label": "Gastado", "value": "$1.000.000", "sub": "15 dic – 14 ene · 2 gastos"}
    assert month[1] == {"t": "progress", "label": "del ingreso", "pct": 25, "sub": "Ingresos $4.000.000"}
    assert cats[0]["rows"] == [{"label": "Comida", "value": "$750.000", "badge": "75%"},
                               {"label": "Sin categoría", "value": "$250.000", "badge": "25%"}]
    assert spending_blocks([], [], lo, hi) == ([{"t": "metric", "label": "Gastado", "value": "$0", "sub": "15 dic – 14 ene · 0 gastos"}], [])

    rows = balance_rows(WALLETS, [])
    assert rows and all(set(r) == {"label", "value", "badge"} for r in rows)

    debts = [{"personId": "p1", "direction": "owedToMe", "remainingMinor": 100_000_00},
             {"personId": "p2", "direction": "iOwe", "remainingMinor": 30_000_00},
             {"personId": "p1", "direction": "owedToMe", "remainingMinor": 5_00, "settled": True}]
    got = debt_blocks(debts, [{"id": "p1", "name": "David"}, {"id": "p2", "name": "Diego"}])
    assert got[0]["value"] == "$100.000" and got[1]["value"] == "$30.000"
    assert got[2]["rows"] == [{"label": "David", "value": "+$100.000", "badge": "te debe"},
                              {"label": "Diego", "value": "-$30.000", "badge": "le debes"}]
    assert debt_blocks([], []) == []

    rec = recent_rows(txs, BOG, 2)
    assert rec[0]["value"] in ("-$250.000", "-$500.000") and rec[0]["badge"] == "17 dic"
    assert recent_rows(txs, BOG)[-1] == {"label": "Ingreso", "value": "+$4.000.000", "badge": "15 dic"}


def test_ticket_detail_gci():
    c = {"id": "c1", "number": "CS0012345", "title": "Teléfonos caídos", "severity": 1, "status": "waitingCustomer", "tenantId": "ru",
         "customer": "OIT", "gci": {"problemDescription": "**Nada** funciona", "currentStatus": "", "actionPlan": "- Reiniciar\n- Esperar",
                                     "updatedAt": iso(2026, 12, 4, 9, 5)}}
    d = ticket_detail(c, TENANTS, BOG)
    assert d["title"] == "Teléfonos caídos" and d["subtitle"] == "CS0012345"
    assert {"label": "Estado", "value": "Esperando al cliente"} in d["fields"] and {"label": "Tenant", "value": "Rutgers"} in d["fields"]
    assert {"label": "Actualizado", "value": "vie 4 dic 09:05"} in d["fields"]
    assert d["sections"] == [{"title": "Problema", "text": "Nada funciona"}, {"title": "Plan de acción", "text": "• Reiniciar\n• Esperar"}]
    assert ticket_detail({"id": "c2", "tenantId": "ru"}, TENANTS, BOG)["sections"] == [{"title": "GCI", "text": "Sin GCI todavía."}]


# --- through the API (needs MongoDB) ----------------------------------------------------

needs_mongo = pytest.mark.skipif(not os.environ.get("TEST_MONGO_URI"), reason="set TEST_MONGO_URI")


@needs_mongo
def test_tab_and_item_endpoints(client, world):
    from tests.test_api import ME, pair
    from tests.test_connections import start_connect

    base = world.handler
    cases = [{"id": "c1", "title": "Caído", "severity": 1, "status": "open", "tenantId": "ru", "gci": {"problemDescription": "x"}},
             {"id": "c9", "title": "Ajeno", "severity": 1, "status": "open", "tenantId": "other"}]

    def handler(request: httpx.Request) -> httpx.Response:
        url = request.url
        if url.host == "neg.example.com":
            return httpx.Response(200, json={
                "/api/tenants": TENANTS, "/api/me": {"id": "me"}, "/api/data/cases": cases, "/api/data/events": [],
                "/api/data/workItems": [{"id": 7, "title": "Tarea", "status": "inProgress", "assigneeId": "me", "tenantId": "cg", "effort": 60}],
                "/api/data/sprints": [],
            }.get(url.path, []))
        return base(request)

    client.app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    _, token = pair(client)
    auth = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/device/tab/trabajo").status_code == 401
    assert client.get("/api/device/tab/nope", headers=auth).status_code == 404

    tab = client.get("/api/device/tab/trabajo", headers=auth).json()
    assert tab["sections"] == [] and tab["notice"].startswith("Enciende Negentropix")

    conn = client.post("/api/connections", json={"name": "Negentropix", "kind": "auth0", "baseUrl": "https://neg.example.com",
                                                 "audience": "https://api.negentropix.app"}, headers=ME).json()
    q = start_connect(client, world, conn["id"])
    client.get(f"/api/connections/callback?state={q['state'][0]}&code=abc", follow_redirects=False)

    tab = client.get("/api/device/tab/trabajo", headers=auth).json()
    assert [s["id"] for s in tab["sections"]] == ["agenda", "tasks", "tickets", "sprints"] and tab["notice"] == ""
    assert [t["short"] for t in tab["tenants"]] == ["RU", "CG"]
    assert tab["sections"][1]["blocks"][0]["rows"][0]["value"] == "1h"
    only_ru = client.get("/api/device/tab/trabajo?tenant=ru", headers=auth).json()
    assert only_ru["sections"][1]["blocks"] == [] and only_ru["sections"][2]["blocks"][0]["rows"][0]["id"] == "c1"

    d = client.get("/api/device/ticket/c1", headers=auth).json()
    assert d["kind"] == "ticket" and d["sections"][0] == {"title": "Problema", "text": "x"}
    assert client.get("/api/device/ticket/c9", headers=auth).status_code == 404  # not one of the person's tenants
    assert client.get("/api/device/item/task/7", headers=auth).json()["fields"][0] == {"label": "Estado", "value": "En curso"}
    assert client.get("/api/device/item/bogus/7", headers=auth).status_code == 404
