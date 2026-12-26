"""Reading sessions from the reader and today's habits: helpers, then the API."""

import os
from datetime import date, datetime

import httpx
import pytest

from app.reading import habit_blocks, habit_rows, minutes_by_day, streak
from tests.test_connections import client, world  # noqa: F401 (fixtures)
from tests.test_presets import BOG


def ts(y, m, d, h=12, mi=0):
    return int(datetime(y, m, d, h, mi, tzinfo=BOG).timestamp())


def test_days_and_streak():
    sessions = [
        {"start": ts(2026, 12, 5, 8), "secs": 20 * 60, "pages": 10},
        {"start": ts(2026, 12, 5, 23, 50), "secs": 15 * 60, "pages": 8},  # counts on the day it started
        {"start": ts(2026, 12, 4), "secs": 31 * 60, "pages": 20},
        {"start": ts(2026, 12, 3), "secs": 30 * 60},
        {"start": ts(2026, 12, 1), "secs": 40 * 60},
    ]
    days = minutes_by_day(sessions, BOG)
    assert days[date(2026, 12, 5)] == (35 * 60, 18) and days[date(2026, 12, 3)] == (30 * 60, 0)
    assert streak(days, date(2026, 12, 5), 30) == 3
    assert streak(days, date(2026, 12, 5), 32) == 1  # only the 5th reaches 32 min
    # Today not reached yet: the streak up to yesterday still stands.
    assert streak(days, date(2026, 12, 6), 30) == 3
    assert streak(days, date(2026, 12, 8), 30) == 0


def test_habit_rows_and_blocks():
    reading = {"minutes": 18, "pages": 12, "goal": 30, "streak": 3, "done": False}
    habits = [
        {"templateId": "negentropix.reading", "name": "Leer 30 min", "target": 30, "value": 10, "unit": "min"},
        {"name": "Meditar", "kind": "boolean", "target": 1, "value": 1, "done": True},
        {"name": "Agua", "kind": "metric", "target": 8, "value": 3, "unit": "vasos", "done": False, "streak": 4},
    ]
    rows = habit_rows(reading, habits)
    assert [r["name"] for r in rows] == ["Leer 30 min", "Meditar", "Agua"]
    assert rows[0]["value"] == 18 and rows[0]["pct"] == 60  # the reader's own count wins
    assert habit_blocks(rows) == [
        {"t": "progress", "label": "Leer 30 min", "pct": 60, "sub": "18 de 30 min · racha 3 días"},
        {"t": "progress", "label": "Meditar", "pct": 100, "sub": "hecho"},
        {"t": "progress", "label": "Agua", "pct": 38, "sub": "3 de 8 vasos · racha 4 días"},
    ]
    # No MyLife habits: the reading habit alone, named after the goal.
    assert habit_rows({**reading, "goal": 20, "minutes": 25, "done": True}, [])[0] | {} == {
        "name": "Leer 20 min", "value": 25, "target": 20, "unit": "min", "done": True, "streak": 3, "pct": 100}
    assert habit_rows(None, []) == []


# --- through the API (needs MongoDB) ----------------------------------------------------

needs_mongo = pytest.mark.skipif(not os.environ.get("TEST_MONGO_URI"), reason="set TEST_MONGO_URI")


@needs_mongo
def test_upload_store_relay_and_today(client, world):
    from tests.test_api import ME, pair
    from tests.test_connections import start_connect

    base = world.handler
    life = {"posted": [], "accept": False}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "life.example.com":
            if request.method == "POST" and request.url.path == "/v1/reading/sessions":
                import json
                life["posted"].append(json.loads(request.content))
                return httpx.Response(200 if life["accept"] else 404, json={})
            if request.url.path == "/v1/habits/today":
                return httpx.Response(404, json={"detail": "Not Found"})
            return httpx.Response(200, json=[])
        return base(request)

    client.app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    _, token = pair(client)
    auth = {"Authorization": f"Bearer {token}"}
    now = int(datetime.now(BOG).timestamp())
    s1 = {"id": "aaaaaaaa00000001", "doc": "d" * 32, "title": "Noches blancas", "author": "Dostoyevski",
          "start": now - 1500, "end": now - 100, "secs": 20 * 60, "pages": 14, "startBp": 100, "endBp": 900}
    assert client.post("/api/device/reading-sessions", json={"sessions": [s1]}).status_code == 401
    r = client.post("/api/device/reading-sessions", json={"sessions": [s1]}, headers=auth).json()
    assert r == {"received": 1, "stored": 1, "skipped": 0, "relayed": 0}  # MyLife not connected yet
    r = client.post("/api/device/reading-sessions", json={"sessions": [s1, {**s1, "id": "aaaaaaaa00000002", "secs": 600}]}, headers=auth).json()
    assert r["stored"] == 1  # the first one again: kept once
    # An invalid session is skipped, not the batch (the reader drops it once answered).
    r = client.post("/api/device/reading-sessions", json={"sessions": [{**s1, "id": "x"}]}, headers=auth)
    assert r.status_code == 200 and r.json()["skipped"] == 1 and r.json()["stored"] == 0
    assert client.post("/api/device/reading-sessions", content=b"nope", headers=auth).status_code == 400

    home = client.get("/api/device/home", headers=auth).json()
    assert home["reading"] == {"minutes": 30, "pages": 28, "goal": 30, "streak": 1, "done": True}

    conn = client.post("/api/connections", json={"name": "MyLife", "kind": "auth0", "baseUrl": "https://life.example.com",
                                                 "audience": "https://life.negentropix.app"}, headers=ME).json()
    q = start_connect(client, world, conn["id"])
    client.get(f"/api/connections/callback?state={q['state'][0]}&code=abc", follow_redirects=False)

    # MyLife without the API yet: kept for later, not lost.
    s3 = {**s1, "id": "aaaaaaaa00000003", "secs": 60}
    assert client.post("/api/device/reading-sessions", json={"sessions": [s3]}, headers=auth).json()["relayed"] == 0
    life["accept"] = True
    s4 = {**s1, "id": "aaaaaaaa00000004", "secs": 60}
    assert client.post("/api/device/reading-sessions", json={"sessions": [s4]}, headers=auth).json()["relayed"] == 4
    assert [s["id"] for s in life["posted"][-1]["sessions"]] == ["aaaaaaaa00000001", "aaaaaaaa00000002", "aaaaaaaa00000003", "aaaaaaaa00000004"]

    vida = client.get("/api/device/tab/vida", headers=auth).json()
    assert vida["sections"][0]["id"] == "habits"
    assert vida["sections"][0]["blocks"][0] == {"t": "progress", "label": "Leer 30 min", "pct": 100, "sub": "32 de 30 min"}


@needs_mongo
def test_reading_summary_for_other_apps(client):
    from tests.test_api import ME, OTHER, pair

    _, token = pair(client)
    now = int(datetime.now(BOG).timestamp())
    s = {"id": "bbbbbbbb00000001", "doc": "d" * 32, "title": "Odisea", "author": "Homero", "start": now - 2000, "end": now - 100,
         "secs": 25 * 60, "pages": 12, "startBp": 100, "endBp": 4250}
    client.post("/api/device/reading-sessions", json={"sessions": [s]}, headers={"Authorization": f"Bearer {token}"})
    r = client.get("/api/reading/summary?days=7", headers=ME).json()
    assert r["today"]["minutes"] == 25 and r["today"]["goal"] == 30 and not r["today"]["done"]
    assert len(r["days"]) == 7 and r["days"][-1]["minutes"] == 25
    assert r["recent"] == [{"title": "Odisea", "author": "Homero", "start": s["start"], "end": s["end"], "minutes": 25, "pages": 12, "endPct": 42}]
    assert client.get("/api/reading/summary", headers=OTHER).json()["recent"] == []
    assert client.get("/api/reading/summary?days=0", headers=ME).status_code == 422


def test_parse_upload_is_lenient():
    import json as _json

    from app.reading import parse_upload
    good = {"id": "abcdef0123456789", "start": 1_765_000_000, "end": 1_765_000_900, "secs": 840, "title": "Libro"}
    body = _json.dumps({"sessions": [good, {**good, "id": "x"}, "nope", {**good, "id": "abcdef0123456780", "title": "é" * 300}]}).encode()
    sessions, skipped = parse_upload(body)
    assert [s.id for s in sessions] == ["abcdef0123456789", "abcdef0123456780"] and skipped == 2
    assert len(sessions[1].title) == 200
    # A title cut inside a UTF-8 sequence by an older reader: kept, with U+FFFD.
    raw = b'{"sessions":[{"id":"abcdef0123456781","start":1765000000,"end":1765000900,"secs":840,"title":"Caf\xc3"}]}'
    sessions, skipped = parse_upload(raw)
    assert skipped == 0 and sessions[0].title == "Caf�"
    for bad in (b"not json", b"[]", b'{"sessions": 3}'):
        try:
            parse_upload(bad)
            raise AssertionError(bad)
        except ValueError:
            pass


def test_bogota_day_boundary_and_streak():
    from datetime import date, datetime
    from zoneinfo import ZoneInfo

    from app.reading import minutes_by_day, streak
    bog = ZoneInfo("America/Bogota")
    late = int(datetime(2026, 12, 4, 23, 30, tzinfo=bog).timestamp())  # 04:30 UTC on the 5th
    early = int(datetime(2026, 12, 5, 0, 10, tzinfo=bog).timestamp())
    days = minutes_by_day([{"start": late, "secs": 1800}, {"start": early, "secs": 600}], bog)
    assert days == {date(2026, 12, 4): (1800, 0), date(2026, 12, 5): (600, 0)}
    # Today (the 5th) not reached yet: the streak still counts yesterday.
    assert streak(days, date(2026, 12, 5), 30) == 1
    assert streak(days, date(2026, 12, 6), 30) == 0


def test_by_book():
    from app.reading import by_book

    def s(doc, start, bp0, bp1, **kw):
        return {"doc": doc, "title": f"Libro {doc}", "start": start, "end": start + 1800, "secs": 1800, "pages": 30, "startBp": bp0, "endBp": bp1, **kw}

    got = by_book([
        s("a", ts(2026, 12, 1), 0, 1000),
        s("b", ts(2026, 12, 2), 9000, 10_000),
        s("a", ts(2026, 12, 3), 1000, 2000, title="Renombrado"),
        s("c", ts(2026, 12, 4), 0, 50),
    ], BOG)
    assert [b["id"] for b in got] == ["c", "a", "b"]
    a = got[1]
    assert (a["title"], a["minutes"], a["sessions"], a["days"], a["pct"], a["pagesPerHour"]) == ("Renombrado", 60, 2, 2, 20, 60)
    assert a["leftMinutes"] == 240  # 20 % took an hour
    assert got[0]["leftMinutes"] is None and got[2]["leftMinutes"] is None  # too little read; finished
    assert by_book([], BOG) == []


def test_books_endpoint_is_private(world, client):  # noqa: F811
    from tests.test_api import ME
    r = client.get("/api/reading/books", headers=ME)
    assert r.status_code == 200 and r.json()["books"] == [] and len(r.json()["days"]) == 30
    assert r.json()["goal"] == 30
