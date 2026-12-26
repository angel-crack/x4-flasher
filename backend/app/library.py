"""The person's books, kept in MongoDB (files in GridFS, bucket "books"), so they travel in
the database's backups and need no disk of their own.

    books: {_id, ownerSub, doc, title, author, language, shelf, queued, size, fileId,
            cover, thumb, addedAt, downloadedAt}

`doc` is the reader's own id for the file, which ties a book to its reading sessions."""

from gridfs.asynchronous import AsyncGridFSBucket
from pymongo.asynchronous.database import AsyncDatabase

from .deps import iso

NO_IMAGES = {"cover": 0, "thumb": 0}


def files(db: AsyncDatabase) -> AsyncGridFSBucket:
    return AsyncGridFSBucket(db, bucket_name="books")


async def used_bytes(db: AsyncDatabase, owner: str) -> int:
    got = await (await db.books.aggregate([{"$match": {"ownerSub": owner}}, {"$group": {"_id": None, "n": {"$sum": "$size"}}}])).to_list(1)
    return got[0]["n"] if got else 0


def public(b: dict) -> dict:
    return {k: b.get(k) for k in ("doc", "title", "author", "language", "shelf", "queued", "size")} | {
        "id": b["_id"], "addedAt": iso(b.get("addedAt")), "downloadedAt": iso(b.get("downloadedAt")),
    }


async def chunks(db: AsyncDatabase, book: dict, done=None):
    """The file in pieces; `done` runs only when all of it was handed over."""
    stream = await files(db).open_download_stream(book["fileId"])
    try:
        while data := await stream.readchunk():
            yield data
    finally:
        await stream.close()
    if done:
        await done()
