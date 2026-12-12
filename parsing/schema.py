"""The extraction table: what the LLM fills for one planner message (design §5.2).

The LLM writes names as the planner said them (never ids), numbers and dates as stated (null when not stated),
the exact quote for every rule, and what it found unclear. Code does everything else: ids, weeks, checks, the
answer type. OpenAI strict mode: every key is required, unused ones are null.

Built from rules.SELECTOR_KEYS and rules.PARAM_KEYS, so the table follows the contract when it changes.
"""

from __future__ import annotations

from .deps import rules

ROW_TYPES = sorted(t for t in rules.RULE_TYPES) + ["unsupported"]     # incl. data_change (a value the planner gives)
CHANGE_KINDS = ["attribute", "price", "lead_time", "min_order_quantity", "capacity", "demand", "lane",
                "price_pct", "demand_pct", "capacity_pct", "lead_time_delta"]
CHANGE_DIRECTIONS = ["up", "down", "remaining"]    # for _pct / _delta kinds: how the stated number is meant
REPLY_KINDS = ["none", "as_written", "option", "value", "changed", "unrelated"]
INTENTS = ["rules", "undo", "answer", "withdraw", "not_a_rule"]

_NUM = {"type": ["number", "null"]}
_INT = {"type": ["integer", "null"]}
_STR = {"type": ["string", "null"]}
_NAMES = {"type": ["array", "null"], "items": {"type": "string"}}


def _enum(values: list) -> dict:
    return {"type": ["string", "null"], "enum": list(values) + [None]}


# Values each param may take. Anything not listed is a number.
_PARAM_SHAPES = {
    "at": _enum(["end", "start"]),
    "week_basis": _enum(["order", "arrival"]),
    "measure": _enum(["quantity", "spend", "orders"]),
    "op": _enum(["<=", ">="]),
    "per": {"type": ["array", "null"], "items": {"type": "string", "enum": ["supplier", "product", "warehouse", "week", "month"]}},
    "unit_value": _enum(["lowest_price"]),
}

PARAM_NAMES = sorted({k for t, keys in rules.PARAM_KEYS.items() if t != "data_change" for k in keys})
# (data_change's own param "changes" is filled by code from the row's `changes` list)


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def _selector() -> dict:
    exclude = {"anyOf": [_obj({k: _NAMES for k in rules.SELECTOR_PRODUCT_KEYS}), {"type": "null"}]}
    props = {k: (exclude if k == "exclude" else _NAMES) for k in rules.SELECTOR_KEYS}
    return _obj(props)


_WHEN = _obj({
    "mode": {"type": "string", "enum": ["all", "during", "only_in"]},  # only_in: ordering allowed ONLY in these weeks
    "weeks": {"type": ["array", "null"], "items": {"type": "integer"}},
    "from_week": _INT,         # "from week 8 (on)", "starting week 3": week 8..13
    "to_week": _INT,           # "weeks 2 to 4": the last week of a range the planner states
    "before_week": _INT,       # "before week 5": weeks 1..4   (code computes; the planner's number goes here)
    "until_week": _INT,        # "until / up to / through week 5": weeks 1..5
    "after_week": _INT,        # "after week 5": weeks 6..13
    "first_n_weeks": _INT,     # "the first 3 weeks": 1..3
    "last_n_weeks": _INT,      # "the last 3 weeks": 11..13; "the final week": 1
    "every_n_weeks": _INT,
    "start_week": _INT,
    "months": _NAMES,          # month names as said ("January"); code applies the README month rule
    "from_date": _STR,         # YYYY-MM-DD as stated; code turns dates into weeks
    "to_date": _STR,
})

ACTIONS = ["add", "replace", "remove"]

# One value the planner gives or corrects (data_change rows): names as said, code finds the ids.
_CHANGE = _obj({
    "kind": {"type": "string", "enum": CHANGE_KINDS},
    "supplier": _STR,          # supplier name (attribute of a supplier, or the supplier of a lane)
    "product": _STR,           # product name (attribute of a product, or the product of a lane)
    "warehouse": _STR,         # capacity / demand: warehouse name (null = both for demand)
    "retailer": _STR,          # demand / demand_pct of one retailer's customers (code knows its warehouse)
    "field": _STR,             # attribute only: "country", "category", ...
    "value": {"type": ["string", "number", "null"]},   # the number (or text) exactly as stated
    "change": {"type": ["string", "null"], "enum": CHANGE_DIRECTIONS + [None]},
    "weeks": {"type": ["array", "null"], "items": {"type": "integer"}},   # null = all weeks
    "price": {"type": ["number", "null"]},               # lane only
    "lead_time_weeks": {"type": ["number", "null"]},     # lane only
    "min_order_quantity": {"type": ["number", "null"]},  # lane only
})

_ROW = _obj({
    "action": {"type": "string", "enum": ACTIONS},   # add a new rule; replace an active rule; remove an active rule
    "target": _STR,                                  # the active rule's id for replace/remove ("R1"), else null
    "type": {"type": "string", "enum": ROW_TYPES},
    "selector": _selector(),
    "when": _WHEN,
    "params": _obj({k: _PARAM_SHAPES.get(k, _NUM) for k in PARAM_NAMES}),
    "changes": {"type": ["array", "null"], "items": _CHANGE},   # data_change rows only, else null
    # A group the data has no name for ("suppliers outside the EU", "toiletries"): the group agent decides members.
    "group": {"anyOf": [_obj({"of": {"type": "string", "enum": ["suppliers", "products"]},
                              "said": {"type": "string"}}), {"type": "null"}]},
    "quote": {"type": "string"},
    "source": {"type": "string"},   # "message", "original message" (in a reply to our question) or a file name
    "unclear": {"type": "array", "items": _obj({"what": {"type": "string"}, "reading_a": {"type": "string"},
                                                  "reading_b": {"type": "string"}})},
})

EXTRACTION_SCHEMA = {
    "name": "rule_extraction",
    "strict": True,
    "schema": _obj({
        "intent": {"type": "string", "enum": INTENTS},
        "rows": {"type": "array", "items": _ROW},
        "targets": {"type": "array", "items": {"type": "string"}},  # all active rule ids the message refers to
        # intent "undo": the change number whose state to go back to (null = undo only the last change)
        "back_to": {"type": ["integer", "null"]},
        # Only when we asked a question: what kind of reply this is (CONTRACT §3 follow-up order).
        "reply": _obj({"kind": {"type": "string", "enum": REPLY_KINDS}, "option": _INT}),
    }),
}
