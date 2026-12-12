"""A table row becomes a contract rule (design §5.4).

Names: each name the model wrote is matched against the data with rules.resolve_name (aliases, typos). An exact
match or one close spelling is kept (the close spelling is reported, so the proposal can say "I read X as Y");
no match or several matches become issues the parser asks about. The real names then go into scope.selector, and
rules.resolve_selector gives the id lists.

Weeks: code, never the model, turns weeks, ranges, rhythms, months and dates into week numbers
(README month rule: a week belongs to the month of its Monday; D3: dates block every week they touch).
"""

from __future__ import annotations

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


def _issue(kind: str, detail: str, names: list[str] | None = None) -> dict:
    return {"kind": kind, "detail": detail, "names": names or []}


# ---------------------------------------------------------------- weeks

def _date(s: str) -> date:
    return date.fromisoformat(s)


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
    if when.get("from_week") or when.get("to_week"):
        add(range(when.get("from_week") or 1, (when.get("to_week") or 13) + 1))
    if when.get("every_n_weeks"):
        add(range(when.get("start_week") or 1, 14, when["every_n_weeks"]))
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

def _canonical(kind: str, name: str) -> tuple[str | None, str | None, list[str]]:
    """(real name, understood-from typo or None, candidates when unclear)."""
    hits = [h for h in rules.resolve_name(name, (kind,))]
    exact = {h["name"] for h in hits if h["exact"]}
    if len(exact) == 1:
        return exact.pop(), None, []
    if len(exact) > 1:
        return None, None, sorted(exact)
    close = sorted({h["name"] for h in hits})
    if len(close) == 1:
        return close[0], close[0], []
    return None, None, close


def _canonical_selector(selector: dict) -> tuple[dict, list[dict], list[tuple[str, str]]]:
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
                if name:
                    real.append(name)
                    if typo_of and n.strip().lower() != name.lower():
                        understood.append((n, name))
                elif candidates:
                    issues.append(_issue("ambiguous_name", f"'{n}' could be {', '.join(candidates)}", [n] + candidates))
                else:
                    issues.append(_issue("unknown_name", f"no {kind} called '{n}' in the data", [n]))
            if real:
                out[key] = real

    fix(selector, sel)
    return sel, issues, understood


# ---------------------------------------------------------------- the rule

def row_to_rule(row: dict, data: dict, message: str) -> tuple[dict | None, list[dict], list[tuple[str, str]]]:
    """(rule in stored form without id, issues, [(name as written, name understood)]). rule is None if any issue."""
    rtype = row.get("type")
    if rtype not in rules.RULE_TYPES:
        return None, [_issue("unsupported", f"'{row.get('quote', '')}' fits no rule type we can plan with")], []

    selector, issues, understood = _canonical_selector(row.get("selector") or {})
    weeks, week_problems = weeks_of(row.get("when") or {})
    issues += [_issue("invalid", p) for p in week_problems]

    params = {k: v for k, v in (row.get("params") or {}).items() if k in rules.PARAM_KEYS[rtype] and v is not None}
    for group in _REQUIRED.get(rtype, []):
        if not any(params.get(k) is not None for k in group):
            issues.append(_issue("missing_number", f"the rule needs {' or '.join(group)}, the message doesn't say it",
                                 list(group)))
    if issues:
        return None, issues, understood

    resolved, problems = rules.resolve_selector(selector, data) if selector else ({}, [])
    if problems:
        return None, [_issue("invalid", p) for p in problems], understood

    scope = {"suppliers": resolved.get("suppliers"), "products": resolved.get("products"),
             "warehouses": resolved.get("warehouses"), "weeks": weeks}
    if selector:
        scope["selector"] = selector
    source_file = row.get("source") if row.get("source") not in (None, "", "message") else None
    rule = {"type": rtype, "scope": scope, "params": params,
            "source": {"kind": "document" if source_file else "planner", "text": message, "file": source_file,
                       "quote": row.get("quote", "")}}
    rule = rules.normalize_rule(rule)
    rule["description"] = rules.describe(rule)
    rule["label"] = rules.label_of(rule)
    return rule, [], understood
