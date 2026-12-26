"""The library: EPUBs in, the web's list, and the catalog the reader downloads from."""

import base64
import hashlib
import io
import re
import zipfile
from urllib.parse import quote
from xml.etree import ElementTree

import pytest
from PIL import Image

from app.epub import BadBook, document_id, inspect
from tests.test_api import ME, client, pair  # noqa: F401 (client is a fixture)

OTHER = {"X-Dev-User": "other@example.com"}


def epub(title="Título de prueba", author="Ana Ejemplo", cover=True, extra=None, opf=None, pad=0):
    img = io.BytesIO()
    Image.new("RGB", (900, 1400), "navy").save(img, "PNG")
    opf = opf or (
        '<package xmlns="http://www.idpf.org/2007/opf"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f"<dc:title>{title}</dc:title><dc:creator>{author}</dc:creator><dc:language>es</dc:language><meta name='cover' content='c1'/></metadata>"
        '<manifest><item id="c1" href="img/mi%20portada.png" media-type="image/png"/></manifest></package>')
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        files = {"mimetype": "application/epub+zip",
                 "META-INF/container.xml": '<container xmlns="urn:x"><rootfiles><rootfile full-path="OEBPS/a.opf"/></rootfiles></container>',
                 "OEBPS/a.opf": opf, **({"OEBPS/img/mi portada.png": img.getvalue()} if cover else {}), "relleno": b"x" * pad, **(extra or {})}
        for k, v in files.items():
            z.writestr(zipfile.ZipInfo(k), v)  # a fixed date: the same book has the same bytes a second later
    return out.getvalue()


def test_inspect():
    got = inspect(io.BytesIO(epub()))
    assert (got["title"], got["author"], got["language"]) == ("Título de prueba", "Ana Ejemplo", "es")
    assert Image.open(io.BytesIO(got["cover"])).size[1] <= 540
    assert inspect(io.BytesIO(epub(cover=False)))["cover"] is None
    enc = '<encryption><EncryptedData><EncryptionMethod Algorithm="{}"/></EncryptedData></encryption>'
    fonts = {"META-INF/encryption.xml": enc.format("http://www.idpf.org/2008/embedding")}
    assert inspect(io.BytesIO(epub(extra=fonts)))["title"]
    for bad in (b"nada", b"PK\x03\x04roto", epub(opf="<roto"), epub(opf='<!DOCTYPE a [<!ENTITY b "c">]><a/>'),
                epub(extra={"META-INF/encryption.xml": enc.format("http://www.w3.org/2001/04/xmlenc#aes256-cbc")})):
        with pytest.raises(BadBook):
            inspect(io.BytesIO(bad))


def test_document_id_reads_the_same_places_as_the_reader():
    data = bytes(range(256)) * 40  # 10240 bytes: offsets 0, 1024, 4096
    want = hashlib.md5(data[:1024] + data[1024:2048] + data[4096:5120]).hexdigest()
    assert document_id(io.BytesIO(data), len(data)) == want


def put(client, data, who=ME, name="libro.epub"):  # noqa: F811
    return client.post("/api/library", content=data, headers={**who, "X-File-Name": quote(name)})


def test_library(client):  # noqa: F811
    r = put(client, epub(pad=300_000))
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["title"] == "Título de prueba" and b["queued"] and b["thumb"].startswith("data:image/jpeg")
    assert put(client, epub(pad=300_000)).status_code == 409
    assert put(client, b"no soy un libro").status_code == 422
    assert put(client, epub(title=""), name="Mi archivo ñ.epub").json()["title"] == "Mi archivo ñ"
    got = client.get("/api/library", headers=ME).json()
    assert len(got["books"]) == 2 and got["usedBytes"] > 300_000 and not got["catalog"]["active"]

    url = f"/api/library/{b['id']}"
    assert client.get(url + "/file", headers=ME).content == epub(pad=300_000)
    assert client.patch(url, json={"shelf": " Novela ", "title": "Otro"}, headers=ME).json()["shelf"] == "Novela"
    assert client.patch(url, json={"title": "  "}, headers=ME).status_code == 422
    for call in (client.get(url + "/file", headers=OTHER), client.patch(url, json={"title": "x"}, headers=OTHER), client.delete(url, headers=OTHER)):
        assert call.status_code == 404
    assert client.get("/api/library", headers=OTHER).json()["books"] == []
    assert client.get("/api/library").status_code in (401, 403)
    assert client.delete(url, headers=ME).status_code == 204
    assert client.get(url + "/file", headers=ME).status_code == 404
    assert put(client, epub(pad=300_000)).status_code == 201  # the file went too: it can come back


def test_limits(client, monkeypatch):  # noqa: F811
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "book_max_mb", 0)
    assert put(client, epub()).status_code == 413
    monkeypatch.setattr(get_settings(), "book_max_mb", 50)
    monkeypatch.setattr(get_settings(), "library_max_mb", 0)
    assert put(client, epub()).status_code == 413


def test_catalog(client):  # noqa: F811
    basic = lambda code: {"Authorization": "Basic " + base64.b64encode(f"lector:{code}".encode()).decode()}  # noqa: E731
    r = client.get("/opds")
    assert r.status_code == 401 and "Basic" in r.headers["WWW-Authenticate"]
    b = put(client, epub(title="A &amp; B &lt;raro&gt;")).json()
    client.patch(f"/api/library/{b['id']}", json={"shelf": "Ciencia & más"}, headers=ME)
    old = client.post("/api/library/access", headers=ME).json()["code"]
    code = client.post("/api/library/access", headers=ME).json()["code"]
    assert client.get("/opds", headers=basic(old)).status_code == 401
    assert client.get("/opds", headers=basic(code.upper())).status_code == 200  # a capital typed on the reader is fine
    auth = basic(code)
    root = client.get("/opds", headers=auth)
    ElementTree.fromstring(root.content)
    assert "Para el lector" in root.text and "Ciencia &amp; más" in root.text
    shelf = re.search(r'href="(/opds/shelf[^"]+)"', root.text).group(1).replace("&amp;", "&")
    feed = client.get(shelf, headers=auth)
    ElementTree.fromstring(feed.content)
    assert "A &amp; B &lt;raro&gt;" in feed.text
    assert "raro" in client.get("/opds/search", params={"q": "RARO"}, headers=auth).text
    assert "raro" not in client.get("/opds/search", params={"q": ".*z"}, headers=auth).text
    assert client.get(f"/opds/book/{b['id']}/cover.jpg", headers=auth).content[:2] == b"\xff\xd8"
    got = client.get(f"/opds/book/{b['id']}.epub", headers=auth)
    assert got.content == epub(title="A &amp; B &lt;raro&gt;") and int(got.headers["content-length"]) == len(got.content)
    after = client.get("/api/library", headers=ME).json()
    assert after["books"][0]["downloadedAt"] and not after["books"][0]["queued"] and after["catalog"]["lastUsedAt"]
    # Another person's code opens their own library only.
    theirs = basic(client.post("/api/library/access", headers=OTHER).json()["code"])
    assert client.get(f"/opds/book/{b['id']}.epub", headers=theirs).status_code == 404
    assert client.delete("/api/library/access/code", headers=ME).status_code == 204
    assert client.get("/opds", headers=auth).status_code == 401


def test_catalog_pages(client):  # noqa: F811
    for i in range(21):
        assert put(client, epub(title=f"Libro {i:02}", cover=False)).status_code == 201
    code = client.post("/api/library/access", headers=ME).json()["code"]
    first = client.get("/opds/all", auth=("lector", code)).text
    assert first.count("<entry>") == 20 and 'rel="next" href="/opds/all?page=2"' in first
    second = client.get("/opds/all?page=2", auth=("lector", code)).text
    assert second.count("<entry>") == 1 and 'rel="next"' not in second and "Libro 20" in second
