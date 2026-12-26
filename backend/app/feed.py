"""What a reader shows: builds the feed JSON from the device's settings.

Feed v1 is deliberately small and flat so the firmware can parse it with a
streaming JSON parser in a few KB of RAM:

    {"v": 1, "serverTime": "...", "refreshMinutes": 15,
     "device": {"id": "...", "name": "..."},
     "screens": [{"type": "text", "app": "", "title": "...", "lines": ["...", "..."]}]}

Every screen has a `type`, a `title` and plain-text `lines`, so a reader that
doesn't know a type can still draw it as text. A `data` screen shows one data
item (a call to one of the person's connections) and also carries its JSON in
`data` (or `error`), for firmware that wants to draw it its own way.
"""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import Request

from .compute import Table, day, inputs_of, run, to_table
from .config import Settings, get_settings
from .connectors import ConnectorError, fetch, select
from .presets import APPS, PRESETS, TITLE_WIDTH, Ctx, clip, money, preset_screen
from .sleep import custom_widgets, sleep_screen_indexes, sleep_settings

MAX_LINES = 40
LINE_CHARS = 120

DAYS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]

# Screen types the web app can add. Sources that need another service say so
# until they are connected.
SCREEN_TYPES = {
    "status": "Estado del lector",
    "text": "Texto libre",
    "data": "Un dato de tus conexiones",
    **{p.type: f"{APPS[p.app]['name']} · {p.label}" for p in PRESETS.values()},
}

DEFAULT_SCREENS = [{"type": "status"}]


def _status(device: dict, now: datetime) -> dict:
    return {
        "type": "status",
        "title": f"{DAYS[now.weekday()].capitalize()} {now.day} {MONTHS[now.month - 1]}",
        "lines": [
            now.strftime("%H:%M"),
            device.get("name") or "Mi lector",
            "Conectado a eink.negentropix.app",
        ],
    }


def build_screen(screen: dict, device: dict, now: datetime, data: dict | None = None) -> dict:
    kind = screen.get("type")
    if kind == "data":
        return data_screen(screen, data)
    if kind == "status":
        return _status(device, now)
    if kind == "text":
        body = str(screen.get("body") or "")
        return {"type": "text", "title": str(screen.get("title") or ""), "lines": body.splitlines()[:40]}
    title = SCREEN_TYPES.get(kind, kind or "Pantalla")
    return {"type": kind or "unknown", "title": title, "lines": ["Fuente aún no conectada."]}


async def build_feed(request: Request, device: dict, settings: Settings, now_utc: datetime, *, for_sleep: bool = False) -> dict:
    prefs = device.get("settings") or {}
    tz = ZoneInfo(prefs.get("timezone") or settings.default_timezone)
    now = now_utc.astimezone(tz)
    screens = prefs.get("screens") or DEFAULT_SCREENS
    data = await _screens_data(request, device, screens)
    ctx = Ctx(request, device["ownerSub"], now)
    presets = await asyncio.gather(*(preset_screen(ctx, s) for s in screens if s.get("type") in PRESETS))
    if not for_sleep:  # only the sleep screen draws these; the reader has little RAM
        presets = [{k: v for k, v in p.items() if k not in ("agenda", "stat")} for p in presets]
    built = iter(presets)
    return {
        "v": 1,
        "serverTime": now.isoformat(timespec="seconds"),
        "refreshMinutes": int(prefs.get("refreshMinutes") or settings.default_refresh_minutes),
        "device": {"id": device["_id"], "name": device.get("name") or ""},
        "screens": [with_app(next(built) if s.get("type") in PRESETS else build_screen(s, device, now, data.get(s.get("sourceId"))))
                    for s in screens],
        # The sleep screen (see sleep.py): the reader asks /api/device/sleep-image this often.
        "sleep": {"enabled": sleep_on(device), "refreshSeconds": sleep_settings(device)["refreshMinutes"] * 60},
    }


def with_app(screen: dict) -> dict:
    """Which of the person's apps a screen comes from ("negentropix", "mylife" or ""),
    so the reader's hub can put it under Trabajo or Vida."""
    preset = PRESETS.get(screen.get("type"))
    return {**screen, "app": preset.app if preset else ""}


def sleep_on(device: dict) -> bool:
    return sleep_settings(device)["enabled"] and bool(sleep_screen_indexes(device) or custom_widgets(device))


# --- data screens ---------------------------------------------------------------

async def _screens_data(request: Request, device: dict, screens: list[dict]) -> dict[str, dict]:
    ids = list(dict.fromkeys(s["sourceId"] for s in screens if s.get("type") == "data" and s.get("sourceId")))
    if not ids:
        return {}
    found = await request.app.state.db.sources.find({"_id": {"$in": ids}, "ownerSub": device["ownerSub"]}).to_list(50)
    results = await asyncio.gather(*(source_data(request, src) for src in found))
    return {r["id"]: r for r in results}


def data_screen(screen: dict, result: dict | None) -> dict:
    if result is None:
        return {"type": "data", "title": screen.get("title") or "Dato", "lines": ["Ese dato ya no existe."], "error": "missing"}
    out = {"type": "data", "title": screen.get("title") or result["name"]}
    if result["ok"]:
        fields = result.get("fields")
        out["lines"] = field_lines(result["data"], fields) if fields else to_lines(result["data"])
        if not result.get("derived"):  # its lines are enough for the reader
            out["data"] = result["data"]
    else:
        out["lines"] = ["No se pudo actualizar:", result["error"]]
        out["error"] = result["error"]
    return out


NUMBERS = ("number", "money", "percent", "minutes")


def format_value(value: object, kind: str, now: datetime) -> str:
    """One catalog field as a person reads it, or "" when there is nothing to say."""
    if value is None or value == "":
        return ""
    if kind == "boolean":
        return "sí" if value else "no"
    if kind in NUMBERS and isinstance(value, (int, float)):
        if kind == "money":
            return money(round(value * 100))
        if kind == "minutes":
            hours, minutes = divmod(round(value), 60)
            return f"{hours} h {minutes} min" if hours and minutes else f"{hours} h" if hours else f"{minutes} min"
        text = f"{value:,.2f}".rstrip("0").rstrip(".").replace(",", " ").replace(".", ",").replace(" ", ".")
        return f"{text} %" if kind == "percent" else text
    if kind == "month":
        when = day(value, now.tzinfo)
        return f"{MONTHS[when.month - 1]}{f' {when.year}' if when.year != now.year else ''}" if when else str(value)
    if kind in ("date", "datetime"):
        try:
            when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return str(value)
        if when.tzinfo:
            when = when.astimezone(now.tzinfo)
        name = "hoy" if when.date() == now.date() else "mañana" if when.date() == now.date() + timedelta(days=1) else f"{when.day} {MONTHS[when.month - 1]}"
        if when.date().year != now.year:
            name += f" {when.year}"
        return name if kind == "date" else f"{when:%H:%M}" if name == "hoy" else f"{name} {when:%H:%M}"
    return str(value)


def field_lines(data: object, fields: list[dict], now: datetime | None = None) -> list[str]:
    """A list: one line per record, its main number (the first) flush right (two spaces do that). A record: a line per field."""
    now = now or datetime.now(ZoneInfo(get_settings().default_timezone))
    if isinstance(data, dict):
        found = [(f["label"], format_value(data.get(f["key"]), f["type"], now)) for f in fields]
        return [f"{label}  {text}" for label, text in found if text][:MAX_LINES] or ["(vacío)"]
    lines = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict):
            continue
        texts = []
        for f in fields:
            value = item.get(f["key"])
            if f["type"] == "boolean":  # "Pagado" says it; "sí" alone doesn't
                text = f["label"] if value else ""
            else:
                text = format_value(value, f["type"], now)
                # A bare number means nothing without its name, unless it opens the line.
                if f["type"] == "number" and text and texts:
                    text = f"{f['label'].lower()} {text}"
            if text:
                texts.append((clip(text, TITLE_WIDTH), f["type"] in NUMBERS))
        right = next((i for i in range(1, len(texts)) if texts[i][1]), None)
        left = " · ".join(t for i, (t, _) in enumerate(texts) if i != right)
        lines.append((clip(left, TITLE_WIDTH) + (f"  {texts[right][0]}" if right is not None else "")) or "—")
    return lines[:MAX_LINES] or ["Nada por ahora."]


def _scalar(v: object) -> str:
    if v is None:
        return "—"
    if isinstance(v, bool):
        return "sí" if v else "no"
    return str(v)


def _item_line(item: object) -> str:
    if isinstance(item, dict):
        for key in ("title", "name", "summary", "subject", "text", "label"):
            if isinstance(item.get(key), str) and item[key].strip():
                return item[key]
        return ", ".join(f"{k}: {_scalar(v)}" for k, v in item.items() if not isinstance(v, (dict, list)))
    if isinstance(item, list):
        return json.dumps(item, ensure_ascii=False)
    return _scalar(item)


def to_lines(data: object) -> list[str]:
    """Plain text for any JSON: text by lines, lists one item per line (its title
    or name when it has one), objects as `key: value`."""
    if isinstance(data, str):
        lines = data.splitlines()
    elif isinstance(data, list):
        lines = ["• " + _item_line(x) for x in data] or ["(vacío)"]
    elif isinstance(data, dict):
        lines = [f"{k}: {_item_line(v) if isinstance(v, dict) else (f'{len(v)} elementos' if isinstance(v, list) else _scalar(v))}" for k, v in data.items()] or ["(vacío)"]
    else:
        lines = [_scalar(data)]
    lines = [ln if len(ln) <= LINE_CHARS else ln[: LINE_CHARS - 1] + "…" for ln in lines]
    return lines[:MAX_LINES]


MAX_DEPTH = 4  # data made from data made from data…


async def source_data(request: Request, source: dict, *, force: bool = False, depth: int = 0) -> dict:
    """{id, name, ok, status?, data?, fields?, error?, fetchedAt}. Asked for once per request, however many things show it."""
    if source.get("from"):
        return await _derived(request, source, force, depth)
    asked = request.scope.setdefault("sourceData", {})
    key = (source["_id"], source.get("rev"))
    if key not in asked:
        asked[key] = asyncio.ensure_future(_fetched(request, source, force))
    return await asked[key]


async def read_inputs(request: Request, owner: str, ids: list[str], *, force: bool = False, depth: int = 0) -> dict[str, dict]:
    found = await request.app.state.db.sources.find({"_id": {"$in": ids}, "ownerSub": owner}).to_list(len(ids))
    return {r["id"]: r for r in await asyncio.gather(*(source_data(request, s, force=force, depth=depth) for s in found))}


def calculate(source_id: str, steps: list[dict], inputs: dict[str, dict], now: datetime) -> tuple[Table | None, list, tuple[int | None, str] | None]:
    """What the steps give, from data already read: (table, fields at each step, what went wrong)."""
    for i in inputs_of(source_id, steps):
        if i not in inputs:
            return None, [], (None, "Uno de los datos que usa ya no existe")
        if not inputs[i]["ok"]:
            return None, [], (None, f"«{inputs[i]['name']}»: {inputs[i]['error']}")
    tables = {i: (r["name"], to_table(r["data"], r.get("fields"))) for i, r in inputs.items()}
    return run(tables[source_id][1], steps, tables, now)


async def _derived(request: Request, source: dict, force: bool, depth: int) -> dict:
    """A calculated one: nothing is stored, its data are (see compute.py)."""
    out = {"id": source["_id"], "name": source["name"], "derived": True}
    if depth >= MAX_DEPTH:
        return out | {"ok": False, "error": "Demasiados datos encadenados", "fetchedAt": datetime.now(UTC).isoformat()}
    inputs = await read_inputs(request, source["ownerSub"], inputs_of(source["from"], source["steps"]), force=force, depth=depth + 1)
    out["fetchedAt"] = min((r["fetchedAt"] for r in inputs.values()), default=datetime.now(UTC).isoformat())
    now = datetime.now(ZoneInfo(request.app.state.settings.default_timezone))
    table, _, wrong = calculate(source["from"], source["steps"], inputs, now)
    if wrong:
        step, why = wrong
        return out | {"ok": False, "error": why if step is None else f"Paso {step + 1}: {why}"}
    return out | {"ok": True, "fields": table.fields, "data": (table.rows[0] if table.rows else {}) if table.record else table.rows}


async def _fetched(request: Request, source: dict, force: bool) -> dict:
    """Cached for refreshSeconds."""
    db = request.app.state.db
    now = datetime.now(UTC)
    if not force:
        cached = await db.sourceCache.find_one({"_id": source["_id"]})
        if cached and cached.get("rev") == source.get("rev") and cached["fetchedAt"] > now - timedelta(seconds=source["refreshSeconds"]):
            return _public(source, cached)

    entry: dict = {"fetchedAt": now, "rev": source.get("rev")}
    conn = await db.connections.find_one({"_id": source["connectionId"], "ownerSub": source["ownerSub"]})
    try:
        if conn is None:
            raise ConnectorError("Its connection was deleted")
        status, body = await fetch(
            conn, source["path"], db=db, http=request.app.state.http, auth0=request.app.state.auth0,
            box=request.app.state.box, settings=request.app.state.settings,
        )
        entry["status"] = status
        if status >= 400:
            raise ConnectorError(f"HTTP {status}")
        data = select(body, source.get("select") or "")
        if fields := [f["key"] for f in source.get("fields") or []]:
            keep = lambda x: {k: x.get(k) for k in fields} if isinstance(x, dict) else x  # noqa: E731
            data = [keep(x) for x in data] if isinstance(data, list) else keep(data)
        size = len(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode())
        if size > source["maxBytes"]:
            raise ConnectorError(f"{size} bytes, more than the {source['maxBytes']} allowed: narrow it with a selection")
        entry.update(ok=True, data=data)
    except ConnectorError as exc:
        entry.update(ok=False, error=str(exc))
    await db.sourceCache.replace_one({"_id": source["_id"]}, entry, upsert=True)
    return _public(source, entry)


def _public(source: dict, entry: dict) -> dict:
    out = {"id": source["_id"], "name": source["name"], "ok": entry["ok"], "fetchedAt": entry["fetchedAt"].isoformat()}
    if source.get("fields"):
        out["fields"] = source["fields"]
    if "status" in entry:
        out["status"] = entry["status"]
    if entry["ok"]:
        out["data"] = entry["data"]
    else:
        out["error"] = entry["error"]
    return out
