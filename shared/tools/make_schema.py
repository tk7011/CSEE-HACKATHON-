"""Writes the formal JSON Schemas of the contract (CONTRACT.md v0.6) into shared/schema/.

    python shared/tools/make_schema.py

Three files, one source (this script), so they never drift apart:

- shared/schema/rule.schema.json          one rule (full validation: id ranges, week 1-13, ...)
- shared/schema/parse_result.schema.json  what parse() returns (full validation)
- shared/schema/openai/rules_<type>.json  one small strict schema per rule type (two-step fallback, see below)
- shared/schema/parse_result.openai.json  the same shape for OpenAI Structured Outputs (strict mode):
                                           every property required (optional ones are nullable), no
                                           additionalProperties, anyOf only below the root, and without
                                           the range keywords (minimum, maximum, minItems), so the model
                                           API never refuses the schema. rules.normalize_rule() turns the
                                           model's nulls back into the stored form, and the full schema +
                                           rules.validate_rule() check the meaning.

Edit here, re-run, then run shared/tools/validate_conversations.py.
"""
import copy
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "schema")

N = ["null"]


def obj(props: dict, desc: str | None = None) -> dict:
    """Strict-mode object: all properties required, nothing else allowed."""
    o = {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}
    if desc:
        o["description"] = desc
    return o


def nullable(schema: dict) -> dict:
    s = copy.deepcopy(schema)
    if "type" in s:
        s["type"] = [s["type"], "null"] if isinstance(s["type"], str) else s["type"] + N
        if "enum" in s:
            s["enum"] = s["enum"] + [None]
        return s
    return {"anyOf": [s, {"type": "null"}]}


INT = {"type": "integer"}
NUM = {"type": "number"}
STR = {"type": "string"}
WEEK = {"type": "integer", "minimum": 1, "maximum": 13}
WEEKS = {"type": "array", "items": WEEK, "minItems": 1}
SUPPLIER = {"type": "integer", "minimum": 1, "maximum": 6}
PRODUCT = {"type": "integer", "minimum": 1, "maximum": 30}
WAREHOUSE = {"type": "integer", "minimum": 1, "maximum": 2}
RETAILER = {"type": "integer", "minimum": 1, "maximum": 5}
MEASURE = {"type": "string", "enum": ["quantity", "spend", "orders"]}


def ids(item):
    return nullable({"type": "array", "items": item, "minItems": 1})


NAMES = nullable({"type": "array", "items": STR, "minItems": 1})
# v0.6 (Taha's proposal): how the planner chose the ids, in names. Display, audit and re-resolving only; the ids
# stay what is planned with, and rules.validate_rule (with data) checks that the selector gives exactly those ids.
SELECTOR_PRODUCT_PROPS = {
    "category": {**NAMES, "description": "Category names as in the data, e.g. ['Drinks'] (fills scope.products)"},
    "product_names": {**NAMES, "description": "Product names as in the data, e.g. ['Olive Oil 500 ml']"},
    "product_name_contains": {**NAMES, "description": "Words in the product name, e.g. ['coconut'] for 'coconut products'"},
    "product_supplier_country": {**NAMES, "description": "Products with at least one supplier in one of these countries"},
}
SELECTOR = nullable(obj({
    **SELECTOR_PRODUCT_PROPS,
    "supplier_names": {**NAMES, "description": "Supplier names as in the data (fills scope.suppliers)"},
    "supplier_country": {**NAMES, "description": "Suppliers in one of these countries (fills scope.suppliers)"},
    "warehouse_names": {**NAMES, "description": "Warehouse names, e.g. ['Hamburg'] (fills scope.warehouses)"},
    "exclude": nullable(obj(SELECTOR_PRODUCT_PROPS, "Products to leave out, e.g. {'category': ['Drinks']} for 'drinks do not count'")),
}, "Optional: the planner's own grouping behind the id lists. A list = any of; keys combine with AND. "
   "null keys say nothing. The id lists stay the only thing that is planned with."))
SEL_REF = {"$ref": "#/$defs/selector"}

SCOPE = obj({
    "suppliers": ids(SUPPLIER), "products": ids(PRODUCT), "warehouses": ids(WAREHOUSE), "weeks": ids(WEEK),
    "selector": SEL_REF,
}, "null = all. Lists are ids; filters combine with AND. Weeks are order weeks (stock weeks for stock rules).")

# v0.5: product-level rule types have no supplier filter (rules.py ignored it, so "safety stock for Lotavana's
# products" silently meant every product). The key stays (strict mode needs every key) but must be null.
SCOPE_PRODUCTS = obj({
    "suppliers": {"type": "null", "description": "Always null for this rule type: list the products instead"},
    "products": ids(PRODUCT), "warehouses": ids(WAREHOUSE), "weeks": ids(WEEK), "selector": SEL_REF,
}, "null = all. Lists are ids; filters combine with AND. Weeks are stock weeks.")
NO_SUPPLIER_SCOPE = ("stock_min", "stock_max_on_arrival", "lost_sales_max", "stock_value_max")
SCOPE_NONE = obj({k: {"type": "null"} for k in ("suppliers", "products", "warehouses", "weeks", "selector")},
                 "cost_max is about the whole plan: all null.")

SOURCE = nullable(obj({
    "kind": {"type": "string", "enum": ["planner", "document", "suggestion_log", "supplier_reply", "news", "data_fix"]},
    "text": nullable(STR),
    "file": nullable(STR),
    "quote": nullable({"type": "string", "description": "The sentence(s) of the message or file the rule comes from"}),
    "evidence": nullable(obj({
        "rows_for": nullable(INT), "rows_against": nullable(INT), "note": nullable(STR),
    }, "Bonus A: how many log rows support / contradict a mined rule")),
}, "Where the rule came from. Display and audit only; never changes the plan."))

PARAMS = {
    "stock_min": obj({
        "days": nullable({"type": "number", "minimum": 0}), "units": nullable({"type": "integer", "minimum": 0}),
        "cover_weeks": nullable({"type": "integer", "minimum": 1}),
        "at": nullable({"type": "string", "enum": ["end", "start"]}),
    }, "Exactly one of days / units / cover_weeks."),
    "stock_max_on_arrival": obj({
        "days": nullable({"type": "number", "minimum": 0}), "units": nullable({"type": "integer", "minimum": 0}),
    }, "Exactly one of days / units."),
    "line_max": obj({
        "max_units": {"type": "integer", "minimum": 0},
        "unless_days_below": nullable({"type": "number", "minimum": 0}),
        "week_basis": nullable({"type": "string", "enum": ["order", "arrival"]}),
    }),
    "sum_limit": obj({
        "measure": MEASURE, "op": {"type": "string", "enum": ["<=", ">="]}, "value": {"type": "number", "minimum": 0},
        "penalty_per_unit": nullable({"type": "number", "minimum": 0}),
        "per": nullable({"type": "array", "minItems": 1,
                         "items": {"type": "string", "enum": ["supplier", "product", "warehouse", "week", "month"]}}),
    }),
    "multiple_of": obj({"multiple": {"type": "integer", "minimum": 1}}),
    "order_size_min": obj({"min_units": {"type": "integer", "minimum": 1}}),
    "lost_sales_max": obj({
        "max_units": nullable({"type": "integer", "minimum": 0}),
        "max_share": nullable({"type": "number", "minimum": 0, "maximum": 1}),
    }, "Exactly one of max_units / max_share."),
    "stock_value_max": obj({
        "max_value": {"type": "number", "minimum": 0},
        "unit_value": nullable({"type": "string", "enum": ["lowest_price"]}),
    }),
    "surcharge": obj({
        "measure": MEASURE, "amount": {"type": "number", "exclusiveMinimum": 0},
        "above": nullable({"type": "number", "minimum": 0}),
    }),
    "cost_max": obj({"max_cost": {"type": "number", "exclusiveMinimum": 0}}, "v0.5: total cost of the whole plan in euros."),
    "data_change": obj({"changes": obj({
        "price": nullable({"type": "array", "items": obj({
            "supplier": SUPPLIER, "product": PRODUCT, "price": {"type": "number", "minimum": 0}, "weeks": nullable(WEEKS)})}),
        "lead_time": nullable({"type": "array", "items": obj({
            "supplier": SUPPLIER, "product": nullable(PRODUCT), "lead_time_weeks": {"type": "integer", "minimum": 0}})}),
        "min_order_quantity": nullable({"type": "array", "items": obj({
            "supplier": SUPPLIER, "product": nullable(PRODUCT), "min_order_quantity": {"type": "integer", "minimum": 0}})}),
        "capacity": nullable({"type": "array", "items": obj({
            "warehouse": WAREHOUSE, "week": WEEK, "capacity": {"type": "integer", "minimum": 0}})}),
        "demand": nullable({"type": "array", "items": obj({
            "product": PRODUCT, "warehouse": WAREHOUSE, "week": WEEK, "quantity": {"type": "integer", "minimum": 0}})}),
        "lane": nullable({"type": "array", "items": obj({
            "supplier": SUPPLIER, "product": PRODUCT, "price": {"type": "number", "minimum": 0},
            "lead_time_weeks": {"type": "integer", "minimum": 0}, "min_order_quantity": {"type": "integer", "minimum": 0}})}),
        "attribute": nullable({"type": "array", "items": obj({
            "entity": {"type": "string", "enum": ["supplier", "product", "warehouse"]}, "id": INT, "field": STR, "value": STR})}),
        "price_pct": nullable({"type": "array", "items": obj({
            "supplier": SUPPLIER, "product": nullable(PRODUCT), "pct": NUM, "weeks": nullable(WEEKS)})}),
        "demand_pct": nullable({"type": "array", "items": obj({
            "product": PRODUCT, "warehouse": nullable(WAREHOUSE), "retailer": nullable(RETAILER),
            "weeks": nullable(WEEKS), "pct": {"type": "number", "minimum": -100}})}),
        "capacity_pct": nullable({"type": "array", "items": obj({
            "warehouse": WAREHOUSE, "weeks": nullable(WEEKS), "pct": {"type": "number", "minimum": -100}})}),
        "lead_time_delta": nullable({"type": "array", "items": obj({
            "supplier": SUPPLIER, "product": nullable(PRODUCT), "weeks_delta": INT})}),
    }, "Kinds that do not change are null.")}),
}


SCOPE_DEF = {t: "scope_products" if t in NO_SUPPLIER_SCOPE else "scope_none" if t == "cost_max" else "scope" for t in PARAMS}


def rule_branch(t: str) -> dict:
    return obj({
        "id": nullable({"type": "string", "pattern": "^[A-Z]+[0-9]+$",
                        "description": "Given by the rule store on approval (R1, R2, ...); null in a new rule"}),
        "type": {"type": "string", "enum": [t]},
        "label": nullable({"type": "string", "description": "Short name for the planner, e.g. 'Castorella closure weeks 6-8'"}),
        "description": {"type": "string", "description": "One plain sentence with names, not ids"},
        "scope": {"$ref": "#/$defs/" + SCOPE_DEF[t]},
        "params": PARAMS[t],
        "source": {"$ref": "#/$defs/source"},
    })


DEFS = {"selector": SELECTOR, "scope": SCOPE, "scope_products": SCOPE_PRODUCTS, "scope_none": SCOPE_NONE, "source": SOURCE, **{f"rule_{t}": rule_branch(t) for t in PARAMS}}
RULE = {"anyOf": [{"$ref": f"#/$defs/rule_{t}"} for t in PARAMS]}

OPS = {"type": "array", "items": {"anyOf": [
    obj({"op": {"type": "string", "enum": ["add"]}, "rule": {"$ref": "#/$defs/rule"}}),
    obj({"op": {"type": "string", "enum": ["remove"]}, "rule_id": {"type": "string", "pattern": "^[A-Z]+[0-9]+$"}}),
]}}

PARSE_RESULT = obj({
    "type": {"type": "string", "enum": ["proposal", "question", "data_gap", "decline"]},
    "text": {"type": "string", "description": "For the planner. In question/data_gap/decline it names the cause."},
    "ops": OPS,
    "cause": nullable(obj({
        "kind": {"type": "string", "enum": ["conflict", "ambiguous", "missing_value", "wrong_value", "impossible",
                                            "unsupported", "out_of_horizon", "withdrawn", "document_vs_data"]},
        "rules": nullable({"type": "array", "items": STR}),
        "suppliers": nullable({"type": "array", "items": SUPPLIER}),
        "products": nullable({"type": "array", "items": PRODUCT}),
        "field": nullable(STR),
        "mention": {"type": "array", "items": STR,
                    "description": "Names and values the text must contain, spelled as in the data"},
    })),
    "pending": nullable(obj({
        "original_text": STR,
        "files": nullable({"type": "array", "items": STR}),
        "question": STR,
        "options": nullable({"type": "array", "items": obj({"label": STR, "ops": OPS})}),
        "literal_ops": nullable(OPS),
        "draft_ops": nullable(OPS),
        "missing": nullable({"type": "array", "items": obj({
            "entity": {"type": "string", "enum": ["supplier", "product", "lane", "warehouse"]},
            "id": {"type": "array", "items": INT, "description": "[id], or [supplier, product] for a lane"},
            "field": STR})}),
        "questions_asked": INT,
    })),
})

RANGE_KEYS = ("minimum", "maximum", "exclusiveMinimum", "minItems", "pattern")


def strip_ranges(s):
    if isinstance(s, dict):
        return {k: strip_ranges(v) for k, v in s.items() if k not in RANGE_KEYS}
    if isinstance(s, list):
        return [strip_ranges(x) for x in s]
    return s


def main():
    os.makedirs(OUT, exist_ok=True)
    rule_doc = {"$schema": "https://json-schema.org/draft/2020-12/schema", "title": "Rule (CONTRACT.md v0.6)",
                "$defs": DEFS, **RULE}
    pr_doc = {"$schema": "https://json-schema.org/draft/2020-12/schema", "title": "ParseResult (CONTRACT.md v0.6)",
              "$defs": {**DEFS, "rule": RULE}, **PARSE_RESULT}
    openai_doc = {"name": "parse_result", "strict": True,
                  "schema": strip_ranges({"$defs": {**DEFS, "rule": RULE}, **PARSE_RESULT})}
    files = [("rule.schema.json", rule_doc), ("parse_result.schema.json", pr_doc), ("parse_result.openai.json", openai_doc)]
    # Fallback for model APIs with the older strict-mode limits (100 properties, 5 levels of nesting): ask in
    # two steps, first which rule types (plain enum), then the rules of one type with that type's small schema.
    for t in PARAMS:
        files.append((f"openai/rules_{t}.json", {"name": f"rules_{t}", "strict": True, "schema": strip_ranges(
            {"$defs": {SCOPE_DEF[t]: DEFS[SCOPE_DEF[t]], "selector": SELECTOR, "source": SOURCE}, **obj({"rules": {"type": "array", "items": rule_branch(t)}})})}))
    os.makedirs(os.path.join(OUT, "openai"), exist_ok=True)
    for name, doc in files:
        with open(os.path.join(OUT, name), "w") as f:
            json.dump(doc, f, indent=1)
            f.write("\n")
        print("wrote", os.path.join("shared", "schema", name))


if __name__ == "__main__":
    main()
