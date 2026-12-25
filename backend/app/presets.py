"""Ready-made screens ("presets") built from the person's Negentropix and MyLife data.

The server does the work the reader can't: it calls the app's API through the
person's connection, keeps only what matters (open tickets, today's events,
this period's spending…) and writes a few short lines that fit the X4 Pro
screen. The reader gets the same flat screen as any other: type, title, lines.

The formatters (`agenda_lines`, `ticket_lines`, …) are pure functions over the
APIs' JSON so they can be tested with sample payloads.
"""

import calendar
import hashlib
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Awaitable, Callable
from urllib.parse import urlencode
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import logging

from fastapi import Request

from .connectors import ConnectorError, fetch
from .drawing import plain

log = logging.getLogger(__name__)

# Line width that reads well on the 480 px wide screen with the reader's font.
WIDTH = 38
TITLE_WIDTH = 90  # titles: the reader and the pictures cut them to the room there really is
PRESET_MAX_BYTES = 8 * 1024 * 1024  # whole collections (tickets with their history) can be big
CACHE_SECONDS = 300
ERROR_CACHE_SECONDS = 60

# The person's own apps, found among their connections by API audience.
APPS = {
    "negentropix": {"name": "Negentropix", "audience": "https://api.negentropix.app"},
    "mylife": {"name": "MyLife", "audience": "https://life.negentropix.app"},
}

DAY_NAMES = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]
MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


# --- small helpers -------------------------------------------------------------------

def clip(text: str, width: int = WIDTH) -> str:
    text = re.sub(r"\s*[\r\n\t]+\s*", " ", plain(str(text or ""))).rstrip()
    # Two spaces inside a line mean "the rest goes flush right": a title must not do that by accident.
    text = re.sub(r"(?<=\S)\s{2,}", " ", text)
    return text if len(text) <= width else text[: width - 1] + "…"


def parse_dt(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def zone(name: Any, fallback: ZoneInfo) -> ZoneInfo:
    if isinstance(name, str) and name:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return fallback


def short_date(d: date) -> str:
    return f"{DAY_NAMES[d.weekday()]} {d.day} {MONTHS[d.month - 1]}"


def money(minor: int, currency: str = "COP") -> str:
    """Colombian style: $1.234.567 (cents only when there are any and the currency uses them)."""
    sign = "-" if minor < 0 else ""
    units, cents = divmod(abs(int(minor)), 100)
    out = f"{units:,}".replace(",", ".")
    if cents and currency not in ("COP", "CLP", "JPY"):
        out += f",{cents:02d}"
    return f"{sign}${out}"


def amount_line(label: str, value: str, width: int = WIDTH) -> str:
    """`label ……… value` on one line, the label cut to make room."""
    room = width - len(value) - 1
    return f"{clip(label, max(room, 4)):<{max(room, 4)}} {value}"


# --- Negentropix ------------------------------------------------------------------------

def _tenant_codes(tenants: Any) -> dict[str, str]:
    return {t["id"]: t.get("short") or t.get("name", "")[:3] for t in tenants or [] if isinstance(t, dict) and t.get("id")}


def _occurs(rec: dict, first: date, day: date) -> bool:
    """Whether a repeating event that first happens on `first` happens on `day`."""
    if day < first or day.isoformat() in (rec.get("exceptions") or []):
        return False
    until = rec.get("until")
    if isinstance(until, str) and until[:10] and day.isoformat() > until[:10]:
        return False
    interval = max(int(rec.get("interval") or 1), 1)
    freq = rec.get("freq")
    if freq == "daily":
        hit = (day - first).days % interval == 0
    elif freq == "weekly":
        days = rec.get("byWeekday") or [(first.weekday() + 1) % 7]  # 0 = Sunday
        week = lambda d: d - timedelta(days=(d.weekday() + 1) % 7)  # noqa: E731 (start of its week, Sunday)
        hit = (day.weekday() + 1) % 7 in days and ((week(day) - week(first)).days // 7) % interval == 0
    elif freq == "monthly":
        hit = day.day == first.day and ((day.year - first.year) * 12 + day.month - first.month) % interval == 0
    elif freq == "yearly":
        hit = (day.month, day.day) == (first.month, first.day) and (day.year - first.year) % interval == 0
    else:
        return False
    if not hit:
        return False
    count = rec.get("count")
    if count:
        # Count the occurrences up to `day` (rarely long: counts are small).
        n, d = 0, first
        while d <= day and n <= count:
            n += _occurs({**rec, "count": None}, first, d)
            d += timedelta(days=1)
        return n <= count
    return True


def events_on(events: list[dict], day: date, tz: ZoneInfo) -> list[tuple[time | None, dict]]:
    """(start time or None for all day, event) for everything happening on `day`, by time."""
    out: list[tuple[time | None, dict]] = []
    for e in events or []:
        start, end = parse_dt(e.get("start")), parse_dt(e.get("end"))
        if start is None:
            continue
        end = end or start
        etz = zone(e.get("timeZone"), tz)
        s, en = start.astimezone(etz), end.astimezone(etz)
        all_day = bool(e.get("allDay"))
        span = max((en.date() - s.date()).days, 0)
        rec = e.get("recurrence")
        if rec:
            starts = [day - timedelta(days=k) for k in range(span + 1) if _occurs(rec, s.date(), day - timedelta(days=k))]
            if not starts:
                continue
            first_day = starts[0]
        else:
            if all_day:
                if not s.date() <= day <= en.date():
                    continue
            else:
                lo = datetime.combine(day, time(), tz)
                hi = lo + timedelta(days=1)
                if not (s < hi and (en > lo or (en == s and s >= lo))):
                    continue
            first_day = s.date()
        if all_day:
            out.append((None, e))
        else:
            # Show the time in the reader's zone; an event that started before today shows as all day.
            local = datetime.combine(first_day, s.timetz()).astimezone(tz)
            out.append((local.time() if local.date() == day else None, e))
    out.sort(key=lambda x: (x[0] is not None, x[0] or time(), x[1].get("title", "")))
    return out


def agenda_lines(events: list[dict], tenants: list[dict], today: date, tz: ZoneInfo, days: int = 1) -> list[str]:
    codes = _tenant_codes(tenants)
    lines: list[str] = []
    for i in range(days):
        day = today + timedelta(days=i)
        found = events_on(events, day, tz)
        if days > 1:
            label = "Hoy" if i == 0 else "Mañana" if i == 1 else short_date(day).capitalize()
            lines.append(f"— {label} —")
        if not found:
            lines.append("Nada en la agenda." if days == 1 else "Libre.")
        for t, e in found:
            code = codes.get(e.get("tenantId"), "")
            when = t.strftime("%H:%M") if t else "Todo el día"
            lines.append(clip(f"{when} · {e.get('title') or 'Sin título'}" + (f" [{code}]" if code and len(codes) > 1 else ""), TITLE_WIDTH))
    return lines


def ticket_lines(cases: list[dict], tenants: list[dict], limit: int = 8) -> tuple[str, list[str]]:
    codes = _tenant_codes(tenants)
    open_ = [c for c in cases or [] if isinstance(c, dict) and c.get("status") != "closed"]
    open_.sort(key=lambda c: c.get("updatedAt") or "", reverse=True)
    open_.sort(key=lambda c: c.get("severity") or 4)  # stable: severity first, newest within it
    lines = []
    for c in open_[:limit]:
        code = codes.get(c.get("tenantId"), "")
        prefix = f"S{c.get('severity') or '?'} " + (f"{code} " if code and len(codes) > 1 else "")
        lines.append(clip(prefix + (c.get("number") or "")))
        lines.append(clip("   " + (c.get("title") or "Sin título"), TITLE_WIDTH))
    if not open_:
        lines = ["No hay tickets abiertos. ✓"]
    elif len(open_) > limit:
        lines.append(f"…y {len(open_) - limit} más")
    by_sev = Counter(c.get("severity") for c in open_)
    title = f"Tickets abiertos ({len(open_)})"
    if by_sev.get(1):
        title += f" · {by_sev[1]} críticos" if by_sev[1] > 1 else " · 1 crítico"
    return title, lines


STATUS_ORDER = {"inProgress": 0, "committed": 1, "new": 2}


def task_lines(items: list[dict], me_id: str | None, limit: int = 8) -> tuple[str, list[str]]:
    mine = [w for w in items or [] if isinstance(w, dict) and w.get("status") != "done" and (me_id is None or w.get("assigneeId") == me_id)]
    mine.sort(key=lambda w: w.get("updatedAt") or "", reverse=True)
    mine.sort(key=lambda w: (STATUS_ORDER.get(w.get("status"), 3), w.get("priority") or 4))
    lines = [clip(("▸ " if w.get("status") == "inProgress" else "· ") + (w.get("title") or f"#{w.get('id')}"), TITLE_WIDTH) for w in mine[:limit]]
    if not mine:
        lines = ["Nada pendiente. ✓"]
    elif len(mine) > limit:
        lines.append(f"…y {len(mine) - limit} más")
    doing = sum(1 for w in mine if w.get("status") == "inProgress")
    return f"Mis tareas ({len(mine)})" + (f" · {doing} en curso" if doing else ""), lines


# --- MyLife -------------------------------------------------------------------------------

def tx_date(t: dict) -> datetime | None:
    return parse_dt(t.get("occurredAt")) or parse_dt(t.get("receivedAt"))


def _currency(txs: list[dict]) -> str:
    found = Counter(t.get("currency") for t in txs if t.get("currency"))
    return found.most_common(1)[0][0] if found else "COP"


def wallet_for(t: dict, wallets: list[dict]) -> str | None:
    """Same matching as the MyLife app: chosen by hand, else cash for manual entries,
    else the wallet whose sources match best (card or SMS sender beats a whole bank)."""
    ids = {w["id"] for w in wallets}
    if t.get("walletId") in ids:
        return t["walletId"]
    if t.get("source") == "manual":
        return next((w["id"] for w in wallets if w.get("kind") == "cash"), None)
    best: tuple[int, str] | None = None
    for w in wallets:
        if w.get("kind") == "cash":
            continue
        for src in w.get("sources") or []:
            value, fld = str(src.get("value") or ""), src.get("field")
            if fld == "instrumentLast4":
                score = 2 if (t.get("instrumentLast4") or "").endswith(value[-4:]) and t.get("instrumentLast4") else 0
            elif fld == "sender":
                score = 2 if t.get("sender") == value else 0
            elif fld == "institution":
                score = 1 if (t.get("institution") or "").casefold() == value.casefold() and t.get("institution") else 0
            else:
                score = 0
            if score > (best[0] if best else 0):
                best = (score, w["id"])
    return best[1] if best else None


def wallet_balances(wallets: list[dict], txs: list[dict]) -> list[tuple[dict, int | None]]:
    """(wallet, balance in minor units or None without a check-in): the check-in plus every movement after it."""
    placed = [(t, wallet_for(t, wallets)) for t in txs if t.get("amountMinor") is not None]
    out: list[tuple[dict, int | None]] = []
    for w in wallets or []:
        b = w.get("balance")
        if not b:
            out.append((w, None))
            continue
        at, total = parse_dt(b.get("at")), int(b.get("amountMinor") or 0)
        for t, wid in placed:
            when = tx_date(t)
            if at is None or when is None or when <= at or wid == t.get("transferWalletId"):
                continue
            out_ = t.get("direction") != "in"
            amt = int(t["amountMinor"])
            if wid == w["id"]:
                total += -amt if out_ else amt
            elif t.get("transferWalletId") == w["id"]:
                total += amt if out_ else -amt
        out.append((w, total))
    return out


def balance_lines(wallets: list[dict], txs: list[dict]) -> list[str]:
    """Balance from each wallet's check-in plus every movement after it."""
    cur = _currency(txs)
    lines = []
    for w, total in wallet_balances(wallets, txs):
        if total is None:
            lines.append(amount_line(w.get("name", ""), "sin saldo"))
        else:
            lines.append(amount_line(w.get("name", ""), money(total, cur) + (" disp." if w.get("kind") == "credit" else "")))
    return lines or ["Aún no tienes billeteras."]


def period_bounds(settings: dict, now: datetime) -> tuple[datetime, datetime]:
    """The MyLife budget period containing `now` (starts on settings.startDay, or a moved cut)."""
    start_day = int((settings or {}).get("startDay") or 1)
    overrides = (settings or {}).get("overrides") or {}
    tz = now.tzinfo

    def start(y: int, m: int) -> datetime:
        while m > 12:
            m, y = m - 12, y + 1
        while m < 1:
            m, y = m + 12, y - 1
        raw = overrides.get(f"{y:04d}-{m:02d}")
        if isinstance(raw, str):
            try:
                return datetime.combine(date.fromisoformat(raw[:10]), time(), tz)
            except ValueError:
                pass
        return datetime.combine(date(y, m, min(start_day, calendar.monthrange(y, m)[1])), time(), tz)

    for off in (0, -1, 1):
        lo, hi = start(now.year, now.month + off), start(now.year, now.month + off + 1)
        if lo <= now < hi:
            return lo, hi
    return start(now.year, now.month), start(now.year, now.month + 1)


def is_spending(t: dict) -> bool:
    return (t.get("direction") != "in" and t.get("amountMinor") is not None and not t.get("transferWalletId")
            and not t.get("excluded") and not t.get("deletedAt"))


def spending_lines(txs: list[dict], categories: list[dict], lo: datetime, hi: datetime, top: int = 5) -> tuple[str, list[str]]:
    names = {c["id"]: c.get("name", "") for c in categories or [] if isinstance(c, dict) and c.get("id")}
    cur = _currency(txs)
    spent = [t for t in txs if is_spending(t) and (d := tx_date(t)) is not None and lo <= d < hi]
    total = sum(int(t["amountMinor"]) for t in spent)
    by_cat: dict[str, int] = defaultdict(int)
    for t in spent:
        by_cat[names.get(t.get("categoryId"), "Sin categoría")] += int(t["amountMinor"])
    last = (hi - timedelta(days=1)).date()
    lines = [amount_line("Total", money(total, cur)), f"{lo.day} {MONTHS[lo.month - 1]} – {last.day} {MONTHS[last.month - 1]} · {len(spent)} gastos", ""]
    for name, amt in sorted(by_cat.items(), key=lambda x: -x[1])[:top]:
        pct = round(100 * amt / total) if total else 0
        lines.append(amount_line(name, f"{money(amt, cur)} {pct:>2}%"))
    if not spent:
        lines = ["Sin gastos en este periodo."]
    return "Gastos del mes", lines


def recent_lines(txs: list[dict], categories: list[dict], tz: ZoneInfo, limit: int = 6) -> list[str]:
    cur = _currency(txs)
    shown = [t for t in txs if t.get("amountMinor") is not None and not t.get("deletedAt")]
    shown.sort(key=lambda t: tx_date(t) or datetime.min.replace(tzinfo=UTC), reverse=True)
    lines = []
    for t in shown[:limit]:
        d = tx_date(t)
        sign = 1 if t.get("direction") == "in" else -1
        name = t.get("merchantAlias") or t.get("merchant") or ("Ingreso" if sign > 0 else "Movimiento")
        lines.append(amount_line(name, money(sign * int(t["amountMinor"]), cur)))
        if d:
            local = d.astimezone(tz)
            lines.append(clip(f"   {local.day} {MONTHS[local.month - 1]}" + (" · entre tus cuentas" if t.get("transferWalletId") else "")))
    return lines or ["Sin movimientos."]


def debt_lines(debts: list[dict], people: list[dict], top: int = 5) -> tuple[str, list[str]]:
    names = {p["id"]: p.get("name", "") for p in people or [] if isinstance(p, dict) and p.get("id")}
    owed: dict[str, int] = defaultdict(int)
    owe: dict[str, int] = defaultdict(int)
    for d in debts or []:
        if not isinstance(d, dict) or d.get("settled"):
            continue
        rem = int(d.get("remainingMinor") or 0)
        who = names.get(d.get("personId"), "Alguien")
        (owed if d.get("direction") == "owedToMe" else owe)[who] += rem
    lines = [amount_line("Te deben", money(sum(owed.values()))), amount_line("Debes", money(sum(owe.values())))]
    people_net = {k: owed.get(k, 0) - owe.get(k, 0) for k in set(owed) | set(owe)}
    ranked = sorted(people_net.items(), key=lambda x: -abs(x[1]))[:top]
    if ranked:
        lines.append("")
        lines += [amount_line(name, ("+" if net > 0 else "") + money(net)) for name, net in ranked if net]
    if not owed and not owe:
        lines = ["Sin deudas pendientes. ✓"]
    return "Deudas", lines


# --- the presets ------------------------------------------------------------------------------

@dataclass
class Option:
    key: str
    label: str
    default: int
    lo: int
    hi: int


@dataclass
class Preset:
    type: str
    app: str
    label: str
    description: str
    run: Callable[["Ctx", dict], Awaitable[tuple]]  # title, lines[, extra keys for the screen]
    options: list[Option] = field(default_factory=list)


class Ctx:
    """One feed build: the person's connections, the reader's time, and memoized calls."""

    def __init__(self, request: Request, owner: str, now: datetime):
        self.request, self.owner, self.now, self.tz = request, owner, now, now.tzinfo
        self._conns: dict[str, dict | None] | None = None
        self._calls: dict[tuple[str, str], Any] = {}

    async def connection(self, app: str) -> dict | None:
        if self._conns is None:
            docs = await self.request.app.state.db.connections.find({"ownerSub": self.owner, "kind": "auth0"}).to_list(50)
            self._conns = {}
            for key, a in APPS.items():
                self._conns[key] = next((c for c in docs if c.get("audience") == a["audience"] and c.get("refreshSealed")), None)
        return self._conns[app]

    async def get(self, app: str, path: str) -> Any:
        key = (app, path)
        if key not in self._calls:
            self._calls[key] = await self._fetch(app, path)
        return self._calls[key]

    async def post(self, app: str, path: str, body: Any) -> tuple[int, Any]:
        """One POST through the person's connection (not memoized); (status, body)."""
        conn = await self.connection(app)
        if conn is None:
            raise ConnectorError(f"Conecta {APPS[app]['name']} en Lectores → Conexiones")
        st = self.request.app.state
        return await fetch(conn, path, db=st.db, http=st.http, auth0=st.auth0, box=st.box, settings=st.settings,
                           method="POST", json_body=body)

    async def _fetch(self, app: str, path: str) -> Any:
        conn = await self.connection(app)
        if conn is None:
            raise ConnectorError(f"Conecta {APPS[app]['name']} en Lectores → Conexiones")
        st = self.request.app.state
        status, body = await fetch(conn, path, db=st.db, http=st.http, auth0=st.auth0, box=st.box, settings=st.settings,
                                   max_bytes=PRESET_MAX_BYTES)
        if status >= 400:
            raise ConnectorError(f"{APPS[app]['name']} respondió HTTP {status}")
        return body


def _list(v: Any) -> list[dict]:
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


async def _agenda(ctx: Ctx, o: dict) -> tuple[str, list[str], dict]:
    from .agenda import agenda_items
    events, tenants = await ctx.get("negentropix", "/api/data/events"), await ctx.get("negentropix", "/api/tenants")
    days = o["days"]
    title = f"Agenda · {short_date(ctx.now.date())}" if days == 1 else f"Agenda · {days} días"
    today = ctx.now.date()
    # `agenda` is for the sleep screen, which draws it against the clock (see agenda.py).
    return (title, agenda_lines(_list(events), _list(tenants), today, ctx.tz, days),
            {"agenda": {"days": days, "items": agenda_items(_list(events), _list(tenants), today, ctx.tz)}})


async def _tickets(ctx: Ctx, o: dict) -> tuple:
    cases, tenants = await ctx.get("negentropix", "/api/data/cases"), await ctx.get("negentropix", "/api/tenants")
    title, lines = ticket_lines(_list(cases), _list(tenants), o["limit"])
    return title, lines, _count_stat(title, "tickets abiertos")


async def _tasks(ctx: Ctx, o: dict) -> tuple:
    me = await ctx.get("negentropix", "/api/me")
    items = await ctx.get("negentropix", "/api/data/workItems")
    title, lines = task_lines(_list(items), me.get("id") if isinstance(me, dict) else None, o["limit"])
    return title, lines, _count_stat(title, "tareas")


def _count_stat(title: str, label: str) -> dict:
    """"Tickets abiertos (9) · 1 crítico" → the big number a widget can show."""
    m = re.search(r"\((\d+)\)(?: · (.*))?", title)
    return {"stat": {"value": m[1], "label": label, "note": m[2] or ""}} if m else {}


def _since(d: datetime, limit: int = 5000) -> str:
    return "/v1/transactions?" + urlencode({"from": d.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"), "limit": limit})


async def _balances(ctx: Ctx, o: dict) -> tuple[str, list[str]]:
    wallets = _list(await ctx.get("mylife", "/v1/wallets"))
    anchors = [d for w in wallets if w.get("balance") and (d := parse_dt(w["balance"].get("at")))]
    txs = _list(await ctx.get("mylife", _since(min(anchors)))) if anchors else []
    return "Saldos", balance_lines(wallets, txs)


async def _spending(ctx: Ctx, o: dict) -> tuple:
    settings = await ctx.get("mylife", "/v1/money/settings")
    lo, hi = period_bounds(settings if isinstance(settings, dict) else {}, ctx.now)
    txs = _list(await ctx.get("mylife", _since(lo)))
    cats = _list(await ctx.get("mylife", "/v1/categories"))
    title, lines = spending_lines(txs, cats, lo, hi, o["top"])
    if not lines[0].startswith("Total "):
        return title, lines
    return title, lines, {"stat": {"value": lines[0].split()[-1], "label": "gastado este mes", "note": lines[1]}}


async def _recent(ctx: Ctx, o: dict) -> tuple[str, list[str]]:
    n = o["limit"]
    txs = _list(await ctx.get("mylife", f"/v1/transactions?limit={n * 3}"))
    return "Últimos movimientos", recent_lines(txs, [], ctx.tz, n)


async def _debts(ctx: Ctx, o: dict) -> tuple[str, list[str]]:
    debts, people = await ctx.get("mylife", "/v1/debts"), await ctx.get("mylife", "/v1/people")
    return debt_lines(_list(debts), _list(people), o["top"])


PRESETS: dict[str, Preset] = {p.type: p for p in [
    Preset("negentropix.agenda", "negentropix", "Agenda", "Tus eventos de hoy (o de los próximos días).", _agenda,
           [Option("days", "Días", 1, 1, 3)]),
    Preset("negentropix.tickets", "negentropix", "Tickets abiertos", "Los abiertos, críticos primero y luego los más recientes.", _tickets,
           [Option("limit", "Cuántos", 5, 1, 10)]),
    Preset("negentropix.tasks", "negentropix", "Mis tareas", "Lo que tienes asignado sin terminar, lo que está en curso primero.", _tasks,
           [Option("limit", "Cuántas", 8, 1, 15)]),
    Preset("life.balances", "mylife", "Saldos", "Cuánto hay en cada billetera (crédito disponible en tarjetas).", _balances),
    Preset("life.money", "mylife", "Gastos del mes", "Total del periodo y las categorías donde más gastas.", _spending,
           [Option("top", "Categorías", 5, 1, 10)]),
    Preset("life.recent", "mylife", "Últimos movimientos", "Lo último que entró o salió.", _recent,
           [Option("limit", "Cuántos", 5, 1, 10)]),
    Preset("life.debts", "mylife", "Deudas", "Quién te debe y a quién le debes.", _debts,
           [Option("top", "Personas", 5, 1, 10)]),
]}


def clean_options(preset: Preset, raw: dict | None) -> dict:
    """Known options only, as ints within range (anything else falls back to the default)."""
    out = {}
    for opt in preset.options:
        try:
            v = int((raw or {}).get(opt.key, opt.default))
        except (TypeError, ValueError):
            v = opt.default
        out[opt.key] = min(max(v, opt.lo), opt.hi)
    return out


def describe() -> list[dict]:
    return [{
        "type": p.type, "app": p.app, "appName": APPS[p.app]["name"], "label": p.label, "description": p.description,
        "options": [o.__dict__ for o in p.options],
    } for p in PRESETS.values()]


async def preset_screen(ctx: Ctx, screen: dict, *, force: bool = False) -> dict:
    """The screen for one preset, cached a few minutes per person + options + day so
    readers polling often don't hammer the apps. Errors become one short line."""
    preset = PRESETS[screen["type"]]
    opts = clean_options(preset, screen.get("options"))
    key = hashlib.sha256(json.dumps([ctx.owner, preset.type, opts, str(ctx.tz), ctx.now.date().isoformat()]).encode()).hexdigest()[:32]
    db = ctx.request.app.state.db
    now = datetime.now(UTC)
    if not force:
        hit = await db.presetCache.find_one({"_id": key, "expiresAt": {"$gt": now}})
        if hit:
            return _titled(hit["screen"], screen)
    try:
        title, lines, *extra = await preset.run(ctx, opts)
        out, ttl = {"type": preset.type, "title": title, "lines": lines[:40], **(extra[0] if extra else {})}, CACHE_SECONDS
    except Exception as exc:  # one bad screen must never break the whole feed
        if not isinstance(exc, ConnectorError):
            log.exception("Preset %s failed", preset.type)
            exc = ConnectorError("error inesperado al preparar la pantalla")
        out, ttl = {"type": preset.type, "title": preset.label, "lines": ["No se pudo actualizar:", clip(str(exc), 120)], "error": str(exc)}, ERROR_CACHE_SECONDS
    out["updatedAt"] = now.astimezone(ctx.tz).strftime("%H:%M")
    await db.presetCache.replace_one({"_id": key}, {"screen": out, "expiresAt": now + timedelta(seconds=ttl)}, upsert=True)
    return _titled(out, screen)


def _titled(out: dict, screen: dict) -> dict:
    return {**out, "title": screen["title"]} if screen.get("title") else out
