"""The hub UI's start screen: summary helpers on sample payloads, and /api/device/home."""

import os
from datetime import datetime

import httpx
import pytest

from app.home import budget_summary, next_event, pending_items, ticket_counts
from app.presets import period_bounds
from tests.test_connections import client, world  # noqa: F401 (fixtures)
from tests.test_presets import BOG, TENANTS, iso, tx


def test_next_event_skips_started_and_all_day_and_rolls_to_tomorrow():
    events = [
        {"title": "Feriado", "tenantId": "ru", "start": iso(2026, 12, 4), "end": iso(2026, 12, 4), "allDay": True},
        {"title": "Standup", "tenantId": "ru", "start": iso(2026, 11, 2, 9, 30), "end": iso(2026, 11, 2, 9, 45), "allDay": False,
         "recurrence": {"freq": "weekly", "interval": 1, "byWeekday": [1, 2, 3, 4, 5]}},
        {"title": "Cambio CUCM", "tenantId": "cg", "start": iso(2026, 12, 4, 22), "end": iso(2026, 12, 5, 1), "allDay": False},
    ]
    now = datetime(2026, 12, 4, 10, 0, tzinfo=BOG)  # Friday, standup already done
    ev = next_event(events, TENANTS, now)
    assert ev == {"title": "Cambio CUCM", "start": "22:00", "end": "01:00", "day": "hoy",
                  "startTs": int(datetime(2026, 12, 4, 22, tzinfo=BOG).timestamp()), "tenant": "CG"}
    # Friday night after the change started: nothing on Saturday morning but the standup is weekdays only.
    assert next_event(events, TENANTS, datetime(2026, 12, 4, 23, tzinfo=BOG)) is None
    # Thursday evening: tomorrow's standup.
    ev = next_event(events, TENANTS, datetime(2026, 12, 3, 20, tzinfo=BOG))
    assert ev["title"] == "Standup" and ev["day"] == "mañana" and ev["start"] == "09:30" and ev["end"] == "09:45"
    assert next_event([], TENANTS, now) is None


def test_ticket_counts_and_pending():
    cases = [{"severity": 1, "status": "open"}, {"severity": 1, "status": "closed"}, {"severity": 2, "status": "inProgress"}]
    assert ticket_counts(cases) == (1, 2)
    assert ticket_counts([]) == (0, 0)
    items = [
        {"id": 1, "title": "Nueva", "status": "new", "priority": 1, "assigneeId": "me", "tenantId": "ru"},
        {"id": 2, "title": "En curso", "status": "inProgress", "priority": 3, "assigneeId": "me", "tenantId": "cg"},
        {"id": 3, "title": "De otro", "status": "inProgress", "priority": 1, "assigneeId": "you"},
        {"id": 4, "title": "Hecha", "status": "done", "priority": 1, "assigneeId": "me"},
        {"id": 5, "title": "x" * 100, "status": "committed", "priority": 2, "assigneeId": "me"},
        {"id": 6, "title": "Cuarta", "status": "new", "priority": 4, "assigneeId": "me"},
    ]
    got = pending_items(items, "me", TENANTS)
    assert [p["tag"] for p in got] == ["en curso", "", "RU"]
    assert got[0]["title"] == "En curso" and len(got[1]["title"]) == 60 and got[1]["title"].endswith("…")


def test_budget_is_spending_over_income_this_period():
    now = datetime(2026, 12, 20, 12, tzinfo=BOG)
    lo, hi = period_bounds({"startDay": 15}, now)
    txs = [
        tx(4_000_000_00, iso(2026, 12, 15, 9), direction="in"),
        tx(1_000_000_00, iso(2026, 12, 16, 12)),
        tx(500_000_00, iso(2026, 12, 17, 12), transferWalletId="tc"),  # paying a card isn't spending
        tx(9_000_000_00, iso(2026, 12, 1, 12)),  # previous period
    ]
    assert budget_summary(txs, lo, hi) == (25, "$1.000.000")
    assert budget_summary([tx(10_000_00, iso(2026, 12, 16, 12))], lo, hi) == (None, "$10.000")


# --- through the API (needs MongoDB) ----------------------------------------------------

needs_mongo = pytest.mark.skipif(not os.environ.get("TEST_MONGO_URI"), reason="set TEST_MONGO_URI")


@needs_mongo
def test_home_endpoint(client, world):
    from tests.test_api import ME, pair
    from tests.test_connections import start_connect
    from tests.test_presets import WALLETS

    base = world.handler

    def handler(request: httpx.Request) -> httpx.Response:
        url = request.url
        if url.host == "life.example.com":
            return httpx.Response(200, json={
                "/v1/wallets": WALLETS,
                "/v1/transactions": [tx(1_000_00, datetime.now(BOG).isoformat(), institution="Bancolombia")],
                "/v1/money/settings": {"startDay": 1, "overrides": {}},
                "/v1/categories": [],
                "/v1/debts": [],
                "/v1/people": [],
            }.get(url.path, []))
        return base(request)

    client.app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    device, token = pair(client)
    auth = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/device/home").status_code == 401

    # Nothing connected: the summary is empty, not an error.
    home = client.get("/api/device/home", headers=auth).json()
    assert home["v"] == 1 and home["nextEvent"] is None and home["criticalTickets"] is None and home["budgetPct"] is None
    assert home["pending"] == [] and home["screens"] == [] and isinstance(home["ts"], int)

    conn = client.post("/api/connections", json={"name": "MyLife", "kind": "auth0", "baseUrl": "https://life.example.com",
                                                 "audience": "https://life.negentropix.app"}, headers=ME).json()
    q = start_connect(client, world, conn["id"])
    client.get(f"/api/connections/callback?state={q['state'][0]}&code=abc", follow_redirects=False)
    # The empty summary above is cached for a few minutes: clear it.
    from pymongo import MongoClient
    MongoClient(os.environ["TEST_MONGO_URI"])[client.app.state.settings.mongo_db].presetCache.delete_many({})

    home = client.get("/api/device/home", headers=auth).json()
    assert home["spent"] == "$1.000" and home["budgetPct"] is None  # no income this period
    apps = {s["app"] for s in home["screens"]}
    assert apps == {"mylife"} and [s["title"] for s in home["screens"]][:2] == ["Gastos del mes", "Saldos"]

    # A chosen MyLife screen replaces the defaults; the feed says which app each screen is from.
    client.patch(f"/api/devices/{device['id']}", json={"settings": {"screens": [{"type": "life.balances"}, {"type": "status"}]}}, headers=ME)
    home = client.get("/api/device/home", headers=auth).json()
    assert [s["title"] for s in home["screens"]] == ["Saldos"]
    feed = client.get("/api/device/feed", headers=auth).json()
    assert [s["app"] for s in feed["screens"]] == ["mylife", ""]
