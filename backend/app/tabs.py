"""The hub UI's Trabajo and Vida tabs as typed blocks, and the detail of one item.

GET /api/device/tab/{trabajo|vida}?tenant=all answers with sections of blocks
the reader draws natively (cards, big numbers, progress bars, rows):

    {"v": 1, "tab": "trabajo", "ts": 1765000000, "updatedAt": "08:15",
     "tenants": [{"id": "ru", "short": "RU", "name": "Rutgers"}],
     "sections": [{"id": "agenda", "title": "Agenda de hoy", "empty": "Nada en la agenda.",
                   "error": "..." (only when it failed),
                   "blocks": [
        {"t": "event", "time": "09:30", "end": "10:00", "title": "...", "tenant": "RU", "tenantId": "ru",
         "location": "...", "id": "..."},          # time "" = all day
        {"t": "list", "rows": [{"label": "...", "value": "2h", "badge": "S1", "kind": "ticket", "id": "...",
                                "tenantId": "ru"}]},
        {"t": "metric", "label": "Gastado", "value": "$1.234.567", "sub": "..."},
        {"t": "progress", "label": "...", "pct": 62, "sub": "...", "tenantId": "ru"}]}]}

Rows, events and progress blocks carry their tenantId so the reader can filter
its cached copy without asking again; `?tenant=<id>` filters on the server.
Each section is cached a few minutes like the presets; one failing app or call
only marks its own section.

GET /api/device/item/{ticket|task|event}/{id} answers with one item for a
detail screen: {"kind", "id", "title", "subtitle", "fields": [{"label", "value"}],
"sections": [{"title", "text"}]}, the text as plain wrapped paragraphs (Markdown
removed).
"""

import asyncio
import hashlib
import json
import logging
import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any, Awaitable, Callable
from zoneinfo import ZoneInfo

from fastapi import Request

from .config import Settings
from .connectors import ConnectorError
from .presets import (
    APPS, MONTHS, STATUS_ORDER, Ctx, _currency, _list, _since, _tenant_codes, events_on, is_spending, money, parse_dt,
    period_bounds, short_date, tx_date, wallet_balances,
)

log = logging.getLogger(__name__)

CACHE_SECONDS = 300
ERROR_CACHE_SECONDS = 60
LABEL_CHARS = 70
TEXT_CHARS = 3000
ROWS = 12

CASE_STATUS = {"open": "Abierto", "inProgress": "En curso", "waitingCustomer": "Esperando", "monitoring": "Monitoreo",
               "closed": "Cerrado"}
CASE_STATUS_LONG = {**CASE_STATUS, "waitingCustomer": "Esperando al cliente"}
TASK_STATUS = {"new": "Nuevo", "committed": "Comprometido", "inProgress": "En curso", "done": "Hecho"}
PRIORITY = {1: "Crítica", 2: "Alta", 3: "Media", 4: "Baja"}


# --- pure helpers (tested with sample payloads) ------------------------------------------

# Emoji and pictographs: the reader's fonts have none (they would show as boxes).
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]")


def cut(text: Any, n: int = LABEL_CHARS) -> str:
    s = " ".join(EMOJI.sub("", str(text or "")).split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def effort(minutes: Any) -> str:
    """Minutes as 30m, 2h, 1h30."""
    try:
        m = int(minutes or 0)
    except (TypeError, ValueError):
        return ""
    if m <= 0:
        return ""
    h, r = divmod(m, 60)
    return f"{r}m" if not h else f"{h}h" if not r else f"{h}h{r:02d}"


def md_plain(text: Any, limit: int = TEXT_CHARS) -> str:
    """Markdown to plain paragraphs for a 1-bit screen: no marks, bullets as •."""
    out = []
    for raw in str(text or "").replace("\r", "").split("\n"):
        line = raw.rstrip()
        if re.fullmatch(r"\s*(```.*|-{3,}|\*{3,}|_{3,})\s*", line):
            continue
        line = re.sub(r"^\s{0,3}#{1,6}\s+", "", line)
        line = re.sub(r"^\s*>\s?", "", line)
        line = re.sub(r"^(\s*)[-*+]\s+\[( |x|X)\]\s+", lambda m: m.group(1) + ("• [x] " if m.group(2).strip() else "• [ ] "), line)
        line = re.sub(r"^(\s*)[-*+]\s+", r"\1• ", line)
        line = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", line)
        line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line)
        line = re.sub(r"(\*\*|__)(.+?)\1", r"\2", line)
        line = re.sub(r"(?<![\w*])[*_](?!\s)(.+?)(?<!\s)[*_](?![\w*])", r"\1", line)
        line = re.sub(r"~~(.+?)~~", r"\1", line)
        line = line.replace("`", "")
        line = re.sub(r"<[^>]+>", "", line)
        out.append(line)
    s = re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


def tenant_meta(tenants: list[dict]) -> list[dict]:
    return [{"id": t["id"], "short": t.get("short") or t.get("name", "")[:3], "name": t.get("name", "")}
            for t in tenants if t.get("id") and t.get("status") != "paused"]


def agenda_blocks(events: list[dict], tenants: list[dict], now: datetime) -> list[dict]:
    codes = _tenant_codes(tenants)
    blocks = []
    for t, e in events_on(events, now.date(), now.tzinfo):
        start, end = parse_dt(e.get("start")), parse_dt(e.get("end"))
        end_s = ""
        if t is not None and start and end and end > start:
            end_s = (datetime.combine(now.date(), t, now.tzinfo) + (end - start)).strftime("%H:%M")
        blocks.append({"t": "event", "time": t.strftime("%H:%M") if t else "", "end": end_s,
                       "title": cut(e.get("title") or "Sin título"), "tenant": codes.get(e.get("tenantId"), ""),
                       "tenantId": e.get("tenantId") or "", "location": cut(e.get("location"), 50), "id": str(e.get("id") or "")})
    return blocks


def task_rows(items: list[dict], me_id: str | None, tenants: list[dict], limit: int = ROWS) -> list[dict]:
    codes = _tenant_codes(tenants)
    mine = [w for w in items or [] if w.get("status") != "done" and (me_id is None or w.get("assigneeId") == me_id)]
    mine.sort(key=lambda w: w.get("updatedAt") or "", reverse=True)
    mine.sort(key=lambda w: (STATUS_ORDER.get(w.get("status"), 3), w.get("priority") or 4))
    return [{"label": cut(w.get("title") or f"#{w.get('id')}"), "value": effort(w.get("effort")),
             "badge": "en curso" if w.get("status") == "inProgress" else codes.get(w.get("tenantId"), ""),
             "kind": "task", "id": str(w.get("id")), "tenantId": w.get("tenantId") or ""} for w in mine[:limit]]


def ticket_rows(cases: list[dict], limit: int = ROWS) -> list[dict]:
    open_ = [c for c in cases or [] if c.get("status") != "closed"]
    open_.sort(key=lambda c: c.get("updatedAt") or "", reverse=True)
    open_.sort(key=lambda c: c.get("severity") or 4)
    return [{"label": cut(c.get("title") or c.get("number") or "Sin título"), "value": CASE_STATUS.get(c.get("status"), ""),
             "badge": f"S{c.get('severity') or '?'}", "kind": "ticket", "id": str(c.get("id")),
             "tenantId": c.get("tenantId") or ""} for c in open_[:limit]]


def sprint_blocks(sprints: list[dict], items: list[dict], tenants: list[dict], tz: ZoneInfo) -> list[dict]:
    codes = _tenant_codes(tenants)
    blocks = []
    for s in sprints or []:
        if s.get("state") != "active":
            continue
        mine = [w for w in items or [] if w.get("sprintId") == s.get("id")]
        total = sum(int(w.get("effort") or 0) for w in mine)
        done = sum(int(w.get("effort") or 0) for w in mine if w.get("status") == "done")
        if total > 0:
            pct, sub = round(100 * done / total), f"{effort(done) or '0h'} de {effort(total)}"
        else:
            n_done = sum(1 for w in mine if w.get("status") == "done")
            pct, sub = (round(100 * n_done / len(mine)) if mine else 0), f"{n_done} de {len(mine)} items"
        end = parse_dt(s.get("endDate"))
        if end:
            e = end.astimezone(tz)
            sub += f" · termina {e.day} {MONTHS[e.month - 1]}"
        code = codes.get(s.get("tenantId"), "")
        blocks.append({"t": "progress", "label": cut((f"{code} · " if code else "") + (s.get("name") or "Sprint"), 50),
                       "pct": max(0, min(pct, 100)), "sub": sub, "tenantId": s.get("tenantId") or ""})
    return blocks


def spending_blocks(txs: list[dict], categories: list[dict], lo: datetime, hi: datetime, top: int = 6) -> tuple[list[dict], list[dict]]:
    """(the month: total + share of income, by category)."""
    names = {c["id"]: c.get("name", "") for c in categories or [] if c.get("id")}
    cur = _currency(txs)
    inside = [t for t in txs if (d := tx_date(t)) is not None and lo <= d < hi]
    spent = [t for t in inside if is_spending(t)]
    total = sum(int(t["amountMinor"]) for t in spent)
    income = sum(int(t["amountMinor"]) for t in inside if t.get("direction") == "in" and t.get("amountMinor") is not None
                 and not t.get("transferWalletId") and not t.get("excluded") and not t.get("deletedAt"))
    last = (hi - timedelta(days=1)).date()
    month = [{"t": "metric", "label": "Gastado", "value": money(total, cur),
              "sub": f"{lo.day} {MONTHS[lo.month - 1]} – {last.day} {MONTHS[last.month - 1]} · {len(spent)} gastos"}]
    if income > 0:
        month.append({"t": "progress", "label": "del ingreso", "pct": round(100 * total / income),
                      "sub": f"Ingresos {money(income, cur)}"})
    by_cat: dict[str, int] = defaultdict(int)
    for t in spent:
        by_cat[names.get(t.get("categoryId"), "Sin categoría")] += int(t["amountMinor"])
    rows = [{"label": cut(name, 40), "value": money(amt, cur), "badge": f"{round(100 * amt / total)}%" if total else ""}
            for name, amt in sorted(by_cat.items(), key=lambda x: -x[1])[:top]]
    return month, ([{"t": "list", "rows": rows}] if rows else [])


def balance_rows(wallets: list[dict], txs: list[dict]) -> list[dict]:
    cur = _currency(txs)
    return [{"label": cut(w.get("name"), 40), "value": "sin saldo" if total is None else money(total, cur),
             "badge": "disp." if w.get("kind") == "credit" and total is not None else ""} for w, total in wallet_balances(wallets, txs)]


def debt_blocks(debts: list[dict], people: list[dict], top: int = 6) -> list[dict]:
    names = {p["id"]: p.get("name", "") for p in people or [] if p.get("id")}
    owed: dict[str, int] = defaultdict(int)
    owe: dict[str, int] = defaultdict(int)
    for d in debts or []:
        if d.get("settled"):
            continue
        who = names.get(d.get("personId"), "Alguien")
        (owed if d.get("direction") == "owedToMe" else owe)[who] += int(d.get("remainingMinor") or 0)
    if not owed and not owe:
        return []
    net = {k: owed.get(k, 0) - owe.get(k, 0) for k in set(owed) | set(owe)}
    rows = [{"label": cut(n, 40), "value": ("+" if v > 0 else "") + money(v), "badge": "te debe" if v > 0 else "le debes"}
            for n, v in sorted(net.items(), key=lambda x: -abs(x[1]))[:top] if v]
    out = [{"t": "metric", "label": "Te deben", "value": money(sum(owed.values()))},
           {"t": "metric", "label": "Debes", "value": money(sum(owe.values()))}]
    return out + ([{"t": "list", "rows": rows}] if rows else [])


def recent_rows(txs: list[dict], tz: ZoneInfo, limit: int = 8) -> list[dict]:
    cur = _currency(txs)
    shown = [t for t in txs if t.get("amountMinor") is not None and not t.get("deletedAt")]
    shown.sort(key=lambda t: tx_date(t) or datetime.min.replace(tzinfo=UTC), reverse=True)
    rows = []
    for t in shown[:limit]:
        sign = 1 if t.get("direction") == "in" else -1
        d = tx_date(t)
        local = d.astimezone(tz) if d else None
        rows.append({"label": cut(t.get("merchantAlias") or t.get("merchant") or ("Ingreso" if sign > 0 else "Movimiento"), 40),
                     "value": ("+" if sign > 0 else "") + money(sign * int(t["amountMinor"]), cur),
                     "badge": f"{local.day} {MONTHS[local.month - 1]}" if local else ""})
    return rows


def filter_tenant(sections: list[dict], tenant: str) -> list[dict]:
    """Keep what belongs to one tenant (blocks without a tenant stay)."""
    def keep(x: dict) -> bool:
        return not x.get("tenantId") or x["tenantId"] == tenant

    out = []
    for s in sections:
        blocks = []
        for b in s.get("blocks", []):
            if b.get("t") == "list":
                rows = [r for r in b.get("rows", []) if keep(r)]
                if rows:
                    blocks.append({**b, "rows": rows})
            elif keep(b):
                blocks.append(b)
        out.append({**s, "blocks": blocks})
    return out


# --- sections ---------------------------------------------------------------------------

Section = Callable[[Ctx], Awaitable[list[dict]]]


async def _tenants(ctx: Ctx) -> list[dict]:
    return _list(await ctx.get("negentropix", "/api/tenants"))


async def _agenda(ctx: Ctx) -> list[dict]:
    return agenda_blocks(_list(await ctx.get("negentropix", "/api/data/events")), await _tenants(ctx), ctx.now)


async def _tasks(ctx: Ctx) -> list[dict]:
    me = await ctx.get("negentropix", "/api/me")
    rows = task_rows(_list(await ctx.get("negentropix", "/api/data/workItems")), me.get("id") if isinstance(me, dict) else None,
                     await _tenants(ctx))
    return [{"t": "list", "rows": rows}] if rows else []


async def _tickets(ctx: Ctx) -> list[dict]:
    rows = ticket_rows(_list(await ctx.get("negentropix", "/api/data/cases")))
    return [{"t": "list", "rows": rows}] if rows else []


async def _sprints(ctx: Ctx) -> list[dict]:
    return sprint_blocks(_list(await ctx.get("negentropix", "/api/data/sprints")),
                         _list(await ctx.get("negentropix", "/api/data/workItems")), await _tenants(ctx), ctx.tz)


async def _period_txs(ctx: Ctx) -> tuple[list[dict], datetime, datetime]:
    settings = await ctx.get("mylife", "/v1/money/settings")
    lo, hi = period_bounds(settings if isinstance(settings, dict) else {}, ctx.now)
    return _list(await ctx.get("mylife", _since(lo))), lo, hi


async def _month(ctx: Ctx) -> list[dict]:
    txs, lo, hi = await _period_txs(ctx)
    return spending_blocks(txs, [], lo, hi)[0]


async def _categories(ctx: Ctx) -> list[dict]:
    txs, lo, hi = await _period_txs(ctx)
    return spending_blocks(txs, _list(await ctx.get("mylife", "/v1/categories")), lo, hi)[1]


async def _balances(ctx: Ctx) -> list[dict]:
    wallets = _list(await ctx.get("mylife", "/v1/wallets"))
    anchors = [d for w in wallets if w.get("balance") and (d := parse_dt(w["balance"].get("at")))]
    txs = _list(await ctx.get("mylife", _since(min(anchors)))) if anchors else []
    rows = balance_rows(wallets, txs)
    return [{"t": "list", "rows": rows}] if rows else []


async def _debts(ctx: Ctx) -> list[dict]:
    return debt_blocks(_list(await ctx.get("mylife", "/v1/debts")), _list(await ctx.get("mylife", "/v1/people")))


async def _habits(ctx: Ctx) -> list[dict]:
    from .reading import habit_blocks, today_rows
    return habit_blocks(await today_rows(ctx))


async def _recent(ctx: Ctx) -> list[dict]:
    rows = recent_rows(_list(await ctx.get("mylife", "/v1/transactions?limit=24")), ctx.tz)
    return [{"t": "list", "rows": rows}] if rows else []


# (id, title, app, builder, text when empty)
TABS: dict[str, list[tuple[str, str, str, Section, str]]] = {
    "trabajo": [
        ("agenda", "Agenda de hoy", "negentropix", _agenda, "Nada en la agenda."),
        ("tasks", "Mis tareas", "negentropix", _tasks, "Nada pendiente."),
        ("tickets", "Tickets abiertos", "negentropix", _tickets, "No hay tickets abiertos."),
        ("sprints", "Sprint activo", "negentropix", _sprints, "Ningún sprint activo."),
    ],
    "vida": [
        ("habits", "Hábitos de hoy", "", _habits, "Sin hábitos para hoy."),
        ("month", "Gastos del mes", "mylife", _month, "Sin gastos en este periodo."),
        ("categories", "Por categoría", "mylife", _categories, "Sin gastos en este periodo."),
        ("balances", "Saldos", "mylife", _balances, "Aún no tienes billeteras."),
        ("debts", "Deudas", "mylife", _debts, "Sin deudas pendientes."),
        ("recent", "Últimos movimientos", "mylife", _recent, "Sin movimientos."),
    ],
}


async def _section(ctx: Ctx, tab: str, sid: str, title: str, app: str, run: Section, empty: str) -> dict:
    if not app:  # habits: not cached, they move with every reading session
        out: dict = {"id": sid, "title": title, "empty": empty, "blocks": []}
        try:
            out["blocks"] = await run(ctx)
        except Exception as exc:
            log.exception("Tab section %s/%s failed", tab, sid)
            out["error"] = cut(str(exc) if isinstance(exc, ConnectorError) else "error inesperado", 120)
        return out
    key = "tab:" + hashlib.sha256(json.dumps([ctx.owner, tab, sid, str(ctx.tz), ctx.now.date().isoformat()]).encode()).hexdigest()[:32]
    db = ctx.request.app.state.db
    now = datetime.now(UTC)
    hit = await db.presetCache.find_one({"_id": key, "expiresAt": {"$gt": now}})
    if hit:
        return hit["screen"]
    out: dict = {"id": sid, "title": title, "empty": empty, "blocks": []}
    ttl = CACHE_SECONDS
    try:
        out["blocks"] = await run(ctx)
    except Exception as exc:  # one section failing must not break the tab
        if not isinstance(exc, ConnectorError):
            log.exception("Tab section %s/%s failed", tab, sid)
            exc = ConnectorError("error inesperado")
        out["error"], ttl = cut(str(exc), 120), ERROR_CACHE_SECONDS
    await db.presetCache.replace_one({"_id": key}, {"screen": out, "expiresAt": now + timedelta(seconds=ttl)}, upsert=True)
    return out


def _ctx(request: Request, device: dict, settings: Settings, now_utc: datetime) -> Ctx:
    prefs = device.get("settings") or {}
    now = now_utc.astimezone(ZoneInfo(prefs.get("timezone") or settings.default_timezone))
    return Ctx(request, device["ownerSub"], now)


async def build_tab(request: Request, device: dict, settings: Settings, now_utc: datetime, tab: str, tenant: str = "all") -> dict:
    ctx = _ctx(request, device, settings, now_utc)
    specs = TABS[tab]
    apps = {app for _, _, app, _, _ in specs if app}
    connected = {app for app in apps if await ctx.connection(app) is not None} | {""}
    sections = await asyncio.gather(*(_section(ctx, tab, *spec) for spec in specs if spec[2] in connected))
    sections = list(sections)
    tenants: list[dict] = []
    if "negentropix" in connected:
        try:
            tenants = tenant_meta(await _tenants(ctx))
        except ConnectorError:
            pass
    if tenant and tenant != "all":
        sections = filter_tenant(sections, tenant)
    missing = sorted(apps - connected)
    # Habits only when there is something to show (a reader session or MyLife habits).
    sections = [s for s in sections if s["id"] != "habits" or s["blocks"] or s.get("error")]
    return {
        "v": 1, "tab": tab, "ts": int(now_utc.timestamp()), "updatedAt": ctx.now.strftime("%H:%M"),
        "tenants": tenants, "sections": sections,
        "notice": f"Enciende {', '.join(APPS[a]['name'] for a in missing)} en eink.negentropix.app" if missing else "",
    }


# --- one item ------------------------------------------------------------------------------

class NotFound(Exception):
    pass


def _field(label: str, value: Any) -> dict | None:
    return {"label": label, "value": cut(value, 60)} if value not in (None, "") else None


def ticket_detail(c: dict, tenants: list[dict], tz: ZoneInfo) -> dict:
    codes = {t["id"]: t.get("name") or t.get("short") for t in tenants if t.get("id")}
    gci = c.get("gci") or {}
    upd = parse_dt(gci.get("updatedAt") or c.get("updatedAt"))
    fields = [_field("Estado", CASE_STATUS_LONG.get(c.get("status"), c.get("status"))), _field("Severidad", f"S{c.get('severity') or '?'}"),
              _field("Cliente", c.get("customer")), _field("Tenant", codes.get(c.get("tenantId"))),
              _field("Actualizado", short_date(upd.astimezone(tz).date()) + upd.astimezone(tz).strftime(" %H:%M") if upd else None)]
    sections = [{"title": t, "text": md_plain(gci.get(k))} for t, k in
                (("Problema", "problemDescription"), ("Estado actual", "currentStatus"), ("Plan de acción", "actionPlan"))]
    return {"kind": "ticket", "id": str(c.get("id")), "title": cut(c.get("title") or "Sin título", 120),
            "subtitle": cut(c.get("number"), 40), "fields": [f for f in fields if f],
            "sections": [s for s in sections if s["text"]] or [{"title": "GCI", "text": "Sin GCI todavía."}]}


def task_detail(w: dict, tenants: list[dict], sprints: list[dict]) -> dict:
    codes = {t["id"]: t.get("name") or t.get("short") for t in tenants if t.get("id")}
    sprint = next((s.get("name") for s in sprints if s.get("id") == w.get("sprintId") and w.get("sprintId")), None)
    fields = [_field("Estado", TASK_STATUS.get(w.get("status"), w.get("status"))), _field("Prioridad", PRIORITY.get(w.get("priority"))),
              _field("Esfuerzo", effort(w.get("effort"))), _field("Tenant", codes.get(w.get("tenantId"))),
              _field("Sprint", sprint or ("Backlog" if not w.get("sprintId") else None))]
    text = md_plain(w.get("description"))
    return {"kind": "task", "id": str(w.get("id")), "title": cut(w.get("title") or f"#{w.get('id')}", 120),
            "subtitle": f"#{w.get('id')}", "fields": [f for f in fields if f],
            "sections": [{"title": "Descripción", "text": text}] if text else []}


def event_detail(e: dict, tenants: list[dict], now: datetime) -> dict:
    codes = {t["id"]: t.get("name") or t.get("short") for t in tenants if t.get("id")}
    when = next(((t.strftime("%H:%M") if t else "Todo el día") for t, ev in events_on([e], now.date(), now.tzinfo)), None)
    if when is None:
        s = parse_dt(e.get("start"))
        when = (short_date(s.astimezone(now.tzinfo).date()) + ("" if e.get("allDay") else s.astimezone(now.tzinfo).strftime(" %H:%M"))) if s else ""
    fields = [_field("Cuándo", when), _field("Dónde", e.get("location")), _field("Tenant", codes.get(e.get("tenantId")))]
    text = md_plain(e.get("description"))
    return {"kind": "event", "id": str(e.get("id")), "title": cut(e.get("title") or "Sin título", 120), "subtitle": "",
            "fields": [f for f in fields if f], "sections": [{"title": "Notas", "text": text}] if text else []}


async def build_item(request: Request, device: dict, settings: Settings, now_utc: datetime, kind: str, item_id: str) -> dict:
    ctx = _ctx(request, device, settings, now_utc)
    tenants = await _tenants(ctx)
    allowed = {t["id"] for t in tenants if t.get("id")}
    coll = {"ticket": "cases", "task": "workItems", "event": "events"}[kind]
    doc = next((d for d in _list(await ctx.get("negentropix", f"/api/data/{coll}")) if str(d.get("id")) == item_id), None)
    if doc is None or doc.get("tenantId") not in allowed:
        raise NotFound(kind)
    if kind == "ticket":
        return ticket_detail(doc, tenants, ctx.tz)
    if kind == "task":
        return task_detail(doc, tenants, _list(await ctx.get("negentropix", "/api/data/sprints")))
    return event_detail(doc, tenants, ctx.now)
