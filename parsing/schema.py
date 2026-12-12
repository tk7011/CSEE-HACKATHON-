"""The extraction table: what the LLM fills for one planner message (design §5.2).

The LLM writes names as the planner said them (never ids), numbers and dates as stated (null when not stated),
the exact quote for every rule, and what it found unclear. Code does everything else: ids, weeks, checks, the
answer type. OpenAI strict mode: every key is required, unused ones are null.

Built from rules.SELECTOR_KEYS and rules.PARAM_KEYS, so the table follows the contract when it changes.
"""

from __future__ import annotations

from .deps import rules

ROW_TYPES = sorted(t for t in rules.RULE_TYPES if t != "data_change") + ["unsupported"]
INTENTS = ["new_rules", "remove", "replace", "undo", "answer", "withdraw", "not_a_rule"]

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


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def _selector() -> dict:
    exclude = {"anyOf": [_obj({k: _NAMES for k in rules.SELECTOR_PRODUCT_KEYS}), {"type": "null"}]}
    props = {k: (exclude if k == "exclude" else _NAMES) for k in rules.SELECTOR_KEYS}
    return _obj(props)


_WHEN = _obj({
    "mode": {"type": "string", "enum": ["all", "during", "only_in"]},  # only_in: ordering allowed ONLY in these weeks
    "weeks": {"type": ["array", "null"], "items": {"type": "integer"}},
    "from_week": _INT,
    "to_week": _INT,
    "every_n_weeks": _INT,
    "start_week": _INT,
    "months": _NAMES,          # month names as said ("January"); code applies the README month rule
    "from_date": _STR,         # YYYY-MM-DD as stated; code turns dates into weeks
    "to_date": _STR,
})

_ROW = _obj({
    "type": {"type": "string", "enum": ROW_TYPES},
    "selector": _selector(),
    "when": _WHEN,
    "params": _obj({k: _PARAM_SHAPES.get(k, _NUM) for k in PARAM_NAMES}),
    "quote": {"type": "string"},
    "source": {"type": "string"},   # "message" or the attached file's name
    "unclear": {"type": "array", "items": _obj({"what": {"type": "string"}, "reading_a": {"type": "string"},
                                                  "reading_b": {"type": "string"}})},
})

EXTRACTION_SCHEMA = {
    "name": "rule_extraction",
    "strict": True,
    "schema": _obj({
        "intent": {"type": "string", "enum": INTENTS},
        "rows": {"type": "array", "items": _ROW},
        "targets": {"type": "array", "items": {"type": "string"}},  # active rules meant by "the old rule" (slice 4)
    }),
}
