"""Calculated data and the charts drawn from any data."""

import os
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest

from app import widgets
from app.charts import SIZES, STYLES, one, points, short
from app.compute import Recipe, Table, run, to_table
from tests.test_api import ME, OTHER
from tests.test_apps import life, ready, turn_on  # noqa: F401 (fixtures)
from tests.test_connections import client, world  # noqa: F401 (fixtures)

NOW = datetime(2026, 12, 25, 22, tzinfo=ZoneInfo("America/Bogota"))  # already the 26th in UTC


def F(*fields):
    return [{"key": k, "label": label, "type": t} for k, label, t in fields]


SPENT = Table([
    {"c": "Comida", "a": -30000, "d": "2026-12-26T02:00:00Z", "x": True},   # the 25th here
    {"c": "Taxi", "a": -10000, "d": "2026-12-25T10:00:00-05:00", "x": False},
    {"c": "comída", "a": -5000, "d": "2026-12-01", "x": True},
    {"c": None, "a": None, "d": "2026-11-30", "x": None},
], F(("c", "Categoría", "text"), ("a", "Monto", "money"), ("d", "Fecha", "datetime"), ("x", "Pagado", "boolean")))


def do(*steps, table=SPENT, tables=None):
    done = [s.model_dump() for s in Recipe(source="s", steps=list(steps)).steps]
    return run(table, done, tables or {}, NOW)


def rows(*steps, **k):
    t, _, wrong = do(*steps, **k)
    assert wrong is None, wrong
    return t.rows


def filt(field, op, value=None):
    return len(rows({"do": "filter", "field": field, "op": op, "value": value}))


def test_filters():
    assert [filt("c", "eq", "COMIDA"), filt("c", "contains", "omid"), filt("c", "ne", "Taxi"), filt("c", "empty"), filt("c", "notEmpty")] == [2, 2, 3, 1, 3]
    assert [filt("a", "lt", -9000), filt("a", "gte", "-10000"), filt("a", "eq", -5000), filt("a", "gt", ""), filt("x", "yes"), filt("x", "no")] == [2, 2, 1, 4, 2, 2]
    assert [filt("d", "today"), filt("d", "past", 25), filt("d", "next", 3), filt("d", "thisMonth"), filt("d", "lt", "2026-12-01"), filt("d", "gte", "2026-12-01")] == [2, 3, 2, 3, 1, 3]


def test_calculations_keep_their_kind():
    def calc(op, field="a", table=SPENT, **k):
        t, _, wrong = do({"do": "calc", "key": "n", "field": field, "op": op, **k}, table=table)
        assert wrong is None, wrong
        return [r["n"] for r in t.rows], t.fields[-1]["type"]

    assert calc("abs") == ([30000, 10000, 5000, None], "money")
    assert calc("mul", number=2) == ([-60000, -20000, -10000, None], "money")
    assert calc("div", other="a") == ([1, 1, 1, None], "number")
    assert calc("div", number=0)[0] == [None] * 4
    assert calc("pct", number=-60000) == ([50, 16.6667, 8.3333, None], "percent")
    assert calc("running") == ([-30000, -40000, -45000, -45000], "money")
    assert calc("days", "d") == ([0, 0, -24, -25], "number")
    values, kind = calc("share")
    assert kind == "percent" and round(sum(v for v in values if v)) == 100
    # What can't be done says why, and where.
    for step, why in (({"field": "c", "op": "abs"}, "no es un número"), ({"field": "a", "op": "add"}, "falta el segundo"), ({"field": "zz", "op": "abs"}, "ya no está"), ({"field": "a", "op": "days"}, "no es una fecha")):
        assert why in do({"do": "limit", "n": 3}, {"do": "calc", "key": "n", **step})[2][1]
    assert do({"do": "limit", "n": 3}, {"do": "sort", "field": "zz"})[2][0] == 1


def test_group_sort_and_join():
    total = [{"key": "t", "op": "sum", "field": "a"}, {"key": "n", "op": "count"}, {"key": "m", "op": "avg", "field": "a", "label": "Media"}]
    t, stages, _ = do({"do": "filter", "field": "a", "op": "notEmpty"}, {"do": "group", "aggs": total})
    assert t.record and t.rows == [{"t": -45000, "n": 3, "m": -15000}] and len(stages) == 3
    assert [f["label"] for f in t.fields] == ["Suma de monto", "Cuántos", "Media"]
    assert rows({"do": "group", "by": "c", "aggs": total[:1]})[-1] == {"c": "Sin dato", "t": 0}
    # By day or month, in the person's time zone and in order.
    assert [r["d"] for r in rows({"do": "group", "by": "d", "aggs": total[1:2]})] == ["2026-11-30", "2026-12-01", "2026-12-25"]
    by_month, _, _ = do({"do": "group", "by": "d", "unit": "month", "aggs": total[1:2]})
    assert [(r["d"], r["n"]) for r in by_month.rows] == [("2026-11-01", 1), ("2026-12-01", 3)] and by_month.fields[0]["type"] == "month"

    assert [r["a"] for r in rows({"do": "sort", "field": "a", "desc": True})] == [-5000, -10000, -30000, None]
    assert rows({"do": "sort", "field": "c"})[-1]["c"] is None

    budget = Table([{"cat": "Comida", "max": 100000}, {"cat": "Comida", "max": 1}], F(("cat", "Categoría", "text"), ("max", "Monto", "money")))
    j = {"do": "join", "key": "p", "sourceId": "b"}
    t, _, _ = do({**j, "left": "c", "right": "cat"}, tables={"b": ("Topes", budget)})
    assert [r["p_max"] for r in t.rows] == [100000, None, 100000, None] and t.fields[-1]["label"] == "Monto (Topes)"
    assert [r["p_max"] for r in rows(j, tables={"b": ("Topes", budget)})] == [100000] * 4
    assert "ya no existe" in do(j)[2][1]


def test_any_answer_is_a_table():
    t = to_table([{"id": 1, "user": {"name": "Ana", "tags": []}, "at": "2026-12-01T10:00:00Z", "ok": True, "price": "12.5", "l": [1]}, {"id": 2}])
    assert {f["key"]: f["type"] for f in t.fields} == {"id": "number", "user.name": "text", "at": "datetime", "ok": "boolean", "price": "number"}
    assert to_table(7).rows == [{"value": 7}] and to_table([3, 4]).fields[0]["type"] == "number"
    assert to_table({"a": 1}).record and to_table([]).rows == [] and to_table("hola").fields[0]["type"] == "text"


def test_what_a_chart_picks():
    when = Table([{"d": "2026-12-25", "m": 5}, {"d": "2026-12-23", "m": 9}, {"d": None, "m": 1}], F(("d", "Día", "date"), ("m", "Minutos", "minutes")))
    assert [(a, b) for a, b, _ in points({}, when, NOW)[0]] == [("23 dic", 9), ("hoy", 5)]  # oldest first
    assert one({}, when) == (15, "minutes", "suma de minutos") and one({"how": "max"}, when)[0] == 9
    levels = Table([{"s": 1}, {"s": 3}], F(("s", "Gravedad", "number")))
    assert one({}, levels) == (2, "number", "registros") and one({"valueField": "s"}, levels)[0] == 4
    record = Table([{"a": 5, "b": 7, "n": 1}], F(("a", "Gastado", "money"), ("b", "Recibido", "money"), ("n", "Cuántos", "number")), True)
    assert [p[:2] for p in points({}, record, NOW)[0]] == [("Gastado", 5), ("Recibido", 7)]  # one axis: only money
    assert [short(v, "money", NOW) for v in (1_219_500, 185_000, -52_000, 9_500, 250_000_000)] == ["$1,2 M", "$185 k", "-$52 k", "$9.500", "$250 M"]


TABLES = {
    "many": ([{"n": f"Nombre largo {i}", "v": i * 1000 + 1, "p": i} for i in range(40)], F(("n", "Nombre", "text"), ("v", "Valor", "money"), ("p", "Parte", "percent"))),
    "one": ([{"n": "Uno", "v": 5, "p": 100}], F(("n", "Nombre", "text"), ("v", "Valor", "number"), ("p", "Parte", "percent"))),
    "empty": ([], F(("v", "Valor", "number"))), "zero": ([{"v": 0}, {"v": 0}], F(("v", "Valor", "number"))),
    "nothing": ([{"v": None}], F(("v", "Valor", "number"))), "words": ([{"t": "hola"}], F(("t", "Texto", "text"))),
    "mixed": ([{"v": -5}, {"v": 5}, {"v": None}], F(("v", "Valor", "money"))), "record": ({"a": 1.5, "b": -2}, F(("a", "A", "number"), ("b", "B", "number"))),
    "guessed": ([{"x": 1, "y": {"z": "2026-01-01"}}, {"x": 2}], None),
}


@pytest.mark.parametrize("style", STYLES)
def test_every_chart_with_any_data(style):
    """Nothing breaks and nothing is drawn outside, from the smallest widget to a whole panel."""
    for name, (content, fields) in TABLES.items():
        for w, h in ((4, 2), (6, 5), SIZES[style], (24, 38)):
            for more in ({}, {"goal": 10, "how": "max"}, {"labelField": "gone", "valueField": "gone", "columns": ["gone"]}):
                doc = widgets.Widget(id="a", type="data", style=style, x=0, y=0, w=w, h=h, sourceId="s", **more).model_dump(exclude_none=True)
                data = widgets.Data(NOW, sources={"s": {"id": "s", "name": "Dato", "ok": True, "data": content, "fields": fields}})
                img = widgets.draw_widget(doc, data)  # not the safe one: any error shows here
                assert img.size == (w * 20, h * 20), (name, style)
                assert set(img.crop((0, 0, 3, h * 20)).tobytes()) == {255}, (name, style, w, h)


@pytest.mark.skipif(not os.environ.get("TEST_MONGO_URI"), reason="set TEST_MONGO_URI")
def test_calculated_through_the_api(ready, world, life):  # noqa: F811
    c = ready
    turn_on(c, world)
    base = c.post("/api/apps/mylife/catalog/balances/save", json={"name": "Saldos", "fields": ["name", "balance"]}, headers=ME).json()
    total = {"do": "group", "aggs": [{"key": "t", "op": "sum", "field": "balance", "label": "Total"}]}
    calls = len(life["calls"])
    tried = c.post("/api/sources/compute", json={"source": base["id"], "steps": [{"do": "filter", "field": "balance", "op": "notEmpty"}, total]}, headers=ME).json()
    assert tried["rows"] == [{"t": 1234567}] and tried["record"] and tried["error"] is None and len(tried["stages"]) == 3
    assert tried["inputs"][base["id"]]["total"] == 2 and len(life["calls"]) == calls + 1
    broken = c.post("/api/sources/compute", json={"source": base["id"], "steps": [{"do": "sort", "field": "zz"}]}, headers=ME).json()
    assert broken["step"] == 0 and broken["error"]
    assert c.post("/api/sources/compute", json={"source": base["id"]}, headers=OTHER).json()["error"]
    assert c.post("/api/sources/derived", json={"name": "X", "source": base["id"], "steps": [{"do": "sort", "field": "zz"}]}, headers=ME).status_code == 422

    d = c.post("/api/sources/derived", json={"name": "Total", "source": base["id"], "steps": [total]}, headers=ME)
    assert d.status_code == 201, d.text
    d = d.json()
    assert d["from"] == base["id"] and c.post(f"/api/sources/{d['id']}/preview", headers=ME).json()["screen"]["lines"] == ["Total  $1.234.567"]
    assert c.get(f"/api/sources/{d['id']}/fields", headers=ME).json()["fields"] == [{"key": "t", "label": "Total", "type": "money"}]
    # From another calculated one, but never in a circle, and nothing in use can go.
    two = c.post("/api/sources/derived", json={"name": "Doble", "source": d["id"], "steps": [{"do": "calc", "key": "x", "field": "t", "op": "mul", "number": 2}]}, headers=ME).json()
    assert c.put(f"/api/sources/derived/{d['id']}", json={"name": "Total", "source": two["id"], "steps": []}, headers=ME).status_code == 422
    assert c.put(f"/api/sources/derived/{base['id']}", json={"name": "Total", "source": two["id"], "steps": []}, headers=ME).status_code == 422
    assert c.put(f"/api/sources/derived/{d['id']}", json={"name": "T", "source": base["id"], "steps": []}, headers=OTHER).status_code == 404
    gone = c.delete(f"/api/sources/{base['id']}", headers=ME)
    assert gone.status_code == 409 and "Total" in gone.json()["detail"]

    w = {"id": "p", "type": "data", "style": "bars", "x": 0, "y": 0, "w": 12, "h": 7}
    pic = c.post(f"/api/sources/{base['id']}/picture", json=w, headers=ME)
    assert pic.status_code == 200 and pic.json()["png"].startswith("data:image/png")
    assert c.post(f"/api/sources/{base['id']}/picture", json=w, headers=OTHER).status_code == 404
    # Off, the calculation says why instead of an old number.
    c.put("/api/apps/mylife", json={"on": False}, headers=ME)
    assert "apagada" in c.post(f"/api/sources/{two['id']}/preview", headers=ME).json()["error"]
    assert c.delete(f"/api/sources/{two['id']}", headers=ME).status_code == 204
