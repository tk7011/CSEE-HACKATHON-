"""Impossible rules (slice 3, task T5; decisions B4, B5 and Iram's D5).

Two answers, both pure code (no model call):

- `impossible_answer`: the new rules together with the active ones can't be met by any plan (e.g. the stock
  minimums need more units than a warehouse holds). -> decline text with the reason and its numbers.
- `lost_sales_answer`: a lost_sales_max limit below the sales every plan loses (before the first week a new order
  can arrive). -> question with the map of the earliest week each product can be delivered, and the options
  "from each product's first possible week" / "from week W for all" (DECISIONS 2026-12-12 13:15, B5).

`earliest_weeks` builds that map: per product, the first arrival week, the supplier of the fastest lane and its
lead time. It agrees with `rules.first_arrival_week` (1 + smallest known lead time).
"""

from __future__ import annotations

import copy

from .deps import rules

MAX_LISTED = 10  # products listed in the lead-time map before "and N more"


# ---------------------------------------------------------------- helpers

def _scope_products(rule: dict, data: dict) -> list[int]:
    ids = (rule.get("scope") or {}).get("products")
    return sorted(data["products"]) if ids is None else list(ids)


def _names_in(text: str, data: dict) -> list[str]:
    """Warehouse and product names (data spelling) that appear in the text: the reply's cause.mention."""
    out = [wh["name"] for _, wh in sorted(data["warehouses"].items()) if wh["name"] in text]
    out += [pr["name"] for _, pr in sorted(data["products"].items()) if pr["name"] in text]
    return out


def _with_changes(data: dict, rule_list: list[dict]) -> dict:
    """rule_to_checks needs the data with the data_change rules applied."""
    if any(r.get("type") == "data_change" for r in rule_list):
        return rules.apply_rule_changes(data, rule_list)
    return data


def _finish(rule: dict) -> dict:
    """Stored form + fixed description and label, as every proposed rule carries them."""
    r = rules.normalize_rule(rule)
    r.pop("id", None)
    r.pop("label", None)
    r["description"] = rules.describe(r)
    r["label"] = rules.label_of(r)
    return r


# ---------------------------------------------------------------- impossible -> decline

def impossible_answer(new_rules: list[dict], active_rules: list[dict], data: dict) -> tuple[str, dict] | None:
    """None if the rules can still be met. Else (decline text, cause).

    Uses rules.impossible_reason(active + new). If the active rules alone are already impossible, the new rules
    are not the cause (the store got there some other way) and declining every later rule would block the
    conversation, so that case gives None too.
    """
    new = [rules.normalize_rule(r) for r in new_rules]
    active = [rules.normalize_rule(r) for r in active_rules]
    every = active + new
    reason = rules.impossible_reason(every, _with_changes(data, every))
    if reason is None:
        return None
    if active and rules.impossible_reason(active, _with_changes(data, active)) is not None:
        return None
    products = sorted({p for r in new if r["type"] != "data_change" for p in _scope_products(r, data)})
    what = " ".join(rules.describe(r) for r in new if r["type"] != "data_change")
    text = (f"I can't add this rule, because no plan can meet it: {reason}"
            + (f" The rule was: {what}" if what else ""))
    cause = {"kind": "impossible", "products": products, "mention": _names_in(text, data), "evidence": reason}
    return text, cause


# ---------------------------------------------------------------- earliest delivery map

def earliest_weeks(data: dict, products: list[int]) -> list[dict]:
    """Per product: the first week a new order can arrive, with the fastest lane's supplier and lead time.
    Ties on lead time go to the lowest supplier id. No lane with a known lead time -> week and supplier None."""
    out = []
    for p in products:
        lanes = sorted((lane["lead_time_weeks"], s) for (s, pp), lane in data["lanes"].items()
                       if pp == p and lane["lead_time_weeks"] is not None)
        if lanes:
            lt, s = lanes[0]
            out.append({"product": p, "name": data["products"][p]["name"], "week": 1 + lt,
                        "supplier": data["suppliers"][s]["name"], "lead_time_weeks": lt})
        else:
            out.append({"product": p, "name": data["products"][p]["name"], "week": None,
                        "supplier": None, "lead_time_weeks": None})
    return out


def _map_line(e: dict) -> str:
    if e["week"] is None:
        return f"{e['name']}: no supplier with a known lead time"
    k = e["lead_time_weeks"]
    return f"{e['name']}: from week {e['week']} ({e['supplier']}, {k}-week lead time)"


# ---------------------------------------------------------------- lost-sales limit below the unavoidable -> question

def _narrowed(rule: dict, products: list[int], weeks: list[int], data: dict) -> dict:
    """The rule on fewer products / weeks. The selector is kept; if the products shrank, its product keys would
    now give other ids than scope.products (validate_rule rejects that), so they become the listed names."""
    r = copy.deepcopy(rules.normalize_rule(rule))
    all_products = _scope_products(rule, data)
    if sorted(products) != sorted(all_products):
        r["scope"]["products"] = sorted(products)
        sel = r["scope"].get("selector")
        if sel:
            sel = {k: v for k, v in sel.items() if k not in rules.SELECTOR_PRODUCT_KEYS and k != "exclude"}
            sel["product_names"] = [data["products"][p]["name"] for p in sorted(products)]
            r["scope"]["selector"] = sel
    r["scope"]["weeks"] = weeks
    return _finish(r)


def lost_sales_answer(rule: dict, data: dict) -> tuple[str, dict, dict] | None:
    """For a lost_sales_max rule whose limit is below rules.min_lost_sales over its scope: (question, cause, pending).
    None if the rule is another type or its limit is reachable."""
    r = rules.normalize_rule(rule)
    if r.get("type") != "lost_sales_max":
        return None
    c = rules.rule_to_checks(r, data)[0]
    lost = rules.min_lost_sales(data, c["products"], c["warehouses"], c["weeks"])
    if lost <= c["value"]:
        return None

    s, prm = r["scope"], r["params"]
    products = _scope_products(r, data)
    weeks = sorted(s["weeks"]) if s["weeks"] is not None else list(data["weeks"])
    emap = earliest_weeks(data, products)

    # Text: the limit, the unavoidable loss, the map, the question.
    what = rules._products_phrase(s["products"], True)
    where = (" in " + " and ".join(data["warehouses"][w]["name"] for w in s["warehouses"])) if s["warehouses"] else ""
    if prm.get("max_units") == 0:
        head = f"No lost sales on {what}{where}"
    elif "max_units" in prm:
        head = f"At most {prm['max_units']:,} units of lost sales on {what}{where}"
    else:
        head = f"Lost sales of at most {prm['max_share'] * 100:g}% of the forecast on {what}{where}"
    head += " isn't possible in the first weeks, because no order can arrive earlier:"
    shown = sorted(emap, key=lambda e: (e["week"] is None, -(e["week"] or 0), e["product"]))
    lines = [_map_line(e) for e in shown[:MAX_LISTED]]
    if len(shown) > MAX_LISTED:
        lines.append(f"and {len(shown) - MAX_LISTED} more")
    evidence = (f"Every plan loses at least {lost:,} units of sales there before those weeks; "
                f"the limit is {c['value']:,} units.")
    question = "Should the limit apply from those weeks?"
    text = head + "\n" + "\n".join("- " + ln for ln in lines) + "\n" + evidence + " " + question

    # Options. Products with no usable lane can't be planned at all, so they are left out of both.
    options = []
    by_week: dict[int, list[int]] = {}
    for e in emap:
        if e["week"] is not None:
            by_week.setdefault(e["week"], []).append(e["product"])
    per_product = []
    for wk, prods in sorted(by_week.items()):
        wks = [w for w in weeks if w >= wk]
        if wks:
            per_product.append({"op": "add", "rule": _narrowed(r, prods, wks, data)})
    # A total limit above 0 split over several rules would loosen it (500 in all -> 500 per group): only a zero
    # limit, a share, or a single group may be split per product (lead decision, slice 3 wiring).
    if per_product and (len(per_product) == 1 or not (r["params"].get("max_units") or 0)):
        options.append({"label": "from each product's first possible week", "ops": per_product})
    if by_week:
        latest = max(by_week)
        wks = [w for w in weeks if w >= latest]
        keep = sorted(p for ps in by_week.values() for p in ps)
        if wks:
            options.append({"label": f"from week {latest} for all (the latest first week)",
                            "ops": [{"op": "add", "rule": _narrowed(r, keep, wks, data)}]})

    cause = {"kind": "impossible", "products": products, "mention": _names_in(text, data),
             "evidence": evidence}
    pending = {"question": question, "options": options, "literal_ops": [{"op": "add", "rule": rule}]}
    return text, cause, pending
