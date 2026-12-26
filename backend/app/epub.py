"""What the library needs from an EPUB: title, author, language, cover, whether it is
copy-protected, and the document id the reader gives it. Nothing is written back."""

import hashlib
import io
import posixpath
import zipfile
from typing import BinaryIO
from urllib.parse import unquote
from xml.etree import ElementTree

from PIL import Image

MAX_XML = 5 * 1024 * 1024
MAX_COVER = 20 * 1024 * 1024
MAX_PIXELS = 40_000_000
COVER_BOX = (360, 540)
# Scrambled fonts, not a protected book.
FONT_ONLY = {"http://www.idpf.org/2008/embedding", "http://ns.adobe.com/pdf/enc#RC"}


class BadBook(Exception):
    """Not something the reader could open; the message is for the person."""


def document_id(f: BinaryIO, size: int) -> str:
    """KOReader's partial MD5 as the firmware computes it (KOReaderDocumentId.cpp): 1 KB at 0
    and at 1024·4^i. The same id its reading sessions carry."""
    md5 = hashlib.md5(usedforsecurity=False)
    for offset in (0, *(1024 << (2 * i) for i in range(11))):
        if offset < size:
            f.seek(offset)
            md5.update(f.read(1024))
    return md5.hexdigest()


def _read(z: zipfile.ZipFile, name: str, limit: int) -> bytes:
    """One file of the book, never unpacking more than `limit` (a tiny zip can hold gigabytes)."""
    with z.open(name) as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise BadBook("El archivo tiene partes demasiado grandes.")
    return data


def _xml(data: bytes) -> ElementTree.Element:
    if b"<!ENTITY" in data:
        raise BadBook("El EPUB tiene un formato que no se admite.")
    return ElementTree.fromstring(data)


def _tag(e: ElementTree.Element) -> str:
    return e.tag.rsplit("}", 1)[-1] if isinstance(e.tag, str) else ""


def _protected(z: zipfile.ZipFile, names: set[str]) -> bool:
    if "META-INF/rights.xml" in names or "META-INF/license.lcpl" in names:
        return True
    if "META-INF/encryption.xml" not in names:
        return False
    root = _xml(_read(z, "META-INF/encryption.xml", MAX_XML))
    return any(_tag(e) == "EncryptionMethod" and e.get("Algorithm") not in FONT_ONLY for e in root.iter())


def _cover(z: zipfile.ZipFile, names: set[str], folder: str, items: list[ElementTree.Element], cover_id: str | None) -> bytes | None:
    """The cover as a small JPEG, or None: a book without one is still a book."""
    images = [i for i in items if (i.get("media-type") or "").startswith("image/")]
    named = lambda i: "cover" in f"{i.get('id')} {i.get('href')}".lower()  # noqa: E731
    # The best match first.
    rank = lambda i: 0 if "cover-image" in (i.get("properties") or "").split() else 1 if cover_id and i.get("id") == cover_id else 2 if named(i) else 3  # noqa: E731
    pick = min(images, key=rank, default=None)
    if pick is not None and rank(pick) == 3:
        pick = None
    if pick is None:
        return None
    name = posixpath.normpath(posixpath.join(folder, unquote(pick.get("href") or "")))
    if name not in names:
        return None
    try:
        img = Image.open(io.BytesIO(_read(z, name, MAX_COVER)))
        if img.width * img.height > MAX_PIXELS:
            return None
        img.draft("RGB", COVER_BOX)
        img = img.convert("RGBA") if img.mode in ("P", "LA", "RGBA") else img.convert("RGB")
        if img.mode == "RGBA":
            img = Image.alpha_composite(Image.new("RGBA", img.size, "white"), img).convert("RGB")
        img.thumbnail(COVER_BOX)
        return jpeg(img, 82)
    except (BadBook, OSError, ValueError, Image.DecompressionBombError, SyntaxError):
        return None


def jpeg(img: Image.Image, quality: int) -> bytes:
    out = io.BytesIO()
    img.save(out, "JPEG", quality=quality, progressive=False)  # the reader decodes baseline JPEG
    return out.getvalue()


def thumbnail(cover: bytes) -> bytes:
    img = Image.open(io.BytesIO(cover))
    img.thumbnail((120, 180))
    return jpeg(img, 75)


def inspect(f: BinaryIO) -> dict:
    """{title, author, language, cover}; BadBook when the reader couldn't open it."""
    try:
        with zipfile.ZipFile(f) as z:
            names = set(z.namelist())
            if "META-INF/container.xml" not in names:
                raise BadBook("No es un EPUB válido.")
            if _protected(z, names):
                raise BadBook("Este EPUB tiene protección anticopia (DRM) y el lector no podría abrirlo.")
            root = _xml(_read(z, "META-INF/container.xml", MAX_XML))
            opf = next((e.get("full-path") for e in root.iter() if _tag(e) == "rootfile" and e.get("full-path")), None)
            if opf not in names:
                raise BadBook("El EPUB está incompleto.")
            package = _xml(_read(z, opf, MAX_XML))
            found: dict[str, list[str]] = {"title": [], "creator": [], "language": []}
            items, cover_id = [], None
            for e in package.iter():
                tag = _tag(e)
                if tag in found and (text := " ".join("".join(e.itertext()).split())):
                    found[tag].append(text)
                elif tag == "item":
                    items.append(e)
                elif tag == "meta" and e.get("name") == "cover":
                    cover_id = e.get("content")
            return {
                "title": (found["title"] or [""])[0][:200], "author": ", ".join(found["creator"][:3])[:120],
                "language": (found["language"] or [""])[0][:20], "cover": _cover(z, names, posixpath.dirname(opf), items, cover_id),
            }
    except (zipfile.BadZipFile, ElementTree.ParseError, KeyError, RuntimeError, NotImplementedError, EOFError, OSError, ValueError) as exc:
        raise BadBook("No es un EPUB válido.") from exc
