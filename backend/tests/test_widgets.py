"""The sleep screen's designer: widgets, templates and the design's API."""

import base64
import io
import os
from datetime import datetime, timedelta

import pytest
from PIL import Image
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
            for w, h in ((4, 2), (8, 6), (24, 3), (6, 38), (24, 38), (38, 3), (38, 24)):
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
        widgets.check_fit([widgets.Widget(**w) for w in t["widgets"]], t.get("rotation", 0))
        img = widgets.compose(t["widgets"], data(), t.get("rotation", 0))
        assert img.size == (480, 800) and set(img.crop((0, 761, 480, 800)).tobytes()) == {255}


def test_rotation():
    """A mark in the corner the person sees as top left lands where the panel needs it."""
    w = widgets._w("a", "text", "list", 0, 0, 6, 3, frame="dark", header=False, body="x")
    corner = {0: (0, 0, 240, 400), 90: (0, 400, 240, 800), 180: (240, 400, 480, 800), 270: (240, 0, 480, 400)}
    for r, box in corner.items():
        panel = widgets.compose([w], data(), r)
        assert panel.size == (480, 800) and set(panel.crop((0, 761, 480, 800)).tobytes()) == {255}
        ink = panel.point(lambda v: 255 - v).getbbox()
        assert box[0] <= ink[0] and box[1] <= ink[1] and ink[2] <= box[2] and ink[3] <= box[3], (r, ink)
        # Seen upright, it is the same drawing in the top left (past the reader's band, where that comes first).
        seen, at = widgets.turn(panel, r), {90: (40, 0), 180: (0, 40)}.get(r, (0, 0))
        assert seen.size == ((800, 480) if r in (90, 270) else (480, 800))
        assert seen.crop((*at, at[0] + 120, at[1] + 60)).tobytes() == widgets.draw_widget(w, data()).tobytes()


def test_widget_validation():
    ok = {"id": "a", "type": "habits", "x": 0, "y": 0, "w": 24, "h": 8}
    assert widgets.Widget(**ok, style="nope").style == "rings"
    for bad in ({"type": "nope"}, {"x": 15}, {"y": 31}, {"w": 2}, {"id": "a b"}, {"w": 25, "h": 25}):
        with pytest.raises(ValidationError):
            widgets.Widget(**{**ok, **bad})


@pytest.mark.skipif(not os.environ.get("TEST_MONGO_URI"), reason="set TEST_MONGO_URI")
def test_design_through_the_api(client):  # noqa: F811
    device, token = pair(client)
    url, auth = f"/api/devices/{device['id']}", {"Authorization": f"Bearer {token}"}
    start = client.get(f"{url}/sleep-design", headers=ME).json()
    assert start["on"] is False and start["designs"] == [] and start["grid"] == {"cols": 24, "rows": 38, "cell": 20}
    assert {c["type"]: c["missing"] for c in start["catalog"]}["agenda"] == "Negentropix"

    ws = [widgets._w("n1", "text", "list", 2, 3, 10, 5, body="Hola mundo", frame="dark"), widgets._w("d1", "date", "month", 12, 10, 12, 10)]
    draft = client.post(f"{url}/sleep-draft", json={"widgets": ws}, headers=ME)
    assert draft.status_code == 200, draft.text
    assert set(draft.json()["pictures"]) == {"n1", "d1"}
    assert client.post(f"{url}/sleep-draft", json={"widgets": ws}, headers=OTHER).status_code == 404
    assert client.post(f"{url}/sleep-draft", json={"widgets": [{**ws[0], "x": 30}]}, headers=ME).status_code == 422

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

    # A design saved on the reader before there was a library joins it, once.
    first = client.get(f"{url}/sleep-design", headers=ME).json()
    assert [d["widgets"] for d in first["designs"]] == [ws] and first["designId"] == first["designs"][0]["id"] and first["on"]
    assert client.get("/api/designs", headers=ME).json() == first["designs"]
    assert client.get("/api/designs", headers=OTHER).json() == []

    # Saving the other sleep settings keeps the design.
    client.patch(url, json={"settings": {"sleep": {"enabled": True, "refreshMinutes": 5}}}, headers=ME)
    assert client.get(f"{url}/sleep-design", headers=ME).json()["designId"] == first["designId"]


@pytest.mark.skipif(not os.environ.get("TEST_MONGO_URI"), reason="set TEST_MONGO_URI")
def test_library(client):  # noqa: F811
    device, token = pair(client)
    url, auth = f"/api/devices/{device['id']}", {"Authorization": f"Bearer {token}"}
    a = client.post("/api/designs", json={"name": "  Día  de trabajo ", "category": "Trabajo", "widgets": [widgets._w("n", "text", "list", 0, 0, 12, 5, body="A")]}, headers=ME)
    assert a.status_code == 201 and a.json()["name"] == "Día de trabajo", a.text
    a = a.json()
    b = client.post("/api/designs", json={"name": "Descanso", "widgets": [widgets._w("n", "text", "list", 0, 0, 12, 5, body="B")]}, headers=ME).json()
    assert [d["name"] for d in client.get("/api/designs", headers=ME).json()] == ["Descanso", "Día de trabajo"]
    assert client.post("/api/designs", json={"name": " ", "widgets": b["widgets"]}, headers=ME).status_code == 422
    assert client.post("/api/designs", json={"name": "x", "widgets": []}, headers=ME).status_code == 422

    pics = client.post(f"{url}/sleep-gallery", headers=ME).json()
    assert set(pics["designs"]) == {a["id"], b["id"]} and set(pics["templates"]) == {t["name"] for t in widgets.TEMPLATES}
    assert client.post(f"{url}/sleep-gallery", headers=OTHER).status_code == 404

    # One click puts it on the reader; the other person's designs are out of reach.
    pic = lambda: client.get("/api/device/sleep-image", headers=auth)  # noqa: E731
    assert pic().status_code == 204
    assert client.post(f"{url}/sleep-use", json={"designId": a["id"]}, headers=ME).json()["settings"]["sleep"]["layout"]["designId"] == a["id"]
    one = pic().headers["ETag"]
    client.post(f"{url}/sleep-use", json={"designId": b["id"]}, headers=ME)
    two = pic().headers["ETag"]
    assert one != two
    assert client.post(f"{url}/sleep-use", json={"designId": "dsg_nope"}, headers=ME).status_code == 404
    assert client.patch(f"/api/designs/{a['id']}", json={"name": "x"}, headers=OTHER).status_code == 404

    # Editing the one in use reaches the reader; renaming or editing another doesn't touch it.
    client.patch(f"/api/designs/{a['id']}", json={"widgets": b["widgets"], "category": ""}, headers=ME)
    r = client.patch(f"/api/designs/{b['id']}", json={"name": "Finde", "category": "Casa"}, headers=ME).json()
    assert (r["name"], r["category"], r["widgets"]) == ("Finde", "Casa", b["widgets"]) and pic().headers["ETag"] == two
    client.patch(f"/api/designs/{b['id']}", json={"widgets": [widgets._w("n", "text", "list", 0, 0, 12, 5, body="C")]}, headers=ME)
    assert pic().headers["ETag"] not in (one, two)

    # In use: it can't be deleted. Back to automatic: it can, and it stays deleted.
    assert client.delete(f"/api/designs/{b['id']}", headers=ME).status_code == 409
    client.post(f"{url}/sleep-use", json={"designId": None}, headers=ME)
    assert pic().status_code == 204
    assert client.delete(f"/api/designs/{b['id']}", headers=ME).status_code == 204
    assert [d["id"] for d in client.get("/api/designs", headers=ME).json()] == [a["id"]]

    # Orientation: kept with the design, handed to the reader, and shown upright on the web.
    wide = [widgets._w("n", "text", "list", 26, 0, 12, 24, body="ancho")]
    assert client.post("/api/designs", json={"name": "x", "widgets": wide}, headers=ME).status_code == 422
    c = client.post("/api/designs", json={"name": "Mesa", "rotation": 270, "widgets": wide}, headers=ME)
    assert c.status_code == 201 and c.json()["rotation"] == 270, c.text
    c = c.json()
    client.post(f"{url}/sleep-use", json={"designId": c["id"]}, headers=ME)
    left = pic()
    assert len(left.content) == 48_000
    size = lambda: Image.open(io.BytesIO(base64.b64decode(client.get(f"{url}/sleep-shown", headers=ME).json()["png"].split(",")[1]))).size  # noqa: E731
    assert size() == (800, 480)
    assert client.patch(f"/api/designs/{c['id']}", json={"rotation": 0}, headers=ME).status_code == 422
    assert client.patch(f"/api/designs/{c['id']}", json={"rotation": 45}, headers=ME).status_code == 422
    assert client.patch(f"/api/designs/{c['id']}", json={"rotation": 90}, headers=ME).json()["rotation"] == 90
    assert pic().headers["ETag"] != left.headers["ETag"]
    client.patch(f"/api/designs/{c['id']}", json={"rotation": 0, "widgets": b["widgets"]}, headers=ME)
    pic()
    assert size() == (480, 800)
    assert client.get("/api/designs", headers=ME).json()[0]["rotation"] == 0  # one saved without it
