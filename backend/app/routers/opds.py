"""The library as an OPDS 1.2 catalog, which the reader's firmware already browses and
downloads from (Leer → Catálogos OPDS). Read only; signed in with the code made in the web
(HTTP Basic, any user name). Feeds stay small: the reader has little memory."""

import re
from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import quote
from xml.sax.saxutils import escape, quoteattr

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from ..deps import not_found, now
from ..library import NO_IMAGES, chunks
from ..security import hash_token, normalize_code

router = APIRouter(prefix="/opds", tags=["opds"])

PAGE = 20
FEED = "application/atom+xml;profile=opds-catalog;kind="
_UNPRINTABLE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff\ud800-\udfff]")


async def catalog_owner(request: Request, basic: Annotated[HTTPBasicCredentials | None, Depends(HTTPBasic(auto_error=False))]) -> str:
    db = request.app.state.db
    code = normalize_code(basic.password).lower() if basic else ""
    access = await db.catalogAccess.find_one_and_update({"codeHash": hash_token(code)}, {"$set": {"lastUsedAt": now()}}) if code else None
    if access is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong code", headers={"WWW-Authenticate": 'Basic realm="eink"'})
    return access["_id"]


Owner = Annotated[str, Depends(catalog_owner)]


def _text(s: str) -> str:
    return escape(_UNPRINTABLE.sub("", s))


def _link(rel: str, href: str, type_: str) -> str:
    return f"<link rel={quoteattr(rel)} href={quoteattr(href)} type={quoteattr(type_)}/>"


def _feed(id_: str, title: str, entries: list[str], links: list[str], kind: str) -> Response:
    links = [_link("start", "/opds", FEED + "navigation"), _link("search", "/opds/search?q={searchTerms}", FEED + "acquisition"), *links]
    body = (f'<?xml version="1.0" encoding="UTF-8"?>\n<feed xmlns="http://www.w3.org/2005/Atom"><id>urn:eink:{_text(id_)}</id>'
            f"<title>{_text(title)}</title><updated>{_when(None)}</updated>{''.join(links)}{''.join(entries)}</feed>")
    return Response(body.encode(), media_type=FEED + kind)


def _when(d: datetime | None) -> str:
    return (d or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _folder(title: str, href: str, count: int) -> str:
    return (f"<entry><id>urn:eink:{_text(href)}</id><title>{_text(title)}</title><updated>{_when(None)}</updated>"
            f'<content type="text">{count} {"libro" if count == 1 else "libros"}</content>{_link("subsection", href, FEED + "acquisition")}</entry>')


def _book(b: dict) -> str:
    links = [_link("http://opds-spec.org/acquisition", f"/opds/book/{b['_id']}.epub", "application/epub+zip")]
    if b.get("hasCover"):
        links.append(_link("http://opds-spec.org/image", f"/opds/book/{b['_id']}/cover.jpg", "image/jpeg"))
    author = f"<author><name>{_text(b['author'])}</name></author>" if b.get("author") else ""
    about = " · ".join(x for x in (b.get("shelf"), f"{b['size'] / 1024 / 1024:.1f} MB", "ya descargado" if b.get("downloadedAt") else "") if x)
    return (f"<entry><id>urn:eink:{b['_id']}</id><title>{_text(b['title'])}</title>{author}<updated>{_when(b.get('addedAt'))}</updated>"
            f'<content type="text">{_text(about)}</content>{"".join(links)}</entry>')


async def _books(request: Request, owner: str, title: str, path: str, query: dict, page: int, order: list) -> Response:
    db = request.app.state.db
    found = await db.books.aggregate([
        {"$match": {"ownerSub": owner, **query}}, {"$sort": dict(order)}, {"$skip": (page - 1) * PAGE}, {"$limit": PAGE + 1},
        {"$addFields": {"hasCover": {"$ne": [{"$ifNull": ["$cover", None]}, None]}}}, {"$project": NO_IMAGES},
    ], collation={"locale": "es", "strength": 1})
    books = await found.to_list(PAGE + 1)
    at = lambda n: f"{path}{'&' if '?' in path else '?'}page={n}"  # noqa: E731
    links = ([_link("previous", at(page - 1), FEED + "acquisition")] if page > 1 else []) + ([_link("next", at(page + 1), FEED + "acquisition")] if len(books) > PAGE else [])
    return _feed(path, title, [_book(b) for b in books[:PAGE]], links, "acquisition")


Page = Annotated[int, Query(ge=1, le=1000)]
BY_TITLE = [("title", 1), ("_id", 1)]


@router.get("")
async def root(request: Request, owner: Owner) -> Response:
    db = request.app.state.db
    total = await db.books.count_documents({"ownerSub": owner})
    queued = await db.books.count_documents({"ownerSub": owner, "queued": True})
    shelves = await (await db.books.aggregate([
        {"$match": {"ownerSub": owner, "shelf": {"$nin": ["", None]}}}, {"$group": {"_id": "$shelf", "n": {"$sum": 1}}}, {"$sort": {"_id": 1}}, {"$limit": 40},
    ], collation={"locale": "es"})).to_list(40)
    entries = ([_folder("Para el lector", "/opds/queue", queued)] if queued else []) + [_folder("Todos los libros", "/opds/all", total)]
    entries += [_folder(s["_id"], f"/opds/shelf?name={quote(s['_id'], safe='')}", s["n"]) for s in shelves]
    return _feed("root", "Mi biblioteca", entries, [], "navigation")


@router.get("/queue")
async def queue(request: Request, owner: Owner, page: Page = 1) -> Response:
    return await _books(request, owner, "Para el lector", "/opds/queue", {"queued": True}, page, [("addedAt", -1), ("_id", 1)])


@router.get("/all")
async def everything(request: Request, owner: Owner, page: Page = 1) -> Response:
    return await _books(request, owner, "Todos los libros", "/opds/all", {}, page, BY_TITLE)


@router.get("/shelf")
async def shelf(request: Request, owner: Owner, name: Annotated[str, Query(min_length=1, max_length=40)], page: Page = 1) -> Response:
    return await _books(request, owner, name, f"/opds/shelf?name={quote(name, safe='')}", {"shelf": name}, page, BY_TITLE)


@router.get("/search")
async def search(request: Request, owner: Owner, q: Annotated[str, Query(max_length=100)] = "", page: Page = 1) -> Response:
    like = {"$regex": re.escape(q.strip()), "$options": "i"}
    return await _books(request, owner, f"Buscar: {q}", f"/opds/search?q={quote(q, safe='')}", {"$or": [{"title": like}, {"author": like}]}, page, BY_TITLE)


@router.get("/book/{book_id}.epub")
async def book_file(book_id: str, request: Request, owner: Owner) -> StreamingResponse:
    db = request.app.state.db
    b = await db.books.find_one({"_id": book_id, "ownerSub": owner}, NO_IMAGES)
    if b is None:
        raise not_found()

    async def done():
        await db.books.update_one({"_id": book_id}, {"$set": {"queued": False, "downloadedAt": now()}})

    return StreamingResponse(chunks(db, b, done), media_type="application/epub+zip", headers={"Content-Length": str(b["size"])})


@router.get("/book/{book_id}/cover.jpg")
async def cover(book_id: str, request: Request, owner: Owner) -> Response:
    b = await request.app.state.db.books.find_one({"_id": book_id, "ownerSub": owner}, {"cover": 1})
    if b is None or not b.get("cover"):
        raise not_found()
    return Response(bytes(b["cover"]), media_type="image/jpeg")
