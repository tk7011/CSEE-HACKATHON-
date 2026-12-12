"""Translator: a rule that fits no rule type directly, expressed with the existing building blocks (Taha, 16:36:
"if we detect a new rule that is logically valid but doesn't match an existing rule type we drop it, which is not
fine; we can give an agent this task").

The solver can only enforce the 11 rule types (code written before the test; no code changes during it). Most "new"
rules are those blocks in other words:
    "Buy Coconut Chips only from Mekoralis"          -> no order lines of Coconut Chips to its OTHER suppliers
    "stock on delivery at most 5% of its shelf life" -> at most 54 days on arrival (5% x 1,080 days)
One focused call gets the rule, the building blocks (the main instructions) and the data facts it may need
(written by code), and answers rows in the normal extraction form, or "cannot" with the reason.

What code checks (the agent only reads):
- every derived number ("54") is recomputed by code from the data fact the agent names (factor x fact); a fact that
  is 0 or missing -> data_gap naming it (never guess); products with different facts -> one rule per group, by code
- names the agent adds that the planner didn't write (the other suppliers) must be real suppliers of the products
- everything else as for any row: quote in the input, stated numbers in the quote, names in the data, validation
"""

from __future__ import annotations

import copy
import json
import math

from .deps import llm, rules
from .schema import EXTRACTION_SCHEMA

FACTS = ("shelf_life_days", "price", "lead_time_weeks", "min_order_quantity", "order_cost")

_ROW = copy.deepcopy(EXTRACTION_SCHEMA["schema"]["properties"]["rows"]["items"])
_DERIVED = {
    "type": "object", "additionalProperties": False,
    "required": ["row", "field", "factor", "fact", "product", "supplier"],
    "properties": {
        "row": {"type": "integer"},                       # index in rows
        "field": {"type": "string"},                      # e.g. "params.days"
        "factor": {"type": "number"},                     # e.g. 0.05 for 5%
        "fact": {"type": "string", "enum": list(FACTS)},
        "product": {"type": ["string", "null"]},          # whose fact (null: each product of the row)
        "supplier": {"type": ["string", "null"]},
    },
}
TRANSLATE_SCHEMA = {
    "name": "rule_translation",
    "strict": True,
    "schema": {
        "type": "object", "additionalProperties": False,
        "required": ["result", "how", "rows", "derived"],
        "properties": {
            "result": {"type": "string", "enum": ["rules", "cannot"]},
            "how": {"type": "string"},
            "rows": {"type": "array", "items": _ROW},
            "derived": {"type": "array", "items": _DERIVED},
        },
    },
}

TASK = """A planner's rule below did not fit one rule type directly. Express it with the rule types above, as rows of
the normal table, if the planner's meaning can be expressed exactly; else answer result "cannot" and say why in
"how". Ideas that often work: "only from X" = a line_max with max_units 0 on the product's OTHER suppliers (write their
names in supplier_names); a limit "as a share of" a data value (shelf life, price) = the rule type with the computed
number. A number you compute from a data fact goes in its field AND in "derived" (field path like "params.days",
factor, which fact, whose fact; product null = each product of that row). Code recomputes it from the data.
Quote the planner's words exactly. Use only names from the lists. "how": one sentence a planner understands.

Data facts:
{facts}

Rule(s):
{quotes}"""


def facts_text(data: dict) -> str:
    """The data facts a translation may need, written by code (products with category, shelf life, suppliers and
    their lane values; suppliers with country and order cost; retailers with their warehouse)."""
    lines = []
    for pid, p in sorted(data["products"].items()):
        lanes = [f"{data['suppliers'][s]['name']} (price {l.get('price')}, lead time {l.get('lead_time_weeks')}, "
                 f"min order {l.get('min_order_quantity')})" for (s, q), l in sorted(data["lanes"].items()) if q == pid]
        lines.append(f"- {p['name']}: {p.get('category')}, shelf life {p.get('shelf_life_days')} days; "
                     f"suppliers: {'; '.join(lanes) or 'none'}")
    for sid, s in sorted(data["suppliers"].items()):
        lines.append(f"- supplier {s['name']}: country {s.get('country')}, order cost {s.get('order_cost')}")
    for r in (rules.load_names().get("retailers") or {}).values():
        wh = data["warehouses"].get(r.get("warehouse"), {}).get("name")
        lines.append(f"- retailer {r['name']}: supplied from {wh}")
    return "\n".join(lines)


def translate(system: str, quotes: list[str], data: dict, deadline_s: float, call=llm.chat_json) -> dict:
    """One call for the rules that fit no type: {"result", "how", "rows", "derived"}. Raises llm.LLMError if unusable."""
    messages = [{"role": "system", "content": system},
                {"role": "user", "content": TASK.format(facts=facts_text(data),
                                                        quotes="\n".join(f"- \"{q}\"" for q in quotes))}]
    result = call(messages, schema=TRANSLATE_SCHEMA, deadline_s=deadline_s)
    out = result.data if hasattr(result, "data") else result
    if not isinstance(out, dict) or out.get("result") not in ("rules", "cannot") or not isinstance(out.get("rows"), list):
        raise llm.LLMError("bad_output", "no usable translation")
    if out["result"] == "rules" and not out["rows"]:
        raise llm.LLMError("bad_output", "translation without rows")
    return out


class _Unclear(Exception):
    """The fact depends on a supplier the translation didn't name (lanes differ)."""


def _fact(data: dict, fact: str, product: int | None, supplier: int | None):
    if fact == "shelf_life_days":
        return data["products"][product].get("shelf_life_days")
    if fact == "order_cost":
        if supplier is None:
            raise _Unclear("order cost without a supplier")
        return data["suppliers"][supplier].get("order_cost")
    if supplier is None:                # every lane of the product must give the same value, else it's unclear
        values = {(l or {}).get(fact) for (s, p), l in data["lanes"].items() if p == product}
        if len(values) != 1:
            raise _Unclear(f"{fact} differs between the suppliers of the product")
        return values.pop()
    return (data["lanes"].get((supplier, product)) or {}).get(fact)


def _id(kind: str, name: str | None) -> int | None:
    if not name:
        return None
    hits = rules.resolve_name(name, (kind,))
    return hits[0]["id"] if hits and len({h["id"] for h in hits}) == 1 else None


def _set(row: dict, path: str, value) -> bool:
    head, _, key = path.partition(".")
    if head not in ("params",) or not key:
        return False
    row.setdefault("params", {})[key] = value
    return True


def apply_derived(rows: list[dict], derived: list[dict], data: dict) -> tuple[list[dict], list[str], list[dict]]:
    """Recompute every derived number from the data. Returns (rows, problems, gap items).
    A fact that is 0 or missing -> a gap item (data_gap). Products of one row with different facts -> the row is
    split, one row per fact value (product_names), each with its own computed number. A derived field code can't
    place, or a product/supplier it can't find -> a problem (the translation is not used)."""
    rows = copy.deepcopy(rows)
    problems, gaps, extra = [], [], []
    for d in derived:
        i = d.get("row")
        if not isinstance(i, int) or not 0 <= i < len(rows):
            problems.append(f"derived row {i} does not exist")
            continue
        row, fact, factor = rows[i], d.get("fact"), d.get("factor")
        sup = _id("supplier", d.get("supplier"))
        if d.get("product"):
            products = [_id("product", d["product"])]
        else:
            ids, bad = rules.resolve_selector(row.get("selector") or {}, data) if row.get("selector") else ({}, [])
            products = ids.get("products") or (sorted(data["products"]) if not bad else [])
        if None in products or not products or not isinstance(factor, (int, float)):
            problems.append(f"derived {d.get('field')}: product or factor not found")
            continue
        groups: dict = {}
        unclear = False
        for p in products:
            try:
                v = _fact(data, fact, p, sup)
            except (_Unclear, KeyError):
                unclear = True
                break
            if v in (None, 0, 0.0):
                entity = "product" if fact == "shelf_life_days" else ("supplier" if fact == "order_cost" else "lane")
                ident = p if entity == "product" else (sup if entity == "supplier" else [sup, p])
                name = (data["products"][p]["name"] if entity == "product" else data["suppliers"][sup]["name"]
                        if entity == "supplier" else f"{data['suppliers'][sup]['name']} → {data['products'][p]['name']}")
                gaps.append({"entity": entity, "id": ident, "name": name, "field": fact, "value": v,
                             "why": f"{fact.replace('_', ' ')} is {v!r}", "products": [p]})
                continue
            groups.setdefault(v, []).append(p)
        if unclear:
            problems.append(f"derived {d.get('field')}: the {fact} depends on which supplier")
            continue
        if gaps:
            continue
        values = sorted(groups)
        for n, v in enumerate(values):
            computed = factor * v
            if d.get("field", "").endswith(("days", "units", "max_units", "min_units")):
                is_max = "max" in str(row.get("type")) or "max" in d.get("field", "") or row.get("type") == "line_max"
                computed = math.floor(computed + 1e-9) if is_max else math.ceil(computed - 1e-9)
            target = row if n == 0 else copy.deepcopy(row)
            if len(values) > 1:
                sel = dict(target.get("selector") or {})
                for k in rules.SELECTOR_PRODUCT_KEYS:
                    sel.pop(k, None)
                sel["product_names"] = [data["products"][p]["name"] for p in groups[v]]
                target["selector"] = sel
                target["_code_names"] = ["product_names"]       # made by code from the data, not said
            if not _set(target, d.get("field", ""), computed):
                problems.append(f"derived field {d.get('field')} can't be set")
                break
            target.setdefault("_derived", []).append(d["field"])
            if n:
                extra.append(target)
    return rows + extra, problems, gaps


def suppliers_fit(row: dict, data: dict) -> list[str]:
    """Names the translator added: every supplier named must supply at least one product of the row."""
    sel = row.get("selector") or {}
    names = sel.get("supplier_names") or []
    if not names:
        return []
    ids, _ = rules.resolve_selector({k: v for k, v in sel.items() if k in rules.SELECTOR_PRODUCT_KEYS}, data) \
        if any(k in sel for k in rules.SELECTOR_PRODUCT_KEYS) else ({"products": sorted(data["products"])}, [])
    products = set(ids.get("products") or [])
    problems = []
    for n in names:
        sid = _id("supplier", n)
        if sid is None or not any((sid, p) in data["lanes"] for p in products):
            problems.append(f"supplier '{n}' does not supply these products")
    return problems
