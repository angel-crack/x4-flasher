"""The Negentropix Systems apps. They come with eink: always listed, off until the person turns
them on, and each one says itself what data it has (its catalog, see docs/catalog.md).
Adding another app is one entry here."""

import json
from typing import Any
from urllib.parse import urlencode

from fastapi import Request
from pydantic import BaseModel, Field, ValidationError

from .config import Settings
from .connectors import ConnectorError, fetch

APPS: dict[str, dict] = {
    "negentropix": {"name": "Negentropix", "description": "Tickets, tareas, sprints, proyectos y agenda.",
                    "url": "https://negentropix.app", "audience": "https://api.negentropix.app", "catalog": "/api/catalog"},
    "mylife": {"name": "Dawn", "description": "Dinero, hábitos y lectura.",
               "url": "https://life.negentropix.app", "audience": "https://life.negentropix.app", "catalog": "/v1/catalog"},
    "rally": {"name": "Rally", "description": "Partidos, reservas, torneos y nivel de pádel.",
              "url": "https://rally.negentropix.app", "audience": "https://rally.negentropix.app", "catalog": "/api/catalog",
              "soon": True},  # not published yet: shown, but it can't be turned on
}

CATALOG_BYTES = 256 * 1024
DATASET_BYTES = 512 * 1024


def app_url(key: str, settings: Settings) -> str:
    return settings.app_urls.get(key) or APPS[key]["url"]


def is_soon(key: str, settings: Settings) -> bool:
    return bool(APPS[key].get("soon")) and key not in settings.app_urls


def is_on(conn: dict | None) -> bool:
    return bool(conn and conn.get("refreshSealed") and not conn.get("off"))


def app_of(conn: dict) -> str | None:
    """Which of the apps a connection is, by its API identifier."""
    if conn.get("kind") != "auth0":
        return None
    return next((k for k, a in APPS.items() if a["audience"] == conn.get("audience")), None)


async def app_connection(db, owner: str, key: str) -> dict | None:
    """The person's connection to an app (the authorized one, if there were several)."""
    found = await db.connections.find({"ownerSub": owner, "kind": "auth0", "audience": APPS[key]["audience"]}).to_list(20)
    return next((c for c in found if c.get("refreshSealed")), found[0] if found else None)


# --- the catalog, as any app has to publish it --------------------------------------------

class CatalogField(BaseModel):
    key: str = Field(min_length=1, max_length=60)
    label: str = Field(min_length=1, max_length=60)
    type: str = Field(default="text", max_length=20)
    description: str = Field(default="", max_length=300)


class CatalogOption(BaseModel):
    value: str = Field(max_length=60)
    label: str = Field(max_length=60)


class CatalogParam(BaseModel):
    key: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,39}$")
    label: str = Field(max_length=60)
    type: str = Field(pattern="^(number|choice)$")
    default: int | str
    min: int = 0
    max: int = 1000
    options: list[CatalogOption] = Field(default_factory=list, max_length=50)


class CatalogDataset(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9-]{1,60}$")
    name: str = Field(min_length=1, max_length=60)
    group: str = Field(default="", max_length=60)
    description: str = Field(default="", max_length=600)
    shape: str = Field(default="list", pattern="^(list|record)$")
    path: str = Field(pattern=r"^/[A-Za-z0-9/_-]{1,200}$")
    fields: list[CatalogField] = Field(min_length=1, max_length=40)
    params: list[CatalogParam] = Field(default_factory=list, max_length=8)


class Catalog(BaseModel):
    datasets: list[CatalogDataset] = Field(max_length=200)


async def _ask(request: Request, conn: dict, path: str, max_bytes: int) -> tuple[int, Any]:
    s = request.app.state
    return await fetch(conn, path, db=s.db, http=s.http, auth0=s.auth0, box=s.box, settings=s.settings, max_bytes=max_bytes)


async def read_catalog(request: Request, key: str, conn: dict) -> list[CatalogDataset]:
    name = APPS[key]["name"]
    status, body = await _ask(request, conn, APPS[key]["catalog"], CATALOG_BYTES)
    if status == 404:
        raise ConnectorError(f"{name} todavía no publica su catálogo de datos")
    if status >= 400:
        raise ConnectorError(f"{name} respondió HTTP {status}")
    try:
        return Catalog.model_validate(body).datasets
    except ValidationError as exc:
        raise ConnectorError(f"El catálogo de {name} no tiene el formato esperado") from exc


def dataset_path(d: CatalogDataset, params: dict, tz: str) -> str:
    """The dataset's address with the chosen parameters; what isn't valid is left to its default."""
    query: dict[str, Any] = {}
    for p in d.params:
        value = params.get(p.key, p.default)
        if p.type == "number":
            try:
                value = min(max(int(value), p.min), p.max)
            except (TypeError, ValueError):
                value = p.default
        elif value not in [o.value for o in p.options]:
            value = p.default
        query[p.key] = value
    return f"{d.path}?{urlencode({**query, 'tz': tz})}"


async def read_dataset(request: Request, key: str, conn: dict, d: CatalogDataset, path: str) -> Any:
    status, body = await _ask(request, conn, path, DATASET_BYTES)
    if status >= 400:
        raise ConnectorError(f"{APPS[key]['name']} respondió HTTP {status}")
    wanted = "items" if d.shape == "list" else "item"
    if not isinstance(body, dict) or not isinstance(body.get(wanted), list if d.shape == "list" else dict):
        raise ConnectorError(f"{APPS[key]['name']} no devolvió «{d.name}» con el formato esperado")
    return body[wanted]


def json_size(data: Any) -> int:
    return len(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode())
