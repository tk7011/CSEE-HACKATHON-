"""A table row becomes a contract rule (design §5.4).

Names: each name the model wrote is matched against the data with rules.resolve_name (aliases, typos). An exact
match or one close spelling is kept (the close spelling is reported, so the proposal can say "I read X as Y");
no match or several matches become issues the parser asks about. The real names then go into scope.selector, and
rules.resolve_selector gives the id lists.

Weeks: code, never the model, turns weeks, ranges, rhythms, months and dates into week numbers
(README month rule: a week belongs to the month of its Monday; D3: dates block every week they touch).
"""

from __future__ import annotations

import difflib
import re
from datetime import date

from .deps import rules

ALL_WEEKS = list(range(1, 14))
_MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                       "september", "october", "november", "december"], start=1)}

# Selector key -> the kind of name it holds (rules.resolve_name kinds). Country keys and name words stay as said.
_NAME_KEYS = {"category": "category", "product_names": "product", "supplier_names": "supplier",
              "warehouse_names": "warehouse"}

# A rule needs these numbers; null means the planner didn't say it (never filled in: we ask).
_REQUIRED = {
    "stock_min": [("days", "units", "cover_weeks")],
    "stock_max_on_arrival": [("days", "units")],
    "line_max": [("max_units",)],
    "sum_limit": [("measure",), ("op",), ("value",)],
    "multiple_of": [("multiple",)],
    "order_size_min": [("min_units",)],
    "lost_sales_max": [("max_units", "max_share")],
    "stock_value_max": [("max_value",)],
    "surcharge": [("measure",), ("amount",)],
    "cost_max": [("max_cost",)],
}


# Stock is per product and warehouse: a stock rule can't be scoped by supplier (DECISIONS 2026-12-11). "Products
# from Lotavana" lists the products Lotavana supplies; "products from Germany" uses product_supplier_country.
STOCK_TYPES = {"stock_min", "stock_max_on_arrival", "lost_sales_max", "stock_value_max"}
# Params that may be fractions; all other whole-number floats from the model become ints (12.0 -> 12).
_FLOAT_PARAMS = {"days", "unless_days_below", "value", "penalty_per_unit", "max_share", "max_value", "amount", "above",
                 "max_cost"}


def _supplier_to_products(selector: dict, data: dict) -> dict:
    sel = dict(selector)
    if sel.get("supplier_country"):
        sel["product_supplier_country"] = sorted(set(sel.get("product_supplier_country") or []) | set(sel.pop("supplier_country")))
    if sel.get("supplier_names"):
        wanted = sel.pop("supplier_names")
        ids = {i for i, s in data["suppliers"].items() if s["name"] in wanted}
        names = sorted({data["products"][p]["name"] for (s, p) in data["lanes"] if s in ids})
        sel["product_names"] = sorted(set(sel.get("product_names") or []) | set(names)) if not sel.get("product_names") else \
            sorted(set(sel["product_names"]) & set(names))
    return sel


def _issue(kind: str, detail: str, names: list[str] | None = None) -> dict:
    return {"kind": kind, "detail": detail, "names": names or []}


# ---------------------------------------------------------------- weeks

def _date(s: str) -> date:
    return date.fromisoformat(s)


# "weeks 1, 3, 5, ..." / "2, 4, 6 etc.": the planner gives the start of a rhythm, not the whole list.
_LIST_GOES_ON = re.compile(r"\d\s*,?\s*(\.{2,}|…|\betc\b\.?|\band so (on|forth)\b)", re.I)
_ODD_EVEN = re.compile(r"\b(odd|uneven|even)[- ]numbered weeks?\b|\b(odd|uneven|even) weeks?\b", re.I)


def continue_rhythm(when: dict, quote: str) -> dict:
    """A week list that the quote says goes on ("1, 3, 5, ...") or "odd / even weeks" becomes every_n_weeks +
    start_week, so code counts the rest of the weeks up to 13 (live run 2026-12-12: the model listed only 1, 3, 5
    and the rule wrongly blocked weeks 7-13)."""
    when = dict(when or {})
    weeks = sorted(set(when.get("weeks") or []))
    odd_even = _ODD_EVEN.search(quote or "")
    if len(weeks) >= 2 and _LIST_GOES_ON.search(quote or ""):
        steps = {b - a for a, b in zip(weeks, weeks[1:])}
        if len(steps) == 1:
            when.update(weeks=None, every_n_weeks=steps.pop(), start_week=weeks[0])
    elif odd_even and not when.get("every_n_weeks"):
        word = (odd_even.group(1) or odd_even.group(2)).lower()
        if not weeks or all(w % 2 == (0 if word == "even" else 1) for w in weeks):
            # "odd weeks 1 to 11": the range the planner states still bounds the rhythm
            if weeks and re.search(rf"\b{weeks[0]}\s*(?:to|-|–|until|through|thru)\s*(?:week\s*)?{weeks[-1]}\b",
                                   quote or "", re.I):
                when.update(from_week=weeks[0], to_week=weeks[-1])
            when.update(weeks=None, every_n_weeks=2, start_week=2 if word == "even" else 1)
    return when


def weeks_of(when: dict) -> tuple[list[int] | None, list[str]]:
    """The weeks a rule applies in (None = all 13) and any problems. Code applies the README calendar."""
    when = when or {}
    mode = when.get("mode") or "all"
    problems: list[str] = []
    listed: set[int] | None = None

    def add(ws):
        nonlocal listed
        listed = (listed or set()) | set(ws)

    if when.get("weeks"):
        add(w for w in when["weeks"] if 1 <= w <= 13)
        if any(not 1 <= w <= 13 for w in when["weeks"]):
            problems.append("weeks outside 1-13")
    # A span (from/to, before, until, after, first/last n) and a rhythm (every n weeks) together mean the rhythm
    # INSIDE the span: "the odd weeks 1 to 11" -> 1, 3, ..., 11 (live run 14:31: a union blocked only week 12).
    span: set[int] | None = None

    def within(ws):
        nonlocal span
        span = (span or set()) | set(ws)

    if when.get("from_week") or when.get("to_week"):
        within(range(when.get("from_week") or 1, (when.get("to_week") or 13) + 1))
    # Relative words: the planner's number is kept as said, code counts the weeks.
    if when.get("before_week"):
        within(range(1, when["before_week"]))                 # before week 5 -> 1..4
    if when.get("until_week"):
        within(range(1, when["until_week"] + 1))              # until / up to / through week 5 -> 1..5
    if when.get("after_week"):
        within(range(when["after_week"] + 1, 14))             # after week 5 -> 6..13
    if when.get("first_n_weeks"):
        within(range(1, when["first_n_weeks"] + 1))           # the first 3 weeks -> 1..3
    if when.get("last_n_weeks"):
        within(range(14 - when["last_n_weeks"], 14))          # the last 3 weeks -> 11..13
    rhythm = set(range(when.get("start_week") or 1, 14, when["every_n_weeks"])) if when.get("every_n_weeks") else None
    if span is not None and rhythm is not None:
        add(span & rhythm)
    elif span is not None:
        add(span)
    elif rhythm is not None:
        add(rhythm)
    if when.get("months"):
        for m in when["months"]:
            num = _MONTHS.get(str(m).strip().lower())
            if num in rules.MONTH_WEEKS:
                add(rules.MONTH_WEEKS[num])
            else:
                problems.append(f"{m} has no week in the plan (weeks 1-13 = January to March 2027)")
                add([])
    if when.get("from_date") or when.get("to_date"):
        try:
            first = _date(when["from_date"]) if when.get("from_date") else rules.PLANNING_START
            last = _date(when["to_date"]) if when.get("to_date") else date(2027, 4, 4)
            ws = rules.weeks_overlapping(first, last, "any_day")
            if not ws:
                problems.append(f"{first} to {last} is outside the plan (weeks 1-13)")
            add(ws)
        except (ValueError, TypeError):
            problems.append(f"unreadable date {when.get('from_date')!r} / {when.get('to_date')!r}")

    if mode == "only_in":
        if listed is None:
            problems.append("'only in' without the allowed weeks")
            return None, problems
        return [w for w in ALL_WEEKS if w not in listed], problems
    if listed is None:
        return None, problems
    return sorted(listed), problems


# ---------------------------------------------------------------- names

_SIZE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(ml|l|g|kg)\b")


def _size(text: str) -> str | None:
    m = _SIZE.search(text.lower())
    return f"{float(m.group(1).replace(',', '.')):g} {m.group(2)}" if m else None


def _small_slip(said: str, real: str) -> bool:
    """A close spelling counts only as a slip of the same name: the words written must match the start of the real
    name closely (ratio >= 0.85), and a size, if written, must be the same size. "Castorela Alimentos" and
    "Brenkof" pass; "coconut oil" (Coconut Milk), "olive oil 1 l" (500 ml) and "Mekoralis Ltd" don't."""
    if _size(said) and _size(said) != _size(real):
        return False
    s_words = _SIZE.sub("", said.lower()).split()
    r_words = _SIZE.sub("", real.lower()).split()
    if not s_words:
        return False
    if len(s_words) > len(r_words):
        return False
    # every written word must be a slip of the real name's word in the same place ("oil" vs "milk" is not)
    return all(difflib.SequenceMatcher(None, a, b).ratio() >= 0.8 for a, b in zip(s_words, r_words))


def _canonical(kind: str, name: str) -> tuple[str | None, str | None, list[str]]:
    """(real name, understood-from typo or None, candidates when unclear)."""
    hits = [h for h in rules.resolve_name(name, (kind,))]
    exact = {h["name"] for h in hits if h["exact"]}
    if len(exact) == 1:
        return exact.pop(), None, []
    if len(exact) > 1:
        return None, None, sorted(exact)
    close = sorted({h["name"] for h in hits})
    if len(close) == 1 and _small_slip(name, close[0]):
        return close[0], close[0], []
    return None, None, close


_KEY_OF_KIND = {v: k for k, v in _NAME_KEYS.items()}


def _other_kind(name: str, kind: str) -> tuple[str, str] | None:
    """A name written under the wrong key ("Snacks" as a product): (right key, real name) if exactly one exact hit."""
    hits = [h for h in rules.resolve_name(name) if h["exact"] and h["kind"] != kind and h["kind"] in _KEY_OF_KIND]
    if len({(h["kind"], h["name"]) for h in hits}) == 1:
        return _KEY_OF_KIND[hits[0]["kind"]], hits[0]["name"]
    return None


_ALL_WORDS = re.compile(r"\b(all|every|each|whole|entire|range|both|any)\b", re.I)


def _pick(name: str, candidates: list[str], message: str) -> list[str] | None:
    """A4: several data names fit what the planner wrote; code decides from the words when it can.
    A size written ("coconut water 500 ml") -> the one product of that size. "all / every / the whole range of"
    just before the name -> all of them. Else None (the model looks again)."""
    size = _size(name)
    if size:
        same = [c for c in candidates if _size(c) == size]
        return same if len(same) == 1 else None
    low = " ".join(message.lower().split())
    at = low.find(name.lower())
    before = low[max(0, at - 40):at] if at >= 0 else ""
    if at >= 0 and _ALL_WORDS.search(before):
        return candidates
    return None


def _canonical_selector(selector: dict, message: str = "") -> tuple[dict, list[dict], list[tuple[str, str]]]:
    sel, issues, understood = {}, [], []

    def fix(block: dict, out: dict):
        for key, names in (block or {}).items():
            if names in (None, [], {}):
                continue
            if key == "exclude":
                sub = {}
                fix(names, sub)
                if sub:
                    out["exclude"] = sub
                continue
            kind = _NAME_KEYS.get(key)
            if kind is None:
                out[key] = list(names)
                continue
            real = []
            for n in names:
                name, typo_of, candidates = _canonical(kind, n)
                moved = None if (name or candidates) else _other_kind(n, kind)
                if moved:
                    out.setdefault(moved[0], [])
                    if moved[1] not in out[moved[0]]:
                        out[moved[0]].append(moved[1])
                    continue
                if name:
                    real.append(name)
                    if typo_of and n.strip().lower() != name.lower():
                        understood.append((n, name))
                elif candidates and _pick(n, candidates, message):
                    picked = _pick(n, candidates, message)
                    real += picked
                    understood.append((n, ", ".join(picked)))
                elif candidates:
                    issues.append({**_issue("ambiguous_name", f"'{n}' could be {', '.join(candidates)}",
                                            [n] + candidates), "key": key})
                else:
                    issues.append({**_issue("unknown_name", f"no {kind} called '{n}' in the data", [n]),
                                   "key": key, "kind_of_name": kind})
            if real:
                out[key] = sorted(set(out.get(key, [])) | set(real), key=(out.get(key, []) + real).index)

    fix(selector, sel)
    return sel, issues, understood


# ---------------------------------------------------------------- the rule

def row_to_rule(row: dict, data: dict, message: str) -> tuple[dict | None, list[dict], list[tuple[str, str]]]:
    """(rule in stored form without id, issues, [(name as written, name understood)]). rule is None if any issue."""
    rtype = row.get("type")
    if rtype not in rules.RULE_TYPES:
        return None, [_issue("unsupported", f"'{row.get('quote', '')}' fits no rule type we can plan with")], []

    selector, issues, understood = _canonical_selector(row.get("selector") or {}, message)
    # Time is checked by a second reading (timeagent.py), not by word patterns (Taha, 16:55).
    weeks, week_problems = weeks_of(row.get("when") or {})
    issues += [_issue("invalid", p) for p in week_problems]

    params = {k: v for k, v in (row.get("params") or {}).items() if k in rules.PARAM_KEYS[rtype] and v is not None}
    for group in _REQUIRED.get(rtype, []):
        if not any(params.get(k) is not None for k in group):
            issues.append(_issue("missing_number", f"the rule needs {' or '.join(group)}, the message doesn't say it",
                                 list(group)))
    if issues:
        return None, issues, understood

    if rtype in STOCK_TYPES:
        selector = _supplier_to_products(selector, data)
    if weeks == []:
        return None, [_issue("invalid", "no week of the plan is left for this rule")], understood
    if weeks is not None and sorted(weeks) == ALL_WEEKS:
        weeks = None            # "weeks 1 to 13" / "this quarter" = every week of the plan: stored as all weeks
    params = {k: (int(v) if isinstance(v, float) and v.is_integer() and k not in _FLOAT_PARAMS else v)
              for k, v in params.items()}

    resolved, problems = rules.resolve_selector(selector, data) if selector else ({}, [])
    if problems:
        return None, [_issue("invalid", p) for p in problems], understood

    def _all_is_null(ids, table):       # "Hamburg and Munich" = every warehouse: stored as all (null)
        return None if ids is not None and sorted(ids) == sorted(data[table]) else ids
    scope = {"suppliers": _all_is_null(resolved.get("suppliers"), "suppliers"),
             "products": _all_is_null(resolved.get("products"), "products"),
             "warehouses": _all_is_null(resolved.get("warehouses"), "warehouses"), "weeks": weeks}
    if selector:
        scope["selector"] = selector
    if selector and resolved.get("products") == [] and rtype not in ("data_change",):
        # The selector matches no product in the data. Not a slip for the model to repair: either a value the
        # selection depends on is missing (a supplier with no country -> data_gap, decided by parse with gaps.py)
        # or the planner names a group the data doesn't have (-> question). `rule` is the provisional rule.
        provisional = rules.normalize_rule({"type": rtype, "scope": {**scope, "selector": selector},
                                            "params": params})
        provisional["description"] = row.get("quote", "")
        provisional["source"] = {"kind": "planner", "text": message, "file": None, "quote": row.get("quote", "")}
        said = ", ".join(f"{k} {v}" for k, v in selector.items() if k != "exclude")
        return None, [{"kind": "empty_scope", "detail": f"no product in the data matches {said}",
                       "names": [str(x) for v in selector.values() if isinstance(v, list) for x in v][:3],
                       "rule": provisional}], understood
    source_file = row.get("source") if row.get("source") not in (None, "", "message", "original message") else None
    rule = {"type": rtype, "scope": scope, "params": params,
            "source": {"kind": "document" if source_file else "planner", "text": message, "file": source_file,
                       "quote": row.get("quote", "")}}
    rule = rules.normalize_rule(rule)
    errors = rules.validate_rule(rule, data)
    if errors:
        return None, [_issue("invalid", e) for e in errors], understood
    rule["description"] = rules.describe(rule)
    rule["label"] = rules.label_of(rule)
    return rule, [], understood


# ---------------------------------------------------------------- data_change rows (values the planner gives)

_CHANGE_VALUE = {"price": "price", "lead_time": "lead_time_weeks", "min_order_quantity": "min_order_quantity"}


def _one(name: str | None, kind: str, issues: list, understood: list) -> int | None:
    """The id of one supplier/product name; an issue when it is unknown or could be several."""
    if not name:
        issues.append(_issue("missing_number", f"which {kind} the value is for", [kind]))
        return None
    hits = rules.resolve_name(name, (kind,))
    if not hits:
        issues.append(_issue("unknown_name", f"'{name}' is not a {kind} in the data", [name]))
        return None
    if len({h["id"] for h in hits}) > 1 or not hits[0]["exact"]:
        if not (len({h["id"] for h in hits}) == 1 and _small_slip(name, hits[0]["name"])):
            issues.append(_issue("ambiguous_name", f"'{name}' could be {', '.join(h['name'] for h in hits)}",
                                 [h["name"] for h in hits]))
            return None
    if hits[0]["name"].lower() != name.lower():
        understood.append((name, hits[0]["name"]))
    return hits[0]["id"]


def _data_field(data: dict, entity: str, ident: int, said: str) -> str:
    """The data's own field for a field the model named ("shelf life" -> shelf_life_days): the one key of that
    entity that starts with the said words, else the said words as a key."""
    key = "_".join(said.lower().replace("-", " ").split())
    fields = list((data.get(entity + "s") or {}).get(ident, {}))
    if key in fields:
        return key
    hits = [f for f in fields if f.startswith(key)]
    return hits[0] if len(hits) == 1 else key


def _pct(ch: dict, issues: list) -> float | None:
    """The relative change in percent: +v (up), -v (down), v-100 (only v% remaining)."""
    v, d = ch.get("value"), ch.get("change")
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        issues.append(_issue("missing_number", f"by how much the {ch.get('kind', '').split('_')[0]} changes", ["value"]))
        return None
    if d not in ("up", "down", "remaining"):
        issues.append(_issue("missing_number", f"whether the {ch.get('kind', '').split('_')[0]} goes up or down",
                             ["direction"]))
        return None
    pct = v if d == "up" else -v if d == "down" else v - 100
    return int(pct) if float(pct).is_integer() else pct


def _num(v):
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return None
    return int(v) if float(v).is_integer() else v


def change_to_rule(row: dict, data: dict) -> tuple[dict | None, list[dict], list[tuple[str, str]]]:
    """A data_change row -> (data_change rule, issues, understood names). Names -> ids here; the checker's format
    (CONTRACT §2), relative kinds stored with the planner's own numbers (rules.to_absolute does the arithmetic)."""
    issues, understood, changes = [], [], {}
    all_weeks = sorted(data["weeks"]) if isinstance(data.get("weeks"), (list, tuple, set)) else list(ALL_WEEKS)

    def add(kind, item):
        changes.setdefault(kind, []).append(item)

    # A change without its own weeks takes the row's time words (dates, months, "the first 3 weeks"), counted by
    # the same code as every rule: "From 15 February to 14 March, Hamburg runs at 40%" -> weeks 7-10.
    row_weeks, week_problems = weeks_of(row.get("when") or {})
    issues += [_issue("invalid", p) for p in week_problems]
    if row_weeks is not None and sorted(row_weeks) == ALL_WEEKS:
        row_weeks = None
    for ch in row.get("changes") or []:
        kind = ch.get("kind")
        weeks = sorted(set(ch["weeks"])) if ch.get("weeks") else (sorted(row_weeks) if row_weeks else None)
        if kind == "attribute":
            entity = "supplier" if ch.get("supplier") else "product"
            ident = _one(ch.get(entity), entity, issues, understood)
            if ident is None or not ch.get("field") or ch.get("value") in (None, ""):
                if ident is not None:
                    issues.append(_issue("missing_number", f"the new {ch.get('field') or 'value'} of "
                                                           f"{ch.get(entity)}", ["value"]))
                continue
            field = _data_field(data, entity, ident, str(ch["field"]))
            value = ch["value"]
            if isinstance(value, float) and value.is_integer():
                value = int(value)
            add("attribute", {"entity": entity, "id": ident, "field": field, "value": value})
        elif kind in ("capacity", "capacity_pct"):
            w = _one(ch.get("warehouse"), "warehouse", issues, understood)
            if w is None:
                continue
            if kind == "capacity":
                v = _num(ch.get("value"))
                if v is None:
                    issues.append(_issue("missing_number", f"the capacity of {ch.get('warehouse')}", ["value"]))
                    continue
                for wk in weeks or all_weeks:
                    add("capacity", {"warehouse": w, "week": wk, "capacity": v})
            else:
                pct = _pct(ch, issues)
                if pct is not None:
                    add("capacity_pct", {"warehouse": w, "weeks": weeks, "pct": pct})
        elif kind in ("demand", "demand_pct"):
            p = _one(ch.get("product"), "product", issues, understood)
            r = _one(ch.get("retailer"), "retailer", issues, understood) if ch.get("retailer") else None
            w = _one(ch.get("warehouse"), "warehouse", issues, understood) if ch.get("warehouse") else None
            if p is None or (ch.get("warehouse") and w is None) or (ch.get("retailer") and r is None):
                continue
            if r is not None:           # a retailer's demand: its own warehouse (code knows it, the model doesn't)
                if kind == "demand_pct":
                    pct = _pct(ch, issues)
                    if pct is not None:
                        add("demand_pct", {"product": p, "warehouse": None, "retailer": r, "weeks": weeks, "pct": pct})
                    continue
                w = (rules.load_names().get("retailers") or {}).get(str(r), {}).get("warehouse") or w
            if kind == "demand":
                v = _num(ch.get("value"))
                if v is None:
                    issues.append(_issue("missing_number", f"the new demand of {ch.get('product')}", ["value"]))
                    continue
                for wh in ([w] if w else sorted(data["warehouses"])):
                    for wk in weeks or all_weeks:
                        add("demand", {"product": p, "warehouse": wh, "week": wk, "quantity": v})
            else:
                pct = _pct(ch, issues)
                if pct is not None:
                    add("demand_pct", {"product": p, "warehouse": w, "weeks": weeks, "pct": pct})
        elif kind == "lane":
            s_ = _one(ch.get("supplier"), "supplier", issues, understood)
            p = _one(ch.get("product"), "product", issues, understood)
            vals = {k: _num(ch.get(k)) for k in ("price", "lead_time_weeks", "min_order_quantity")}
            if s_ is None or p is None:
                continue
            if any(v is None for v in vals.values()):
                issues.append(_issue("missing_number", f"the {', '.join(k.replace('_', ' ') for k, v in vals.items() if v is None)} "
                                                       f"of {ch.get('product')} from {ch.get('supplier')}",
                                     [k for k, v in vals.items() if v is None]))
                continue
            add("lane", {"supplier": s_, "product": p, **vals})
        elif kind in ("price", "lead_time", "min_order_quantity", "price_pct", "lead_time_delta"):
            s_ = _one(ch.get("supplier"), "supplier", issues, understood)
            whole_supplier = kind != "price" and not ch.get("product")      # null product = every lane of it
            p = None if whole_supplier else _one(ch.get("product"), "product", issues, understood)
            if s_ is None or (p is None and not whole_supplier):
                continue
            if p is not None and (s_, p) not in data["lanes"]:
                issues.append(_issue("invalid", f"changes: {ch.get('supplier')} doesn't supply {ch.get('product')}"))
                continue
            if kind in ("price_pct", "lead_time_delta"):
                if kind == "lead_time_delta":
                    v = _num(ch.get("value"))
                    if v is None or ch.get("change") not in ("up", "down"):
                        issues.append(_issue("missing_number", f"by how many weeks the lead time of "
                                                               f"{ch.get('supplier')} changes", ["value"]))
                        continue
                    add(kind, {"supplier": s_, "product": p, "weeks_delta": v if ch["change"] == "up" else -v})
                else:
                    pct = _pct(ch, issues)
                    if pct is not None:
                        item = {"supplier": s_, "product": p, "pct": pct}
                        if weeks:
                            item["weeks"] = weeks
                        add(kind, item)
                continue
            value = ch.get("value")
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                issues.append(_issue("missing_number", f"the new {kind.replace('_', ' ')} of {ch.get('product') or 'its products'} "
                                                       f"from {ch.get('supplier')}", ["value"]))
                continue
            if kind != "price" and float(value).is_integer():
                value = int(value)
            item = {"supplier": s_, "product": p, _CHANGE_VALUE[kind]: value}
            if kind == "price" and weeks:
                item["weeks"] = weeks
            add(kind, item)
        else:
            issues.append(_issue("unsupported", f"'{row.get('quote', '')}': changing {kind} isn't supported"))
    if issues or not changes:
        return None, issues or [_issue("missing_number", "which value changes", ["value"])], understood
    rule = rules.normalize_rule({"type": "data_change", "scope": {"suppliers": None, "products": None,
                                                                  "warehouses": None, "weeks": None},
                                 "params": {"changes": changes}})
    problems = rules.validate_rule(rule, data)
    if problems:
        return None, [_issue("invalid", p) for p in problems], understood
    rule["description"] = rules.describe(rule)
    rule["label"] = rules.label_of(rule)
    return rule, [], understood
