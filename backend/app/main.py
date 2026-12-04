"""eink API + web app (served at https://eink.negentropix.app)."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .auth import TokenVerifier
from .config import get_settings
from .db import connect, ensure_indexes
from .routers import device, devices, health, me

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("eink")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    client, db = await connect(settings.mongo_uri, settings.mongo_db)
    await ensure_indexes(db)
    app.state.db = db
    app.state.verifier = TokenVerifier(settings) if settings.auth_mode == "auth0" else None
    log.info(
        "Started (%s, auth=%s, db=%s, allowed=%d emails + %d subs, web=%s)",
        settings.environment, settings.auth_mode, settings.mongo_db,
        len(settings.allowed_email_set), len(settings.allowed_sub_set), settings.static_dir.is_dir(),
    )
    yield
    await client.close()


def create_app() -> FastAPI:
    settings = get_settings()
    docs = None if settings.environment == "production" else "/api/docs"
    app = FastAPI(title="eink API", lifespan=lifespan, docs_url=docs, redoc_url=None, openapi_url=None if docs is None else "/api/openapi.json")
    for r in (health.router, me.router, device.router, devices.router):
        app.include_router(r)
    if settings.static_dir.is_dir():
        # The web app (flasher + device management). API routes above take precedence.
        app.mount("/", StaticFiles(directory=settings.static_dir, html=True), name="web")
    return app


app = create_app()
