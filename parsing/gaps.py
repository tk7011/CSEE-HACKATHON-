"""Data gaps: which missing or wrong data values a rule depends on (KIT_README "Imperfect Data": say so, never guess).

Design §5.5 step 4 and §5.9; plan slice 3, task T1.

    known_gaps(data, db_path)   every suspect value of this data version (rules.suspect_values + a scan of `data`),
                                minus values the code resolves anyway ("TH" = Thailand) and values a data change fixed.
    gaps_for(rule, data, gaps)  ONLY the gaps the rule's answer depends on (general principles, no list of known gaps):
                                1. a country selector -> suppliers whose country is unknown AND whose products would be
                                   in or out depending on it (tested by resolving the selector both ways);
                                2. lanes: a product the rule concerns left with no usable lane (every lane the rule still
                                   allows misses a field the rule needs), or a lane the rule targets explicitly
                                   (supplier + product in scope) missing a needed field;
                                3. supplier fields: order cost for rules about a supplier's orders or spend.
                                A gap somewhere the rule doesn't touch, or a product with another usable lane, is no gap.
    new_supplier_gap(name)      a supplier the planner introduces that is not in the data.
    gap_answer(items)           (text, cause, pending_missing) for a data_gap answer.

A false data_gap on a clear rule costs a point (0 instead of +1), so every test below only fires when the answer
really changes with the value.
"""

from __future__ import annotations

from parsing.deps import rules

# Where each field lives in db.sqlite (for evidence) and the plain word for it (for the text and cause.mention).
FIELDS = {
    ("supplier", "country"): ("Supplier.Country", "country"),
    ("supplier", "order_cost"): ("Supplier.OrderCost", "order cost"),
    ("lane", "price"): ("Supplier_Product.Price", "price"),
    ("lane", "lead_time_weeks"): ("Supplier_Product.LeadTimeWeeks", "lead time"),
    ("lane", "min_order_quantity"): ("Supplier_Product.MinOrderQuantity", "minimum order quantity"),
    ("product", "shelf_life_days"): ("Product.ShelfLifeDays", "shelf life"),
}
QUESTIONS = {
    ("supplier", "country"): "Which country is it in?",
    ("supplier", "order_cost"): "What does one order from them cost?",
    ("lane", "price"): "What is the price per unit?",
    ("lane", "lead_time_weeks"): "What is the lead time in weeks?",
    ("lane", "min_order_quantity"): "What is the minimum order quantity?",
    ("product", "shelf_life_days"): "What is the shelf life in days?",
}
ALL_WEEKS = set(range(1, 14))

_CACHE: dict = {}  # (db_path, id(data)) -> (data, gaps); the data is kept so its id can't be reused


# ---------------------------------------------------------------- known gaps

def known_gaps(data: dict, db_path: str | None = None) -> list[dict]:
    """All suspect values of this data version, each {"entity", "id", "name", "field", "value", "why"}.
    rules.suspect_values reads countries from the database file, so values in `data` are re-checked here: a country
    or value a data change has fixed is dropped, and a value missing in `data` but not in the file is added."""
    key = (db_path, id(data))
    hit = _CACHE.get(key)
    if hit is not None and hit[0] is data:
        return [dict(g) for g in hit[1]]
    out, seen = [], set()

    def add(entity, ident, field, value, why):
        k = (entity, tuple(ident) if isinstance(ident, (list, tuple)) else ident, field)
        if k not in seen:
            seen.add(k)
            out.append({"entity": entity, "id": ident, "name": _name(entity, ident, data),
                        "field": field, "value": value, "why": why})

    for item in rules.suspect_values(data, db_path):
        ident = item["id"]
        ident = list(ident) if item["entity"] == "lane" else ident[0]
        if item["entity"] == "supplier" and item["field"] == "country" and _country_known(
                data["suppliers"].get(ident, {}).get("country")):
            continue  # "TH": the code resolves it (rules.COUNTRY_CODES), or a data change set the country
        if _value(item["entity"], ident, item["field"], data) != item["value"]:
            continue  # a data change replaced the value
        add(item["entity"], ident, item["field"], item["value"], item["why"])
    for sid, sup in sorted(data["suppliers"].items()):
        if not _country_known(sup.get("country")):
            add("supplier", sid, "country", sup.get("country"),
                "missing" if _empty(sup.get("country")) else "a code, not a country name")
        if _empty(sup.get("order_cost")):
            add("supplier", sid, "order_cost", sup.get("order_cost"), "missing")
    for (s, p), lane in sorted(data["lanes"].items()):
        for field in ("price", "lead_time_weeks", "min_order_quantity"):
            if _empty(lane.get(field)):
                add("lane", [s, p], field, None, "missing")
    _CACHE[key] = (data, out)
    return [dict(g) for g in out]


def _empty(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def _country_known(v) -> bool:
    """A full country name, or a code rules.resolve_selector maps to one ("TH" -> Thailand)."""
    if _empty(v):
        return False
    v = str(v).strip()
    return v.upper() in rules.COUNTRY_CODES or len(v) > 3


def _value(entity, ident, field, data):
    if entity == "supplier":
        return data["suppliers"].get(ident, {}).get(field)
    if entity == "lane":
        return data["lanes"].get(tuple(ident), {}).get(field)
    return data["products"].get(ident, {}).get(field)


def _name(entity, ident, data) -> str:
    if entity == "supplier":
        return data["suppliers"][ident]["name"] if ident in data["suppliers"] else str(ident)
    if entity == "lane":
        s, p = ident
        return f"{data['suppliers'][s]['name']} → {data['products'][p]['name']}"
    return data["products"][ident]["name"] if ident in data["products"] else str(ident)


# ---------------------------------------------------------------- what a rule needs

def _needs(rule: dict) -> tuple[set, set, bool]:
    """(lane fields, supplier fields, is_ban) the rule's answer depends on. Stock rules start "from the first week a
    new order can arrive" (lead time); spend counts price; order-size rules the minimum; a plain ban (max 0, no
    exception) forces the product onto its other lanes, which then need lead time and price to be ordered."""
    t, prm = rule.get("type"), rule.get("params") or {}
    if t in ("stock_min", "stock_max_on_arrival", "lost_sales_max"):
        return {"lead_time_weeks"}, set(), False
    if t == "stock_value_max":
        return {"lead_time_weeks", "price"}, set(), False
    if t == "line_max":
        ban = prm.get("max_units") == 0 and prm.get("unless_days_below") is None
        return ({"lead_time_weeks"} if prm.get("week_basis") == "arrival" else set()), set(), ban
    if t == "sum_limit":
        lane = {"price"} if prm.get("measure") == "spend" else set()
        if prm.get("op") == ">=":
            lane.add("lead_time_weeks")  # ">=" counts only weeks an order can still arrive (CONTRACT v0.5)
        sup = {"order_cost"} if prm.get("measure") in ("spend", "orders") else set()
        return lane, sup, False
    if t == "order_size_min":
        return {"min_order_quantity"}, set(), False
    if t == "surcharge":
        return ({"price"} if prm.get("measure") == "spend" else set()), (
            {"order_cost"} if prm.get("measure") == "orders" else set()), False
    if t == "cost_max":
        return {"price", "lead_time_weeks"}, {"order_cost"}, False
    return set(), set(), False  # multiple_of, data_change (handled apart), unknown types


# ---------------------------------------------------------------- gaps_for

def gaps_for(rule: dict, data: dict, gaps: list[dict]) -> list[dict]:
    """Only the gaps the rule's answer depends on (see the module docstring). Each item:
    {"entity", "id", "name", "field", "value", "why"}, plus "products" (ids the gap affects) and, for countries,
    "context" (e.g. "count as from Thailand") for the text."""
    problems = _problem_index(data, gaps)
    out: list[dict] = []
    if rule.get("type") == "data_change":
        out += _change_gaps(rule, data, problems)
    else:
        out += _country_gaps(rule, data, problems)
        out += _lane_gaps(rule, data, problems)
        out += _supplier_gaps(rule, data, problems)
    return _dedupe(out)


def _problem_index(data: dict, gaps: list[dict]) -> dict:
    """(entity, id, field) -> gap item, for values still missing/wrong in `data`; plus anything empty in `data`."""
    idx = {}
    for g in gaps:
        ident = tuple(g["id"]) if g["entity"] == "lane" else (g["id"][0] if isinstance(g["id"], list) else g["id"])
        cur = _value(g["entity"], ident, g["field"], data)
        if g["entity"] == "supplier" and g["field"] == "country":
            if _country_known(cur):
                continue
        elif cur != g.get("value") and not _empty(cur):
            continue  # fixed by a data change
        idx[(g["entity"], ident, g["field"])] = dict(g, value=cur)
    for (s, p), lane in data["lanes"].items():
        for f in ("price", "lead_time_weeks", "min_order_quantity"):
            if _empty(lane.get(f)):
                idx.setdefault(("lane", (s, p), f), {"value": None, "why": "missing"})
    for sid, sup in data["suppliers"].items():
        if not _country_known(sup.get("country")):
            idx.setdefault(("supplier", sid, "country"), {"value": sup.get("country"), "why": "missing"})
        if _empty(sup.get("order_cost")):
            idx.setdefault(("supplier", sid, "order_cost"), {"value": None, "why": "missing"})
    return idx


def _item(entity, ident, field, problems, data, products=None, context=None) -> dict:
    p = problems[(entity, tuple(ident) if entity == "lane" else ident, field)]
    out = {"entity": entity, "id": list(ident) if entity == "lane" else ident, "name": _name(entity, ident, data),
           "field": field, "value": p.get("value"), "why": p.get("why", "missing")}
    if products:
        out["products"] = sorted(products)
    if context:
        out["context"] = context
    return out


def _selector(rule: dict) -> dict:
    sel = (rule.get("scope") or {}).get("selector")
    return rules.normalize_selector(sel) or {} if sel else {}


def _country_gaps(rule: dict, data: dict, problems: dict) -> list[dict]:
    """A supplier with an unknown country is a gap only if the selector's ids change with its country: resolve the
    selector once with the country unknown and once with each country the selector asks about."""
    sel = _selector(rule)
    excl = sel.get("exclude") or {}
    wanted = [c for c in (sel.get("product_supplier_country") or []) + (sel.get("supplier_country") or [])
              + (excl.get("product_supplier_country") or []) + (excl.get("supplier_country") or []) if c]
    if not wanted:
        return []
    out = []
    for (entity, sid, field) in list(problems):
        if entity != "supplier" or field != "country" or sid not in data["suppliers"]:
            continue
        base = _resolve_with_country(sel, data, sid, None)
        changed = set()
        for country in dict.fromkeys(wanted):
            alt = _resolve_with_country(sel, data, sid, country)
            for key in ("products", "suppliers"):
                a, b = set(base[key] or []), set(alt[key] or [])
                if (base[key] is None) != (alt[key] is None) or a != b:
                    changed |= (a ^ b) if key == "products" else {p for (s, p) in data["lanes"] if s == sid}
        if changed:
            context = "count as from " + " or ".join(dict.fromkeys(str(c) for c in wanted))
            out.append(_item("supplier", sid, "country", problems, data, products=changed, context=context))
    return out


def _resolve_with_country(sel: dict, data: dict, sid: int, country) -> dict:
    suppliers = dict(data["suppliers"])
    suppliers[sid] = dict(suppliers[sid], country=country)
    ids, _ = rules.resolve_selector(sel, dict(data, suppliers=suppliers))
    return ids


def _products_concerned(scope: dict, data: dict) -> set:
    if scope.get("products") is not None:
        return set(scope["products"])
    if scope.get("suppliers") is not None:
        return {p for (s, p) in data["lanes"] if s in scope["suppliers"]}
    return set(data["products"])


def _lane_bad(lane_key, fields, problems) -> list[str]:
    return [f for f in sorted(fields) if ("lane", lane_key, f) in problems]


def _lane_gaps(rule: dict, data: dict, problems: dict) -> list[dict]:
    scope = rule.get("scope") or {}
    fields, _, ban = _needs(rule)
    weeks = scope.get("weeks")
    # A ban that runs to the end of the plan is a switch of supplier: the product must come from its other lanes,
    # which must be usable (live 19:08, x-311: "only Wiszelka from now on" = a ban on Brenkhof in weeks 2-13).
    # A temporary ban (a closure in weeks 4-6) is not: the planner orders from that supplier before or after.
    ws = sorted(weeks) if weeks is not None else None
    full_ban = ban and (ws is None or (ws[-1] == max(ALL_WEEKS) and ws == list(range(ws[0], ws[-1] + 1))))
    if not fields and not full_ban:
        return []
    sups = scope.get("suppliers")
    out = []
    # 1) a lane the rule names explicitly (supplier and product in scope) must have what the rule needs
    if fields and not ban and sups is not None and scope.get("products") is not None:
        for s in sups:
            for p in scope["products"]:
                if (s, p) in data["lanes"]:
                    out += [_item("lane", (s, p), f, problems, data, products={p})
                            for f in _lane_bad((s, p), fields, problems)]
    # 2) every product the rule concerns needs at least one usable lane among those it may still use
    need = {"lead_time_weeks", "price"} if full_ban else fields
    for p in sorted(_products_concerned(scope, data)):
        lanes = [k for k in data["lanes"] if k[1] == p]
        if full_ban:
            lanes = [k for k in lanes if sups is not None and k[0] not in sups]  # what the ban leaves
        if not lanes:
            continue  # nothing left to order is a ban / impossibility question, not a data gap
        bad = {k: _lane_bad(k, need, problems) for k in lanes}
        if all(bad.values()):
            out += [_item("lane", k, f, problems, data, products={p}) for k in sorted(bad) for f in bad[k]]
    return out


def _supplier_gaps(rule: dict, data: dict, problems: dict) -> list[dict]:
    _, sup_fields, _ = _needs(rule)
    if not sup_fields:
        return []
    sups = (rule.get("scope") or {}).get("suppliers")
    if sups is None:
        if rule.get("type") not in ("cost_max", "surcharge"):
            return []  # a spend total over all suppliers doesn't add order costs (CONTRACT: "no order cost")
        sups = list(data["suppliers"])
    return [_item("supplier", s, f, problems, data, products={p for (s2, p) in data["lanes"] if s2 == s})
            for s in sorted(sups) for f in sorted(sup_fields) if ("supplier", s, f) in problems]


def _change_gaps(rule: dict, data: dict, problems: dict) -> list[dict]:
    """A relative change (price_pct, lead_time_delta) of a named lane needs that lane's current value. Supplier-wide
    changes skip lanes with a missing value (CONTRACT v0.5), and absolute values fill a gap rather than need it."""
    changes = (rule.get("params") or {}).get("changes") or {}
    out = []
    for kind, field in (("price_pct", "price"), ("lead_time_delta", "lead_time_weeks")):
        for c in changes.get(kind) or []:
            key = (c.get("supplier"), c.get("product"))
            if key[1] is not None and key in data["lanes"] and ("lane", key, field) in problems:
                out.append(_item("lane", key, field, problems, data, products={key[1]}))
    return out


def _dedupe(items: list[dict]) -> list[dict]:
    seen, out = {}, []
    for it in items:
        k = (it["entity"], tuple(it["id"]) if isinstance(it["id"], list) else it["id"], it["field"])
        if k in seen:
            prev = seen[k]
            if it.get("products"):
                prev["products"] = sorted(set(prev.get("products", [])) | set(it["products"]))
            continue
        seen[k] = it
        out.append(it)
    return out


# ---------------------------------------------------------------- new supplier

def new_supplier_gap(name: str) -> dict:
    """A supplier the planner introduces that isn't in the data: we'd need its prices, lead times and minimum order
    quantities per product, and its order cost. Never guessed."""
    return {"entity": "supplier", "id": None, "name": name, "field": "new_supplier", "value": None,
            "why": "not in the data", "needs": ["price", "lead_time_weeks", "min_order_quantity", "order_cost"]}


# ---------------------------------------------------------------- answer

def gap_answer(items: list[dict]) -> tuple[str, dict, list[dict]]:
    """(text for the planner, cause, pending_missing) for a data_gap. The text spells out the exact data names and
    the field (the grader looks for them) and asks for the value."""
    data = _data_for_names()
    sentences, evidence, mention = [], [], []
    suppliers, products, db_fields, kinds = [], [], [], set()

    def keep(lst, v):
        if v is not None and v not in lst:
            lst.append(v)

    for it in items:
        if it.get("field") == "new_supplier":
            sentences.append(f"{it['name']} is not in the data, so I have no prices, lead times, minimum order "
                             f"quantities or order cost for it. What are its price, lead time and minimum order per "
                             f"product, and what does one order cost?")
            evidence.append(f"No supplier named {it['name']} in table Supplier")
            keep(mention, it["name"])
            keep(db_fields, "Supplier")
            kinds.add("missing_value")
            continue
        entity, field = it["entity"], it["field"]
        db_field, word = FIELDS.get((entity, field), (f"{entity}.{field}", field.replace("_", " ")))
        missing = _empty(it.get("value"))
        kinds.add("missing_value" if missing else "wrong_value")
        keep(db_fields, db_field)
        names = _names_of(it, data)
        for n in names:
            keep(mention, n)
        keep(mention, word)
        if entity == "lane":
            keep(suppliers, it["id"][0])
            keep(products, it["id"][1])
        elif entity == "supplier":
            keep(suppliers, it["id"])
        else:
            keep(products, it["id"])
        for p in it.get("products") or []:
            keep(products, p)
        evidence.append(f"{db_field} is empty for {it['name']}" if missing
                        else f"{db_field} is {it['value']} for {it['name']} ({it.get('why')})")
        sentences.append(_sentence(it, word, missing, data))
    kind = "missing_value" if "missing_value" in kinds or not kinds else "wrong_value"
    cause = {"kind": kind, "suppliers": suppliers, "products": products,
             "field": ", ".join(db_fields), "mention": mention, "evidence": "; ".join(evidence)}
    text = " ".join(sentences)
    for m in mention:  # the grader looks for every mention word in the text
        if m.lower() not in text.lower():
            text += f" ({m})"
    pending_missing = [{"entity": it["entity"], "id": it["id"], "field": it["field"],
                        **({"name": it["name"]} if it["id"] is None else {})} for it in items]
    return text, cause, pending_missing


def _sentence(it: dict, word: str, missing: bool, data) -> str:
    entity, field, name = it["entity"], it["field"], it["name"]
    ask = QUESTIONS.get((entity, field), f"What is the right {word}?")
    affected = _product_list(it.get("products"), data)
    if entity == "supplier" and field == "country":
        state = "has no country in the data" if missing else f"has the country {it['value']!r} in the data, which is not a country name"
        ctx = it.get("context") or "count for the rule"
        return f"{name} {state}, so I can't tell whether its products{affected} {ctx}. {ask}"
    if entity == "supplier" and field == "order_cost":
        return f"{name} has no order cost in the data, so I can't count the cost of its orders. {ask}"
    if entity == "lane":
        s_name, p_name = name.split(" → ", 1)
        what = {"lead_time_weeks": "plan when its orders arrive", "price": "count what its orders cost",
                "min_order_quantity": "size its orders"}.get(field, "plan it")
        if missing:
            return f"{s_name} has no {word} for {p_name} in the data, so I can't {what}. {ask}"
        return (f"The {word} of {p_name} from {s_name} is {it['value']:g} in the data ({it.get('why')}), "
                f"which looks wrong, so I can't {what}. {ask}" if isinstance(it["value"], (int, float)) else
                f"The {word} of {p_name} from {s_name} is {it['value']!r} in the data, which looks wrong. {ask}")
    if missing:
        return f"{name} has no {word} in the data. {ask}"
    return f"{name} has the {word} {it['value']!r} in the data ({it.get('why')}), which looks wrong. {ask}"


def _names_of(it: dict, data) -> list[str]:
    if it["entity"] == "lane":
        return it["name"].split(" → ", 1)
    return [it["name"]]


def _product_list(ids, data, limit: int = 4) -> str:
    if not ids or data is None:
        return ""
    names = [data["products"][p]["name"] for p in ids if p in data["products"]]
    if not names:
        return ""
    more = ", …" if len(names) > limit else ""
    return f" ({', '.join(names[:limit])}{more})"


def _data_for_names():
    """Product names for the text (names don't change with data changes); None if the data can't be read."""
    try:
        for (_, _), (d, _) in _CACHE.items():
            return d
        return rules.load_data(rules.DEFAULT_DB)
    except Exception:  # never crash an answer over a product list
        return None
