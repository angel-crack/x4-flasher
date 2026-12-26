"""Calculated data: one of the person's data, taken through a few steps (filter, calculate,
group, combine, sort, limit). The result is a table like any other, so whatever shows a data
item shows these too, and one can be made from another.

Everything here is pure: `run` gets the tables already read. feed.py reads them.
"""

import math
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

NUMERIC = ("number", "money", "percent", "minutes")
DATES = ("date", "datetime", "month")
MAX_STEPS, MAX_ROWS, MAX_FIELDS = 12, 500, 40


@dataclass
class Table:
    rows: list[dict]
    fields: list[dict]      # {key, label, type}
    record: bool = False    # one thing with several fields, not a list

    def field(self, key: str | None) -> dict | None:
        return next((f for f in self.fields if f["key"] == key), None)


class StepError(Exception):
    """A step that can't be done, said for the person."""


# --- reading values ------------------------------------------------------------------------

def num(v: Any) -> float | int | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, str):
        try:
            v = float(v)
        except ValueError:
            return None
    return v if isinstance(v, (int, float)) and math.isfinite(v) else None


def day(v: Any, tz) -> date | None:
    """The day of a date or a moment, in the person's time zone."""
    if not isinstance(v, str):
        return None
    try:
        when = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (when.astimezone(tz) if when.tzinfo else when).date()


def fold(v: Any) -> str:
    text = unicodedata.normalize("NFD", str(v if v is not None else ""))
    return "".join(c for c in text if not unicodedata.combining(c)).strip().lower()


def _tidy(v: float | int | None) -> float | int | None:
    if v is None or not math.isfinite(v):
        return None
    v = round(v, 4)
    return int(v) if v == int(v) else v


def _guess(values: list) -> str:
    known = [v for v in values if v is not None and v != ""]
    if known and all(isinstance(v, bool) for v in known):
        return "boolean"
    if known and all(num(v) is not None for v in known):
        return "number"
    if known and all(isinstance(v, str) and len(v) >= 10 and v[4:5] == "-" and day(v, None) for v in known):
        return "datetime" if any(len(v) > 10 for v in known) else "date"
    return "text"


def _flat(item: Any) -> dict:
    """A record as its plain values; those one level inside are "outer.inner"."""
    if not isinstance(item, dict):
        return {"value": item if not isinstance(item, list) else f"{len(item)} elementos"}
    out: dict = {}
    for k, v in item.items():
        if isinstance(v, dict):
            out.update({f"{k}.{k2}": v2 for k2, v2 in v.items() if not isinstance(v2, (dict, list))})
        elif not isinstance(v, list):
            out[str(k)] = v
    return out


def to_table(data: Any, fields: list[dict] | None = None) -> Table:
    """Any saved answer as a table. An app's catalog says its fields; for other APIs they are guessed."""
    record = not isinstance(data, list)
    items = [data] if record else data
    if fields:
        return Table([x for x in items if isinstance(x, dict)][:MAX_ROWS], [{k: f[k] for k in ("key", "label", "type")} for f in fields], record)
    rows = [_flat(x) for x in items[:MAX_ROWS]]
    keys = list(dict.fromkeys(k for r in rows for k in r))[:MAX_FIELDS]
    return Table(rows, [{"key": k, "label": "Valor" if k == "value" else k, "type": _guess([r.get(k) for r in rows])} for k in keys], record)


# --- the steps, as they are saved ------------------------------------------------------------

Key = Annotated[str, Field(min_length=1, max_length=130)]
NewKey = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,29}$")]
Label = Annotated[str, Field(max_length=60)]


class Filter(BaseModel):
    do: Literal["filter"]
    field: Key
    op: Literal["eq", "ne", "gt", "gte", "lt", "lte", "contains", "empty", "notEmpty", "yes", "no", "today", "past", "next", "thisMonth"]
    value: str | float | None = None


class Calc(BaseModel):
    do: Literal["calc"]
    key: NewKey
    label: Label = ""
    field: Key
    op: Literal["add", "sub", "mul", "div", "pct", "share", "running", "abs", "days"]
    other: Key | None = None     # the other field, or a number
    number: float | None = None


class Agg(BaseModel):
    key: NewKey
    op: Literal["sum", "avg", "min", "max", "count"]
    field: Key | None = None
    label: Label = ""


class Group(BaseModel):
    do: Literal["group"]
    by: Key | None = None         # none: everything into one record
    unit: Literal["day", "month"] = "day"
    aggs: list[Agg] = Field(min_length=1, max_length=6)


class Sort(BaseModel):
    do: Literal["sort"]
    field: Key
    desc: bool = False


class Limit(BaseModel):
    do: Literal["limit"]
    n: int = Field(ge=1, le=MAX_ROWS)


class Join(BaseModel):
    do: Literal["join"]
    key: NewKey
    sourceId: str = Field(min_length=1, max_length=40)
    left: Key | None = None       # none: the other's first record goes with every one of these
    right: Key | None = None


Step = Annotated[Filter | Calc | Group | Sort | Limit | Join, Field(discriminator="do")]


class Recipe(BaseModel):
    source: str = Field(min_length=1, max_length=40)
    steps: list[Step] = Field(default_factory=list, max_length=MAX_STEPS)


def inputs_of(source: str, steps: list[dict]) -> list[str]:
    return list(dict.fromkeys([source, *(s["sourceId"] for s in steps if s["do"] == "join")]))


# --- doing them ------------------------------------------------------------------------------

def _need(t: Table, key: str | None, numeric: bool = False) -> dict:
    f = t.field(key)
    if f is None:
        raise StepError("el campo que usaba ya no está")
    if numeric and f["type"] not in NUMERIC:
        raise StepError(f"«{f['label']}» no es un número")
    return f


def _filter(t: Table, s: dict, tables: dict, now: datetime) -> Table:
    f, op, value = _need(t, s["field"]), s["op"], s.get("value")
    key, kind, today = f["key"], f["type"], now.date()

    def keep(row: dict) -> bool:
        v = row.get(key)
        blank = v is None or v == ""
        if op in ("empty", "notEmpty"):
            return blank == (op == "empty")
        if op in ("yes", "no"):
            return bool(v) == (op == "yes")
        if op == "contains":
            return fold(value) in fold(v)
        if kind in DATES:
            d = day(v, now.tzinfo)
            if d is None:
                return op == "ne"
            if op == "today":
                return d == today
            if op == "thisMonth":
                return (d.year, d.month) == (today.year, today.month)
            if op in ("past", "next"):
                n = int(num(value) or 1)
                return today - timedelta(days=n - 1) <= d <= today if op == "past" else today <= d <= today + timedelta(days=n - 1)
            a, b = d, day(str(value or ""), now.tzinfo)
        elif kind in NUMERIC:
            a, b = num(v), num(value)
        else:
            a, b = fold(v), fold(value)
        if a is None or b is None:
            return op == "ne" and a != b
        return {"eq": a == b, "ne": a != b, "gt": a > b, "gte": a >= b, "lt": a < b, "lte": a <= b}.get(op, True)

    needs_value = op in ("eq", "ne", "gt", "gte", "lt", "lte", "contains", "past", "next")
    if needs_value and (value is None or value == ""):
        return t  # still being written: it filters nothing
    return Table([r for r in t.rows if keep(r)], t.fields, t.record)


CALC_LABEL = {"add": "Suma", "sub": "Diferencia", "mul": "Producto", "div": "División", "pct": "Porcentaje",
              "share": "Parte del total", "running": "Acumulado", "abs": "Sin signo", "days": "Días que faltan"}


def _calc(t: Table, s: dict, tables: dict, now: datetime) -> Table:
    op = s["op"]
    f = _need(t, s["field"], numeric=op != "days")
    if op == "days" and f["type"] not in DATES:
        raise StepError(f"«{f['label']}» no es una fecha")
    two = op in ("add", "sub", "mul", "div", "pct")
    g = _need(t, s["other"], numeric=True) if two and s.get("other") else None
    if two and g is None and s.get("number") is None:
        raise StepError("falta el segundo campo o un número")
    a = [num(r.get(f["key"])) for r in t.rows]
    b = [num(r.get(g["key"])) if g else s.get("number") for r in t.rows]
    total = sum(x for x in a if x is not None)
    out: list = []
    acc = 0.0
    for row, x, y in zip(t.rows, a, b, strict=True):
        if op == "days":
            d = day(row.get(f["key"]), now.tzinfo)
            out.append((d - now.date()).days if d else None)
        elif op == "running":
            acc += x or 0
            out.append(acc)
        elif x is None or (two and y is None):
            out.append(None)
        elif op == "abs":
            out.append(abs(x))
        elif op == "share":
            out.append(x / total * 100 if total else None)
        elif op in ("div", "pct"):
            out.append(None if not y else x / y * (100 if op == "pct" else 1))
        else:
            out.append(x + y if op == "add" else x - y if op == "sub" else x * y)
    kinds = [f["type"], g["type"] if g else "number"]
    if op in ("pct", "share"):
        kind = "percent"
    elif op == "days":
        kind = "number"
    elif op == "div":
        kind = "number" if g and kinds[0] == kinds[1] else kinds[0]
    elif op in ("abs", "running"):
        kind = kinds[0]
    else:  # money + a number is still money
        kind = next((k for k in kinds if k != "number"), "number")
    rows = [{**r, s["key"]: _tidy(v)} for r, v in zip(t.rows, out, strict=True)]
    return Table(rows, _with(t.fields, s["key"], s.get("label") or CALC_LABEL[op], kind), t.record)


def _with(fields: list[dict], key: str, label: str, kind: str) -> list[dict]:
    return [f for f in fields if f["key"] != key] + [{"key": key, "label": label, "type": kind}]


AGG_LABEL = {"sum": "Suma de", "avg": "Promedio de", "min": "Mínimo de", "max": "Máximo de"}


def _group(t: Table, s: dict, tables: dict, now: datetime) -> Table:
    by = _need(t, s["by"]) if s.get("by") else None
    dated = by is not None and by["type"] in DATES
    month = dated and (s.get("unit") == "month" or by["type"] == "month")
    groups: dict[Any, list[dict]] = {} if by else {None: t.rows}
    for r in t.rows if by else []:
        v = r.get(by["key"])
        if dated:
            d = day(v, now.tzinfo)
            if d is None:
                continue
            v = (d.replace(day=1) if month else d).isoformat()
        elif v is None or v == "":
            v = None if by["type"] in NUMERIC else "Sin dato"
        groups.setdefault(v, []).append(r)
    if dated:
        groups = dict(sorted(groups.items()))
    fields = [{"key": by["key"], "label": by["label"], "type": "month" if month else "date" if dated else by["type"]}] if by else []
    rows = [{by["key"]: v} if by else {} for v in groups]
    for a in s["aggs"]:
        if a["op"] == "count":
            f, kind, label = None, "number", "Cuántos"
        else:
            f = _need(t, a.get("field"), numeric=True)
            kind, label = f["type"], f"{AGG_LABEL[a['op']]} {f['label'].lower()}"
        for row, members in zip(rows, groups.values(), strict=True):
            values = [x for m in members if (x := num(m.get(f["key"]))) is not None] if f else members
            row[a["key"]] = (len(values) if f is None else _tidy(sum(values)) if a["op"] == "sum" else None if not values
                             else _tidy(sum(values) / len(values)) if a["op"] == "avg" else min(values) if a["op"] == "min" else max(values))
        fields = _with(fields, a["key"], a.get("label") or label, kind)
    return Table(rows, fields, record=by is None)


def _sort(t: Table, s: dict, tables: dict, now: datetime) -> Table:
    f = _need(t, s["field"])
    of = (lambda v: num(v)) if f["type"] in NUMERIC or f["type"] == "boolean" else (lambda v: fold(v) or None)
    if f["type"] == "boolean":
        of = lambda v: None if v is None else int(bool(v))  # noqa: E731
    known = [(k, r) for r in t.rows if (k := of(r.get(f["key"]))) is not None]
    rest = [r for r in t.rows if of(r.get(f["key"])) is None]  # nothing to compare: always at the end
    known.sort(key=lambda p: p[0], reverse=bool(s.get("desc")))
    return Table([r for _, r in known] + rest, t.fields, t.record)


def _limit(t: Table, s: dict, tables: dict, now: datetime) -> Table:
    return Table(t.rows[: s["n"]], t.fields, t.record)


def _join(t: Table, s: dict, tables: dict, now: datetime) -> Table:
    name, other = tables.get(s["sourceId"]) or ("", None)
    if other is None:
        raise StepError("el otro dato ya no existe")
    left = _need(t, s["left"]) if s.get("left") else None
    right = _need(other, s.get("right")) if left else None
    if right:
        index: dict[str, dict] = {}
        for r in other.rows:
            index.setdefault(fold(r.get(right["key"])), r)
        match = lambda r: index.get(fold(r.get(left["key"])), {})  # noqa: E731
    else:
        first = other.rows[0] if other.rows else {}
        match = lambda r: first  # noqa: E731
    fields, taken = list(t.fields), {f["label"] for f in t.fields}
    bring = [f for f in other.fields if f is not right]
    for f in bring:
        fields.append({"key": f"{s['key']}_{f['key']}", "label": f"{f['label']} ({name})"[:60] if f["label"] in taken else f["label"], "type": f["type"]})
    if len(fields) > MAX_FIELDS:
        raise StepError("juntos tienen demasiados campos")
    return Table([{**r, **{f"{s['key']}_{f['key']}": match(r).get(f["key"]) for f in bring}} for r in t.rows], fields, t.record)


DO = {"filter": _filter, "calc": _calc, "group": _group, "sort": _sort, "limit": _limit, "join": _join}


def run(table: Table, steps: list[dict], tables: dict[str, tuple[str, Table]], now: datetime) -> tuple[Table, list[list[dict]], tuple[int, str] | None]:
    """The result, the fields each step had to work with, and the step that failed (with its reason), if any."""
    stages = []
    for i, s in enumerate(steps):
        stages.append(table.fields)
        try:
            table = DO[s["do"]](table, s, tables, now)
        except StepError as exc:
            return table, stages, (i, str(exc))
    return table, [*stages, table.fields], None
