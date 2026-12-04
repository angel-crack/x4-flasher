"""What a reader shows: builds the feed JSON from the device's settings.

Feed v1 is deliberately small and flat so the firmware can parse it with a
streaming JSON parser in a few KB of RAM:

    {"v": 1, "serverTime": "...", "refreshMinutes": 15,
     "device": {"id": "...", "name": "..."},
     "screens": [{"type": "text", "title": "...", "lines": ["...", "..."]}]}

Every screen has a `type`, a `title` and plain-text `lines`, so a reader that
doesn't know a type can still draw it as text.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

from .config import Settings

DAYS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]

# Screen types the web app can add. Sources that need another service say so
# until they are connected.
SCREEN_TYPES = {
    "status": "Estado del lector",
    "text": "Texto libre",
    "negentropix.agenda": "Negentropix · agenda de hoy",
    "negentropix.tickets": "Negentropix · tickets abiertos",
    "life.money": "MyLife · gastos del mes",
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


def build_screen(screen: dict, device: dict, now: datetime) -> dict:
    kind = screen.get("type")
    if kind == "status":
        return _status(device, now)
    if kind == "text":
        body = str(screen.get("body") or "")
        return {"type": "text", "title": str(screen.get("title") or ""), "lines": body.splitlines()[:40]}
    title = SCREEN_TYPES.get(kind, kind or "Pantalla")
    return {"type": kind or "unknown", "title": title, "lines": ["Fuente aún no conectada."]}


def build_feed(device: dict, settings: Settings, now_utc: datetime) -> dict:
    prefs = device.get("settings") or {}
    tz = ZoneInfo(prefs.get("timezone") or settings.default_timezone)
    now = now_utc.astimezone(tz)
    screens = prefs.get("screens") or DEFAULT_SCREENS
    return {
        "v": 1,
        "serverTime": now.isoformat(timespec="seconds"),
        "refreshMinutes": int(prefs.get("refreshMinutes") or settings.default_refresh_minutes),
        "device": {"id": device["_id"], "name": device.get("name") or ""},
        "screens": [build_screen(s, device, now) for s in screens],
    }
