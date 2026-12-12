"""Conflicts between a new rule and the active rules (T4, D7).

A contradiction (a stock minimum above a stock maximum for the same product, warehouse and week; a ">= X" total
above a "<= Y" total) -> question naming the active rule, its value and its words, with two choices saved as
options: replace the old rule, or keep it and leave its products out of the new rule.
Two rules of the same type on the same products are NOT a conflict: both stay, the stricter one binds (D7),
and the proposal says so. Clashes only the solver sees (capacity, lead times) are found by the service's trial
solve (CONTRACT §5)."""

from __future__ import annotations

import copy

from .deps import rules


def _clash_keys(new: dict, old: dict, data: dict) -> set:
    """(product, warehouse) pairs where the two stock bounds contradict each other."""
    def bounds(rule):
        out = {}
        for c in rules.rule_to_checks(rule, data):
            if c["type"] in ("end_stock_min", "start_stock_max_on_arrival"):
                for p, w, wk, u in c["items"]:
                    out[p, w, wk] = u
        return out
    mins, maxs = (bounds(new), bounds(old)) if new["type"] == "stock_min" else (bounds(old), bounds(new))
    return {(p, w) for (p, w, wk), u in mins.items() if (p, w, wk) in maxs and u > maxs[p, w, wk]}


def _split(new: dict, clash: set, data: dict) -> list[dict]:
    """The new rule kept wherever it doesn't contradict: per warehouse, without the products that clash THERE.
    "30 days of drinks" against "at most 10 days of drinks in Hamburg" -> 30 days of drinks in Munich only."""
    whs = new["scope"].get("warehouses") or sorted(data["warehouses"])
    by_set: dict = {}
    for w in whs:
        drop = frozenset(p for p, w2 in clash if w2 == w)
        by_set.setdefault(drop, []).append(w)
    out = []
    for drop, ws in by_set.items():
        part = copy.deepcopy(new)
        part["scope"]["warehouses"] = None if sorted(ws) == sorted(data["warehouses"]) else sorted(ws)
        sel = part["scope"].get("selector")
        if sel and part["scope"]["warehouses"] is not None:
            part["scope"]["selector"] = {**sel, "warehouse_names": [data["warehouses"][w]["name"] for w in sorted(ws)]}
        r = _narrowed(part, set(drop), data) if drop else _finish(part, data)
        if r is not None:
            out.append(r)
    return out


def _finish(r: dict, data: dict) -> dict | None:
    r.pop("id", None)
    r["description"] = rules.describe(r)
    r["label"] = rules.label_of({k: v for k, v in r.items() if k != "label"})
    if rules.validate_rule(r, data):
        r["scope"].pop("selector", None)            # the selector can't say it: keep the id lists only
        r["description"] = rules.describe(r)
    return r if not rules.validate_rule(r, data) else None


def _narrowed(new: dict, clash_products: set, data: dict) -> dict | None:
    """The new rule without the clashing products (selector + exclude when it has one), or None if nothing is left."""
    r = copy.deepcopy(new)
    scope = r["scope"]
    products = scope.get("products") or sorted(data["products"])
    left = [p for p in products if p not in clash_products]
    if not left:
        return None
    sel = scope.get("selector")
    if sel:
        names = sorted(data["products"][p]["name"] for p in clash_products if p in products)
        ex = dict(sel.get("exclude") or {})
        ex["product_names"] = sorted(set(ex.get("product_names") or []) | set(names))
        sel = {**sel, "exclude": ex}
        ids, problems = rules.resolve_selector(sel, data)
        if problems or sorted(ids.get("products") or []) != sorted(left):
            sel = None                     # the selector can't say it: keep the product list only
    scope["products"] = left
    if sel:
        scope["selector"] = sel
    else:
        scope.pop("selector", None)
    r.pop("id", None)
    r["description"] = rules.describe(r)
    r["label"] = rules.label_of({k: v for k, v in r.items() if k != "label"})
    return r if not rules.validate_rule(r, data) else None


def conflict_answer(ops: list[dict], active_rules: list[dict], data: dict) -> tuple[str, dict, dict] | None:
    """(question text, cause, pending with options and literal_ops) for the first added rule that contradicts
    active rules; None when nothing contradicts."""
    for op in ops:
        if op["op"] != "add":
            continue
        new = op["rule"]
        removed = {o["rule_id"] for o in ops if o["op"] == "remove"}
        hits = [h for h in rules.find_conflicts(new, active_rules, data) if h not in removed]
        if not hits:
            continue
        by_id = {r.get("id"): r for r in active_rules}
        olds = [by_id[h] for h in hits if h in by_id]
        lines = [f"{o['id']} ({o.get('description') or o.get('label')})" for o in olds]
        clash_products: set = set()
        warehouses: set = set()
        for o in olds:
            if new["type"] in ("stock_min", "stock_max_on_arrival"):
                for p, w in _clash_keys(new, o, data):
                    clash_products.add(p)
                    warehouses.add(w)
        others = [o for o in ops if o is not op]
        replace = {"label": f"replace {', '.join(hits)} with the new rule",
                   "ops": [{"op": "remove", "rule_id": h} for h in hits] + others + [op]}
        options = [replace]
        keys = set()
        for o in olds:
            if new["type"] in ("stock_min", "stock_max_on_arrival"):
                keys |= _clash_keys(new, o, data)
        parts = _split(new, keys, data) if keys else []
        narrowed = parts or None
        if parts and not any(rules.find_conflicts(r, active_rules, data) for r in parts):
            options.append({"label": f"keep {', '.join(hits)} and apply the new rule only where it doesn't clash",
                            "ops": others + [{"op": "add", "rule": r} for r in parts]})
        else:
            narrowed = None
        where = ""
        if clash_products:
            names = [data["products"][p]["name"] for p in sorted(clash_products)]
            wh = [data["warehouses"][w]["name"] for w in sorted(warehouses)]
            where = (f" They contradict each other for {len(names)} product(s) ({', '.join(names[:6])}"
                     f"{', …' if len(names) > 6 else ''}) in {' and '.join(wh)}.")
        text = (f"Your new rule ({new['description']}) contradicts the active rule {'; '.join(lines)}: no plan "
                f"can meet both.{where} Should I replace {', '.join(hits)} with the new rule"
                + (", or keep it and apply the new rule only where it doesn't clash?" if narrowed else "?"))
        mention = list(hits) + ([data["warehouses"][w]["name"] for w in sorted(warehouses)] if warehouses else [])
        cause = {"kind": "conflict", "rules": hits, "products": sorted(clash_products), "mention": mention,
                 "evidence": "; ".join(lines)}
        pending = {"options": options, "literal_ops": ops}
        return text, cause, pending
    return None


_BOUND_PARAMS = ("days", "units", "max_units", "min_units", "max_share", "value")


def binding_notes(ops: list[dict], active_rules: list[dict]) -> list[str]:
    """D7: same type on overlapping products -> both stay; say which one binds."""
    notes = []
    for op in ops:
        if op["op"] != "add" or op["rule"]["type"] not in ("stock_min", "stock_max_on_arrival", "line_max",
                                                            "line_min", "lost_sales_max"):
            continue
        new = op["rule"]
        for old in active_rules:
            if old.get("type") != new["type"] or not _overlap(new, old):
                continue
            key = next((k for k in _BOUND_PARAMS if k in new["params"] and k in (old.get("params") or {})), None)
            if key is None:
                continue
            a, b = new["params"][key], old["params"][key]
            lower_bound = new["type"] in ("stock_min", "line_min")
            stricter = "new" if (a > b) == lower_bound and a != b else "old"
            if a == b:
                continue
            value = a if stricter == "new" else b
            notes.append(f"{old['id']} ({old.get('description')}) stays active too; where both apply, the stricter "
                         f"{value} {key.replace('_', ' ')} binds.")
    return notes


def _overlap(a: dict, b: dict) -> bool:
    sa, sb = a.get("scope") or {}, b.get("scope") or {}
    for key in ("products", "suppliers", "warehouses", "weeks"):
        x, y = sa.get(key), sb.get(key)
        if x is not None and y is not None and not set(x) & set(y):
            return False
    return True
