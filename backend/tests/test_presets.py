"""Ready-made screens: formatters on sample payloads, and the whole path through the feed."""

import os
from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

import httpx
import pytest

from app.presets import (
    agenda_lines, balance_lines, clean_options, debt_lines, events_on, money, period_bounds, PRESETS, recent_lines,
    spending_lines, task_lines, ticket_lines, TITLE_WIDTH, WIDTH,
)
from tests.test_connections import client, world  # noqa: F401 (fixtures)

BOG = ZoneInfo("America/Bogota")
TENANTS = [{"id": "ru", "short": "RU", "name": "Rutgers"}, {"id": "cg", "short": "CG", "name": "Capgemini"}]


def iso(y, m, d, h=0, mi=0, tz=BOG):
    return datetime(y, m, d, h, mi, tzinfo=tz).astimezone(UTC).isoformat().replace("+00:00", "Z")


# --- Negentropix --------------------------------------------------------------------

def test_agenda_today_with_repeats_and_all_day():
    today = date(2026, 12, 4)  # a Friday
    events = [
        {"title": "Standup", "tenantId": "ru", "start": iso(2026, 11, 2, 9, 30), "end": iso(2026, 11, 2, 9, 45), "allDay": False,
         "recurrence": {"freq": "weekly", "interval": 1, "byWeekday": [1, 2, 3, 4, 5]}},
        {"title": "Cambio CUCM", "tenantId": "cg", "start": iso(2026, 12, 4, 22), "end": iso(2026, 12, 5, 1), "allDay": False},
        {"title": "Feriado", "tenantId": "ru", "start": iso(2026, 12, 4), "end": iso(2026, 12, 4), "allDay": True},
        {"title": "Ayer", "tenantId": "ru", "start": iso(2026, 12, 3, 10), "end": iso(2026, 12, 3, 11), "allDay": False},
        {"title": "Cada 2 semanas", "tenantId": "ru", "start": iso(2026, 11, 27, 8), "end": iso(2026, 11, 27, 9), "allDay": False,
         "recurrence": {"freq": "weekly", "interval": 2}},
        {"title": "Saltado", "tenantId": "ru", "start": iso(2026, 12, 1, 7), "end": iso(2026, 12, 1, 8), "allDay": False,
         "recurrence": {"freq": "daily", "interval": 1, "exceptions": ["2026-12-04"]}},
        {"title": "Mensual", "tenantId": "ru", "start": iso(2026, 9, 4, 15), "end": iso(2026, 9, 4, 16), "allDay": False,
         "recurrence": {"freq": "monthly", "interval": 1, "count": 3}},  # Sep, Oct, Nov only
    ]
    lines = agenda_lines(events, TENANTS, today, BOG)
    assert lines == ["Todo el día · Feriado [RU]", "09:30 · Standup [RU]", "22:00 · Cambio CUCM [CG]"]
    # Tomorrow (Saturday): no standup, the change still running past midnight shows as all day.
    two = agenda_lines(events, TENANTS, today, BOG, days=2)
    assert two[0] == "— Hoy —" and two[4] == "— Mañana —"
    assert [t for t, _ in events_on(events, date(2026, 12, 5), BOG)] == [None, time(7)]  # the change (started yesterday) + daily "Saltado"
    assert all(len(ln) <= TITLE_WIDTH for ln in two)
    assert agenda_lines([], TENANTS, today, BOG) == ["Nada en la agenda."]


def test_open_tickets_critical_first_then_newest():
    cases = [
        {"number": "CS1", "title": "Viejo", "severity": 3, "status": "open", "tenantId": "ru", "updatedAt": "2026-11-01T00:00:00Z"},
        {"number": "CS2", "title": "Nuevo", "severity": 3, "status": "inProgress", "tenantId": "cg", "updatedAt": "2026-12-01T00:00:00Z"},
        {"number": "CS3", "title": "Caído " * 20, "severity": 1, "status": "open", "tenantId": "ru", "updatedAt": "2026-10-01T00:00:00Z"},
        {"number": "CS4", "title": "Cerrado", "severity": 1, "status": "closed", "tenantId": "ru", "updatedAt": "2026-12-02T00:00:00Z"},
    ]
    title, lines = ticket_lines(cases, TENANTS, limit=2)
    assert title == "Tickets abiertos (3) · 1 crítico"
    assert lines[0] == "S1 RU CS3" and lines[1].endswith("…") and len(lines[1]) == TITLE_WIDTH
    assert lines[2] == "S3 CG CS2" and lines[4] == "…y 1 más"
    assert ticket_lines([], TENANTS)[1] == ["No hay tickets abiertos. ✓"]


def test_my_tasks_in_progress_first():
    items = [
        {"id": 1, "title": "Nueva", "status": "new", "priority": 1, "assigneeId": "me"},
        {"id": 2, "title": "En curso", "status": "inProgress", "priority": 3, "assigneeId": "me"},
        {"id": 3, "title": "De otro", "status": "inProgress", "priority": 1, "assigneeId": "you"},
        {"id": 4, "title": "Hecha", "status": "done", "priority": 1, "assigneeId": "me"},
    ]
    assert task_lines(items, "me") == ("Mis tareas (2) · 1 en curso", ["▸ En curso", "· Nueva"])


# --- MyLife ---------------------------------------------------------------------------

WALLETS = [
    {"id": "deb", "name": "Bancolombia", "kind": "debit", "sources": [{"field": "institution", "value": "Bancolombia"}],
     "balance": {"amountMinor": 100_000_00, "at": "2026-12-01T00:00:00Z"}},
    {"id": "tc", "name": "Visa", "kind": "credit", "sources": [{"field": "instrumentLast4", "value": "1234"}],
     "balance": {"amountMinor": 500_000_00, "at": "2026-12-01T00:00:00Z"}},
    {"id": "cash", "name": "Efectivo", "kind": "cash", "sources": []},
]


def tx(amount, when, direction="out", **kw):
    return {"amountMinor": amount, "occurredAt": when, "receivedAt": when, "direction": direction, "currency": "COP", **kw}


def test_balances_follow_check_in_and_wallet_matching():
    txs = [
        tx(20_000_00, "2026-11-30T12:00:00Z", institution="Bancolombia"),  # before the check-in: ignored
        tx(15_000_00, "2026-12-02T12:00:00Z", institution="Bancolombia"),
        tx(50_000_00, "2026-12-02T13:00:00Z", institution="Bancolombia", instrumentLast4="**1234"),  # card beats bank
        tx(30_000_00, "2026-12-03T12:00:00Z", institution="Bancolombia", transferWalletId="tc"),  # pays the card
        tx(5_000_00, "2026-12-03T12:00:00Z", direction="in", walletId="deb"),
    ]
    assert balance_lines(WALLETS, txs) == [
        f"{'Bancolombia':<{WIDTH - 8}} $60.000",
        f"{'Visa':<{WIDTH - 15}} $480.000 disp.",
        f"{'Efectivo':<{WIDTH - 10}} sin saldo",
    ]


def test_spending_this_period_by_category():
    now = datetime(2026, 12, 20, 12, tzinfo=BOG)
    lo, hi = period_bounds({"startDay": 15}, now)
    assert (lo.date(), hi.date()) == (date(2026, 12, 15), date(2027, 1, 15))
    assert period_bounds({"startDay": 15, "overrides": {"2026-12": "2026-12-21"}}, now)[0].date() == date(2026, 11, 15)
    cats = [{"id": "food", "name": "Comida"}, {"id": "car", "name": "Carro"}]
    txs = [
        tx(30_000_00, iso(2026, 12, 16, 12), categoryId="food"),
        tx(10_000_00, iso(2026, 12, 17, 12), categoryId="car"),
        tx(10_000_00, iso(2026, 12, 18, 12), categoryId="food"),
        tx(99_000_00, iso(2026, 12, 18, 12), transferWalletId="tc"),  # paying a card isn't spending
        tx(99_000_00, iso(2026, 12, 18, 12), excluded=True),
        tx(99_000_00, iso(2026, 12, 18, 12), direction="in"),
        tx(99_000_00, iso(2026, 12, 1, 12), categoryId="food"),  # previous period
    ]
    title, lines = spending_lines(txs, cats, lo, hi, top=5)
    assert title == "Gastos del mes"
    assert lines[0].endswith("$50.000") and lines[1] == "15 dic – 14 ene · 3 gastos"
    assert lines[3].startswith("Comida") and lines[3].endswith("$40.000 80%")
    assert lines[4].startswith("Carro") and lines[4].endswith("$10.000 20%")


def test_recent_and_debts_and_money():
    txs = [tx(12_345_67, "2026-12-03T15:00:00Z", merchant="ÉXITO"), tx(1_000_00, "2026-12-04T15:00:00Z", direction="in", merchantAlias="Nómina")]
    lines = recent_lines(txs, [], BOG, 5)
    assert lines[0].startswith("Nómina") and lines[0].endswith("$1.000") and lines[1] == "   4 dic"
    assert lines[2].endswith("-$12.345") and lines[3] == "   3 dic"
    assert money(12_345_67, "USD") == "$12.345,67"
    debts = [
        {"personId": "p1", "direction": "owedToMe", "remainingMinor": 50_000_00, "settled": False},
        {"personId": "p2", "direction": "iOwe", "remainingMinor": 20_000_00, "settled": False},
        {"personId": "p1", "direction": "owedToMe", "remainingMinor": 0, "settled": True},
    ]
    title, lines = debt_lines(debts, [{"id": "p1", "name": "Ana"}, {"id": "p2", "name": "Beto"}])
    assert lines[0].endswith("$50.000") and lines[1].endswith("$20.000")
    assert lines[3].startswith("Ana") and lines[3].endswith("+$50.000") and lines[4].endswith("-$20.000")
    assert debt_lines([], [])[1] == ["Sin deudas pendientes. ✓"]


def test_options_are_clamped():
    p = PRESETS["negentropix.tickets"]
    assert clean_options(p, {"limit": 99, "junk": 1}) == {"limit": 10}
    assert clean_options(p, {"limit": "x"}) == {"limit": 5}
    assert clean_options(p, None) == {"limit": 5}


# --- through the API (needs MongoDB) ----------------------------------------------------

needs_mongo = pytest.mark.skipif(not os.environ.get("TEST_MONGO_URI"), reason="set TEST_MONGO_URI")


@needs_mongo
def test_presets_in_feed_with_cache_and_errors(client, world):
    from tests.test_api import ME, pair
    from tests.test_connections import start_connect

    life_calls = []
    base = world.handler

    def handler(request: httpx.Request) -> httpx.Response:
        url = request.url
        if url.host == "life.example.com":
            life_calls.append(url.path)
            if not request.headers.get("authorization", "").startswith("Bearer at-"):
                return httpx.Response(401)
            if url.path == "/v1/debts":
                return httpx.Response(500)
            return httpx.Response(200, json={
                "/v1/wallets": WALLETS,
                "/v1/transactions": [tx(1_000_00, "2026-12-02T12:00:00Z", institution="Bancolombia")],
                "/v1/money/settings": {"startDay": 1, "overrides": {}},
                "/v1/categories": [],
            }.get(url.path, []))
        return base(request)

    client.app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    presets = client.get("/api/presets", headers=ME).json()
    assert {p["type"] for p in presets} >= {"life.balances", "negentropix.agenda"} and not any(p["connected"] for p in presets)

    conn = client.post("/api/connections", json={"name": "MyLife", "kind": "auth0", "baseUrl": "https://life.example.com",
                                                 "audience": "https://life.negentropix.app"}, headers=ME).json()
    q = start_connect(client, world, conn["id"])
    client.get(f"/api/connections/callback?state={q['state'][0]}&code=abc", follow_redirects=False)
    connected = {p["type"]: p["connected"] for p in client.get("/api/presets", headers=ME).json()}
    assert connected["life.balances"] and not connected["negentropix.tickets"]

    shown = client.post("/api/presets/preview", json={"type": "life.balances"}, headers=ME).json()
    assert shown["title"] == "Saldos" and shown["lines"][0].endswith("$99.000") and "updatedAt" in shown

    device, token = pair(client)
    screens = [{"type": "life.balances", "title": "Plata"}, {"type": "life.debts", "options": {"top": 50}},
               {"type": "negentropix.tickets"}, {"type": "status"}]
    r = client.patch(f"/api/devices/{device['id']}", json={"settings": {"screens": screens}}, headers=ME)
    assert r.status_code == 200, r.text
    assert r.json()["settings"]["screens"][1]["options"] == {"top": 10}

    feed = client.get("/api/device/feed", headers={"Authorization": f"Bearer {token}"}).json()
    s = feed["screens"]
    assert [x["type"] for x in s] == ["life.balances", "life.debts", "negentropix.tickets", "status"]
    assert s[0]["title"] == "Plata" and s[0]["lines"][0].endswith("$99.000")
    assert s[1]["lines"][0] == "No se pudo actualizar:" and "500" in s[1]["error"]
    assert "Enciende Negentropix" in s[2]["lines"][1]

    # A second poll within minutes is served from the cache: no new calls to MyLife.
    before = len(life_calls)
    client.get("/api/device/feed", headers={"Authorization": f"Bearer {token}"})
    assert len(life_calls) == before
