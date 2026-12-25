"""The sleep screen's designer: widgets, templates and the design's API."""

import os
from datetime import datetime, timedelta

import pytest
from pydantic import ValidationError

from app import sleep, widgets
from app.agenda import agenda_items
from tests.test_agenda import DAY, EVENTS
from tests.test_api import ME, OTHER, _png_bits, client, pair  # noqa: F401 (fixture)
from tests.test_habits import rows
from tests.test_presets import BOG, TENANTS

NOW = datetime(2026, 12, 4, 10, 20, tzinfo=BOG)


def data():
    hs = rows()
    d = widgets.Data(NOW, habits=hs, reading=hs[0])
    for t, k in widgets.KINDS.items():
        if k.preset and t != "agenda":
            d.presets[(t, 0)] = {"lines": ["Uno  $1.000", "   dos", "", "x" * 200] * 5, "stat": {"value": "$1.234.567", "label": "algo", "note": "nota"}}
    for n in (1, 2, 3):
        d.presets[("agenda", n)] = {"type": "a", "title": "Agenda", "lines": ["x"], "agenda": {"days": n, "items": agenda_items(EVENTS, TENANTS, DAY, BOG)}}
    return d


def test_every_widget_draws_at_any_size():
    d = data()
    for t, k in widgets.KINDS.items():
        for style in k.styles:
            for w, h in ((4, 2), (8, 6), (24, 3), (6, 38), (24, 38)):
                for frame, size, header in (("none", "s", True), ("dark", "l", False), ("box", "l", True)):
                    img = widgets.draw_widget(widgets._w("a", t, style, 0, 0, w, h, frame=frame, size=size, header=header), d)
                    assert img.size == (w * 20, h * 20), (t, style, w, h)


def test_empty_data_draws_too():
    d = widgets.Data(NOW)
    for t in ("habits", "reading", "date", "text", "data"):
        for style in widgets.KINDS[t].styles:
            widgets.draw_widget(widgets._w("a", t, style, 0, 0, 12, 8), d)
    # A widget without its data says so instead of taking the screen down.
    assert widgets.draw_safely(widgets._w("a", "tickets", "list", 0, 0, 12, 8), d).size == (240, 160)


def test_templates_fit_without_overlaps():
    for t in widgets.TEMPLATES:
        seen = set()
        for w in t["widgets"]:
            cells = {(x, y) for x in range(w["x"], w["x"] + w["w"]) for y in range(w["y"], w["y"] + w["h"])}
            assert not cells & seen, (t["name"], w["id"])
            seen |= cells
        img = widgets.compose(t["widgets"], data())
        assert img.size == (480, 800) and set(img.crop((0, 761, 480, 800)).tobytes()) == {255}


def test_widget_validation():
    ok = {"id": "a", "type": "habits", "x": 0, "y": 0, "w": 24, "h": 8}
    assert widgets.Widget(**ok, style="nope").style == "rings"
    for bad in ({"type": "nope"}, {"x": 1}, {"y": 31}, {"w": 2}, {"id": "a b"}):
        with pytest.raises(ValidationError):
            widgets.Widget(**{**ok, **bad})


@pytest.mark.skipif(not os.environ.get("TEST_MONGO_URI"), reason="set TEST_MONGO_URI")
def test_design_through_the_api(client):  # noqa: F811
    device, token = pair(client)
    url, auth = f"/api/devices/{device['id']}", {"Authorization": f"Bearer {token}"}
    start = client.get(f"{url}/sleep-design", headers=ME).json()
    assert start["on"] is False and start["widgets"] == [] and start["grid"] == {"cols": 24, "rows": 38, "cell": 20}
    assert {c["type"]: c["missing"] for c in start["catalog"]}["agenda"] == "Negentropix"

    ws = [widgets._w("n1", "text", "list", 2, 3, 10, 5, body="Hola mundo", frame="dark"), widgets._w("d1", "date", "month", 12, 10, 12, 10)]
    draft = client.post(f"{url}/sleep-draft", json={"widgets": ws}, headers=ME)
    assert draft.status_code == 200, draft.text
    assert set(draft.json()["pictures"]) == {"n1", "d1"}
    assert client.post(f"{url}/sleep-draft", json={"widgets": ws}, headers=OTHER).status_code == 404
    assert client.post(f"{url}/sleep-draft", json={"widgets": [{**ws[0], "x": 20}]}, headers=ME).status_code == 422

    # No screens marked "en reposo": the design alone turns it on, and the reader gets those very pictures.
    sl = {"enabled": True, "refreshMinutes": 15, "layout": {"on": True, "widgets": ws}}
    assert client.patch(url, json={"settings": {"sleep": sl}}, headers=ME).status_code == 200
    r = client.get("/api/device/sleep-image?battery=50", headers=auth)
    assert r.status_code == 200 and len(r.content) == 48000
    piece = sleep.from_bits(r.content).crop((40, 60, 240, 160)).convert("L")
    import base64
    import io

    from PIL import Image
    drawn = Image.open(io.BytesIO(base64.b64decode(draft.json()["pictures"]["n1"].split(",", 1)[1]))).convert("L")
    assert piece.tobytes() == drawn.tobytes()
    assert client.get("/api/device/sleep-image?battery=42", headers={**auth, "If-None-Match": r.headers["ETag"]}).status_code == 304
    assert _png_bits(client.get(f"{url}/sleep-shown", headers=ME).json()["png"])[:766 * 60] == r.content[:766 * 60]

    # Saving the other sleep settings keeps the design; turning it off keeps it for later.
    client.patch(url, json={"settings": {"sleep": {"enabled": True, "refreshMinutes": 5}}}, headers=ME)
    assert client.get(f"{url}/sleep-design", headers=ME).json()["widgets"] == ws
    client.patch(url, json={"settings": {"sleep": {**sl, "layout": {"on": False, "widgets": ws}}}}, headers=ME)
    assert client.get("/api/device/sleep-image", headers=auth).status_code == 204
    assert client.get(f"{url}/sleep-design", headers=ME).json() | {"catalog": 0, "templates": 0, "grid": 0} == {
        "on": False, "widgets": ws, "catalog": 0, "templates": 0, "grid": 0}
