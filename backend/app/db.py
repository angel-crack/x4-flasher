"""MongoDB connection and indexes (PyMongo's native async client)."""

import asyncio
import logging

from pymongo import ASCENDING, AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

log = logging.getLogger(__name__)


async def connect(uri: str, db_name: str, attempts: int = 10) -> tuple[AsyncMongoClient, AsyncDatabase]:
    """Connects and pings, retrying for a few seconds (containers may start in any order)."""
    client: AsyncMongoClient = AsyncMongoClient(uri, serverSelectionTimeoutMS=3000, tz_aware=True)
    for attempt in range(1, attempts + 1):
        try:
            await client[db_name].command("ping")
            break
        except PyMongoError as exc:
            if attempt == attempts:
                raise
            log.warning("MongoDB not ready (%s), retrying %d/%d", exc.__class__.__name__, attempt, attempts)
            await asyncio.sleep(1.5)
    return client, client[db_name]


async def ensure_indexes(db: AsyncDatabase) -> None:
    """Idempotent: safe to run on every start."""
    await db.devices.create_index([("tokenHash", ASCENDING)], unique=True, name="token_unique")
    await db.devices.create_index([("ownerSub", ASCENDING), ("createdAt", ASCENDING)], name="owner_created")
    # Pairing codes are short-lived: Mongo deletes them once expiresAt passes.
    await db.pairings.create_index([("expiresAt", ASCENDING)], expireAfterSeconds=0, name="ttl")
    await db.pairings.create_index([("code", ASCENDING)], unique=True, name="code_unique")
    # Connections and data items (the person's other apps).
    await db.oauthStates.create_index([("expiresAt", ASCENDING)], expireAfterSeconds=0, name="ttl")
    await db.connections.create_index([("ownerSub", ASCENDING), ("name", ASCENDING)], name="owner_name")
    await db.sources.create_index([("ownerSub", ASCENDING), ("name", ASCENDING)], name="owner_name")
    # Ready-made screens, cached a few minutes (Mongo drops them once stale).
    await db.presetCache.create_index([("expiresAt", ASCENDING)], expireAfterSeconds=0, name="ttl")
    await db.sleepDesigns.create_index([("ownerSub", ASCENDING), ("category", ASCENDING), ("name", ASCENDING)], name="owner_category_name")
    # Reading sessions from readers: one per (person, session id), so uploads can be retried.
    await db.readingSessions.create_index([("ownerSub", ASCENDING), ("id", ASCENDING)], unique=True, name="owner_id_unique")
    await db.readingSessions.create_index([("ownerSub", ASCENDING), ("start", ASCENDING)], name="owner_start")
    await db.readingSessions.create_index([("ownerSub", ASCENDING), ("relayed", ASCENDING)], name="owner_relayed")
    # The library: a file once per person, and the reader's code to browse it.
    await db.books.create_index([("ownerSub", ASCENDING), ("doc", ASCENDING)], unique=True, name="owner_doc_unique")
    await db.catalogAccess.create_index([("codeHash", ASCENDING)], unique=True, name="code_unique")
