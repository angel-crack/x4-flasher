"""eink API + web app (served at https://eink.negentropix.app)."""

import logging
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .auth import TokenVerifier
from .auth0 import Auth0Client
from .config import get_settings
from .db import connect, ensure_indexes
from .routers import apps, connections, designs, device, devices, health, library, me, opds, phone, presets, sources, reading
from .secrets_box import SecretBox

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("eink")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    client, db = await connect(settings.mongo_uri, settings.mongo_db)
    await ensure_indexes(db)
    app.state.db = db
    app.state.settings = settings
    app.state.verifier = TokenVerifier(settings) if settings.auth_mode == "auth0" else None
    # Outgoing calls (Auth0, connected apps). Tests put a mock transport here first.
    app.state.http = getattr(app.state, "http", None) or httpx.AsyncClient()
    app.state.auth0 = Auth0Client(settings, app.state.http) if settings.connect_enabled else None
    app.state.box = SecretBox(settings.token_key)
    log.info(
        "Started (%s, auth=%s, db=%s, allowed=%d emails + %d subs, web=%s, connect=%s)",
        settings.environment, settings.auth_mode, settings.mongo_db,
        len(settings.allowed_email_set), len(settings.allowed_sub_set), settings.static_dir.is_dir(),
        settings.connect_enabled,
    )
    yield
    await app.state.http.aclose()
    await client.close()


def create_app() -> FastAPI:
    settings = get_settings()
    docs = None if settings.environment == "production" else "/api/docs"
    app = FastAPI(title="eink API", lifespan=lifespan, docs_url=docs, redoc_url=None, openapi_url=None if docs is None else "/api/openapi.json")
    for r in (health.router, me.router, device.router, devices.router, designs.router, connections.router, sources.router, presets.router, reading.router, phone.router, library.router, opds.router, apps.router):
        app.include_router(r)
    if settings.static_dir.is_dir():
        # The web app (flasher + device management). API routes above take precedence.
        app.mount("/", StaticFiles(directory=settings.static_dir, html=True), name="web")
    return app


app = create_app()
