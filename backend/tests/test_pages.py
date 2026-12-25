from app.drawing import font, plain
from app.pages import render
from app.presets import clip
from tests.test_api import ME, client, pair  # noqa: F401 (client is a fixture)


def test_plain_drops_what_the_font_cannot_draw():
    assert plain("Padel 🎾") == "Padel" and plain("🎾 Padel") == "Padel"
    assert plain("   Cert 🔒") == "   Cert"  # the indent stays
    assert plain("Listo ✓ – 4 °C…") == "Listo ✓ – 4 °C…"


def test_spaces_in_a_title_are_not_a_column():
    assert clip("   ABA |    Call manager   caído ") == "   ABA | Call manager caído"


def test_a_page_never_overflows():
    img = render({"title": "Un título larguísimo que no cabe " * 3, "lines": ["Etiqueta muy larga " * 6 + "   $1.000"] * 60}, 3, 5)
    assert img.size == (480, 800)
    assert not any(img.getpixel((x, y)) < 128 for x in (*range(0, 18), *range(463, 480)) for y in range(700))
    assert font(20).getname()[0] == font(20, True).getname()[0] == "Ubuntu"


def test_page_preview_is_not_saved(client):
    device, _ = pair(client)
    url = f"/api/devices/{device['id']}"
    before = client.get("/api/devices", headers=ME).json()[0]["settings"]
    r = client.post(f"{url}/page-preview", json={"screen": {"type": "text", "title": "Hola 🎾", "body": "a"}, "page": 2, "total": 3}, headers=ME)
    assert r.status_code == 200 and r.json()["png"].startswith("data:image/png;base64,")
    assert client.get("/api/devices", headers=ME).json()[0]["settings"] == before
    assert client.post(f"{url}/page-preview", json={"screen": {"type": "nada"}}, headers=ME).status_code == 422
    assert client.post("/api/devices/no-existe/page-preview", json={"screen": {"type": "status"}}, headers=ME).status_code == 404
