"""The web's library: upload, sort and delete books, and the access code of the reader's catalog."""

import base64
import tempfile
from typing import Annotated
from urllib.parse import unquote

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ..auth import CurrentPrincipal
from ..config import Settings, get_settings
from ..deps import iso, new_id, not_found, now
from ..epub import BadBook, document_id, inspect, thumbnail
from ..library import NO_IMAGES, chunks, files, public, used_bytes
from ..security import hash_token, new_code

router = APIRouter(prefix="/api/library", tags=["library"])

CODE_LENGTH = 12  # about 59 bits, still typeable on the reader
MB = 1024 * 1024


async def _get(request: Request, principal, book_id: str) -> dict:
    b = await request.app.state.db.books.find_one({"_id": book_id, "ownerSub": principal.sub}, NO_IMAGES)
    if b is None:
        raise not_found("Ese libro ya no está")
    return b


def _with_thumb(b: dict) -> dict:
    return public(b) | {"thumb": "data:image/jpeg;base64," + base64.b64encode(b["thumb"]).decode() if b.get("thumb") else None}


@router.get("")
async def library(request: Request, principal: CurrentPrincipal, settings: Annotated[Settings, Depends(get_settings)]) -> dict:
    db = request.app.state.db
    books = await db.books.find({"ownerSub": principal.sub}, {"cover": 0}).sort("addedAt", -1).to_list(2000)
    access = await db.catalogAccess.find_one({"_id": principal.sub})
    return {
        "books": [_with_thumb(b) for b in books],
        "usedBytes": sum(b["size"] for b in books), "maxBytes": settings.library_max_mb * MB, "maxFileBytes": settings.book_max_mb * MB,
        "catalog": {"url": settings.public_url.rstrip("/") + "/opds", "user": "lector", "active": access is not None,
                    "createdAt": iso((access or {}).get("createdAt")), "lastUsedAt": iso((access or {}).get("lastUsedAt"))},
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload(request: Request, principal: CurrentPrincipal, settings: Annotated[Settings, Depends(get_settings)],
                 x_file_name: Annotated[str, Header(max_length=2000)] = "") -> dict:
    """The body is the EPUB itself; its name (percent-encoded) only serves when it has no title."""
    db, limit = request.app.state.db, settings.book_max_mb * MB
    too_big = HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, f"El archivo pasa de {settings.book_max_mb} MB.")
    if int(request.headers.get("content-length") or 0) > limit:
        raise too_big
    with tempfile.SpooledTemporaryFile(max_size=2 * MB) as f:
        size = 0
        async for piece in request.stream():
            size += len(piece)
            if size > limit:
                raise too_big
            f.write(piece)
        if await used_bytes(db, principal.sub) + size > settings.library_max_mb * MB:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, f"No cabe: la biblioteca admite {settings.library_max_mb} MB en total.")
        try:
            info = await run_in_threadpool(inspect, f)
        except BadBook as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
        doc = await run_in_threadpool(document_id, f, size)
        if same := await db.books.find_one({"ownerSub": principal.sub, "doc": doc}, {"title": 1}):
            raise HTTPException(status.HTTP_409_CONFLICT, f"Ya lo tienes: «{same['title']}».")
        f.seek(0)
        file_id = await files(db).upload_from_stream(f"{doc}.epub", f)
    name = unquote(x_file_name).rsplit("/", 1)[-1].removesuffix(".epub").strip()[:200]
    book = {
        "_id": new_id("bok"), "ownerSub": principal.sub, "doc": doc, "title": info["title"] or name or "Sin título", "author": info["author"],
        "language": info["language"], "shelf": "", "queued": True, "size": size, "fileId": file_id, "cover": info["cover"],
        "thumb": await run_in_threadpool(thumbnail, info["cover"]) if info["cover"] else None, "addedAt": now(), "downloadedAt": None,
    }
    try:
        await db.books.insert_one(book)
    except Exception:
        await files(db).delete(file_id)  # no file without its book (two uploads of the same one at once)
        raise
    return _with_thumb(book)


class BookPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    author: str | None = Field(default=None, max_length=120)
    shelf: str | None = Field(default=None, max_length=40)
    queued: bool | None = None


@router.patch("/{book_id}")
async def update(book_id: str, body: BookPatch, request: Request, principal: CurrentPrincipal) -> dict:
    await _get(request, principal, book_id)
    changes = {k: v.strip() if isinstance(v, str) else v for k, v in body.model_dump(exclude_none=True).items()}
    if changes.get("title") == "":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "El título no puede quedar vacío")
    db = request.app.state.db
    if changes:
        await db.books.update_one({"_id": book_id}, {"$set": changes})
    return _with_thumb(await db.books.find_one({"_id": book_id}, {"cover": 0}))


@router.delete("/{book_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete(book_id: str, request: Request, principal: CurrentPrincipal) -> None:
    """The book and its file. Its reading sessions stay, and so does the copy on the reader."""
    b = await _get(request, principal, book_id)
    db = request.app.state.db
    await db.books.delete_one({"_id": book_id})
    await files(db).delete(b["fileId"])


@router.get("/{book_id}/file")
async def download(book_id: str, request: Request, principal: CurrentPrincipal) -> StreamingResponse:
    b = await _get(request, principal, book_id)
    return StreamingResponse(chunks(request.app.state.db, b), media_type="application/epub+zip", headers={"Content-Length": str(b["size"])})


@router.post("/access")
async def new_access(request: Request, principal: CurrentPrincipal) -> dict:
    """A new code for the reader's catalog. Shown once (only its hash is kept); the previous one stops working."""
    code = new_code(CODE_LENGTH).lower()
    await request.app.state.db.catalogAccess.replace_one(
        {"_id": principal.sub}, {"codeHash": hash_token(code), "createdAt": now(), "lastUsedAt": None}, upsert=True)
    return {"code": code}


@router.delete("/access/code", status_code=status.HTTP_204_NO_CONTENT)
async def drop_access(request: Request, principal: CurrentPrincipal) -> None:
    await request.app.state.db.catalogAccess.delete_one({"_id": principal.sub})
