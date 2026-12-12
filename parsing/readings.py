"""Ambiguity: ask only if the two readings give different plans (design §5.5 step 5, plan slice 3 T3).

The extraction model marks a row `unclear` with two readings in words. Words can't be compared, so one small,
focused model call writes both readings as complete extraction rows; code turns each into a contract rule
(resolve.row_to_rule) and compares what the checker would check (rules.rule_to_checks). Scoring (DECISIONS 04:05,
13:15): a right proposal +1, a wrong plan -0.5, an unneeded question 0. So:
- same checks -> not a real ambiguity: the caller proposes the literal reading, no question;
- different checks -> a question listing both readings WITH the products / suppliers each covers, saved as
  pending.options (a reply "the second one" then needs no new reading) and pending.literal_ops (the reading as
  written, used for "apply it exactly as I wrote it").

Like rowcheck.py the call runs on the smaller model (the first fallback in service/llm.py: MODELS, so no model is
named here). If its answer is not two usable rows, llm.LLMError is raised and the caller asks with the model's own
reading_a / reading_b text.
"""

from __future__ import annotations

import copy
import json

from .deps import llm, rules
from .prompt import _names_block, _rules_block
from .schema import EXTRACTION_SCHEMA, ROW_TYPES

# The row object of the extraction table, reused as is: root(1) -> row(2) -> selector(3) -> exclude(4), within
# OpenAI strict mode's nesting limit. Exactly two rows are expected; code checks the count (minItems/maxItems are
# not relied on in strict mode).
READINGS_SCHEMA = {
    "name": "two_readings",
    "strict": True,
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["readings"],
        "properties": {"readings": {"type": "array",
                                    "items": copy.deepcopy(EXTRACTION_SCHEMA["schema"]["properties"]["rows"]["items"])}},
    },
}

SYSTEM = """A supply planner wrote a rule that can be read in two ways. You get the planner's message, the rule as
it was first read (one row of an extraction table) and what is unclear about it, with the two readings in words.
Write BOTH readings as complete rows of the same table, in "readings": first reading A, then reading B.
- Each row has the same fields as the row you get: same type, quote, source, action and target, numbers exactly as
  the planner stated them (a number the planner did not give stays null), the same "when" unless the doubt is
  about time.
- Change only what the doubt is about, so the two rows differ exactly where the readings differ.
- Names only as listed below (products, categories, suppliers, warehouses). When a reading is a set of products
  that no single selector key expresses (e.g. "products whose suppliers are ALL in Spain"), list those products in
  product_names, using the supplier countries listed below.
- "unclear" is an empty list in both rows.
Never add a rule, a number or a name the message does not support."""

_READING_KEYS = ("type", "selector", "when", "params")


def _ask(message: str, row: dict, active_rules: list[dict], deadline_s: float, call) -> object:
    doubts = "\n".join(f"- {u.get('what')}: reading A = {u.get('reading_a')}; reading B = {u.get('reading_b')}"
                       for u in row.get("unclear") or []) or "- (no detail given)"
    user = "\n\n".join([_rules_block(active_rules), f"Planner's message:\n{message}",
                        "The rule as first read:\n" + json.dumps(row, ensure_ascii=False),
                        "What is unclear:\n" + doubts])
    msgs = [{"role": "system", "content": SYSTEM + "\n\n" + _names_block(rules.load_names())},
            {"role": "user", "content": user}]
    model = (llm.MODELS.get("fallbacks") or [None])[0]
    res = call(msgs, schema=READINGS_SCHEMA, model=model, deadline_s=deadline_s)
    return getattr(res, "data", None)


def _usable(r: object) -> bool:
    return (isinstance(r, dict) and r.get("type") in ROW_TYPES
            and all(isinstance(r.get(k), dict) for k in ("selector", "when", "params")))


def two_readings(message: str, row: dict, active_rules: list[dict], deadline_s: float,
                 call=llm.chat_json) -> tuple[dict, dict]:
    """(row of reading A, row of reading B) for one row with `unclear` items. One call on the smaller model.
    The quote, source, action and target are taken from the original row (the readings differ in meaning, not in
    which words they come from), and `unclear` is emptied. Raises llm.LLMError if the answer isn't two usable rows."""
    data = _ask(message, row, active_rules, deadline_s, call)
    readings = data.get("readings") if isinstance(data, dict) else None
    if not isinstance(readings, list) or len(readings) < 2 or not all(_usable(r) for r in readings[:2]):
        raise llm.LLMError("bad_output", "the two readings are not two usable rows")
    out = []
    for r in readings[:2]:
        r = copy.deepcopy(r)
        for k in ("quote", "source", "action", "target"):
            r[k] = row.get(k, r.get(k))
        r["unclear"] = []
        out.append(r)
    return out[0], out[1]


def _checks_key(rule: dict, data: dict) -> list[str]:
    return sorted(json.dumps(c, sort_keys=True) for c in rules.rule_to_checks(rule, data))


def same_plan(rule_a: dict, rule_b: dict, data: dict) -> bool:
    """True if the checker would check exactly the same things for both readings (then it's no real ambiguity).
    If the checks can't be computed, False: asking costs at most 0, a wrong plan costs 0.5."""
    try:
        return _checks_key(rule_a, data) == _checks_key(rule_b, data)
    except Exception:  # noqa: BLE001  (never crash a call)
        return False


# ---------------------------------------------------------------- describing the readings

_MAX_NAMES = 8
_MAX_LEN = 300


def _join(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _short_list(names: list[str]) -> str:
    if len(names) <= _MAX_NAMES:
        return _join(names)
    return ", ".join(names[:_MAX_NAMES]) + f" and {len(names) - _MAX_NAMES} more"


def _ids(rule: dict, key: str, data: dict) -> list[int]:
    """The ids a rule covers (None in scope = all of them)."""
    ids = (rule.get("scope") or {}).get(key)
    universe = {"products": data["products"], "suppliers": data["suppliers"], "warehouses": data["warehouses"]}[key]
    return sorted(universe) if ids is None else sorted(ids)


def _names(ids: list[int], table: dict) -> list[str]:
    return [table[i]["name"] for i in ids]


def describe_option(rule: dict, data: dict) -> str:
    """The rule's fixed sentence (rules.describe), with the products it covers named (up to 8, then "and N more").
    Kept under ~300 characters."""
    products = _names(_ids(rule, "products", data), data["products"])
    text = rule.get("description") or rules.describe(rule)
    full = f"({_join(products)})"
    if full in text:                                     # describe() already lists them: shorten that list
        text = text.replace(full, f"({_short_list(products)})")
    elif not all(p in text for p in products):           # "each drink" etc.: name the products
        text = text.rstrip(".") + f" (products: {_short_list(products)})."
    return text if len(text) <= _MAX_LEN else text[:_MAX_LEN - 1].rstrip() + "…"


def _weeks_words(weeks: list[int] | None) -> str:
    """'every second week starting in week 2 (weeks 2, 4, 6, ...)' / 'weeks 3 to 5' / 'all weeks' - from the list."""
    from .timeagent import phrase
    if not weeks:
        return "all weeks"
    steps = {b - a for a, b in zip(weeks, weeks[1:])}
    if len(weeks) >= 3 and len(steps) == 1 and steps != {1}:
        n = steps.pop()
        word = {2: "every second week", 3: "every third week"}.get(n, f"every {n}th week")
        return f"{word} starting in week {weeks[0]} ({', '.join(map(str, weeks[:3]))}, ...)"
    return phrase(weeks)


def _first_week(weeks: list[int] | None) -> str | None:
    return f"week {weeks[0]}" if weeks else None


def _differing(rule_a: dict, rule_b: dict, data: dict, key: str) -> list[int]:
    return sorted(set(_ids(rule_a, key, data)) ^ set(_ids(rule_b, key, data)))


def ambiguity_answer(message: str, rule_a: dict, rule_b: dict, data: dict,
                     literal: int = 0) -> tuple[str, dict, dict]:
    """(question text, cause, pending options) for two readings that give different plans. `literal` is the index
    (0 = A, 1 = B) of the reading as written: its ops become pending.literal_ops."""
    readings = [rule_a, rule_b]
    diff_p = _differing(rule_a, rule_b, data, "products")
    diff_s = _differing(rule_a, rule_b, data, "suppliers")
    diff_w = _differing(rule_a, rule_b, data, "warehouses")
    mention = (_names(diff_p, data["products"]) + _names(diff_s, data["suppliers"])
               + _names(diff_w, data["warehouses"]))[:4]

    quote = (rule_a.get("source") or {}).get("quote") or message.strip()
    lines = [f'I can read "{quote}" in two ways, and they give different plans:']
    for i, (label, r) in enumerate(zip("AB", readings)):
        lines.append(f"{label}) {describe_option(r, data)}" + (" (as written)" if i == literal else ""))
    only = []
    for label, mine, other in (("A", rule_a, rule_b), ("B", rule_b, rule_a)):
        names = [n for n in mention
                 if n in _names(sorted(set(_ids(mine, "products", data)) - set(_ids(other, "products", data))), data["products"])
                 + _names(sorted(set(_ids(mine, "suppliers", data)) - set(_ids(other, "suppliers", data))), data["suppliers"])
                 + _names(sorted(set(_ids(mine, "warehouses", data)) - set(_ids(other, "warehouses", data))), data["warehouses"])]
        if names:
            only.append(f"only reading {label} covers {_join(names)}")
    wa, wb = (rule_a.get("scope") or {}).get("weeks"), (rule_b.get("scope") or {}).get("weeks")
    if wa != wb:                        # the weeks differ: say each reading's weeks in plain words, made by code
        only.append(f"reading A applies in {_weeks_words(wa)}, reading B in {_weeks_words(wb)}")
        mention += [w for w in (_first_week(wa), _first_week(wb)) if w]
    if only:
        lines.append("The difference: " + "; ".join(only) + ".")
    lines.append("Which one do you mean, A or B?")

    products = diff_p or sorted(set(_ids(rule_a, "products", data)) | set(_ids(rule_b, "products", data)))
    cause = {"kind": "ambiguous", "products": products, "mention": mention}
    options = [{"label": label, "ops": [{"op": "add", "rule": copy.deepcopy(r)}]} for label, r in zip("AB", readings)]
    pending = {"options": options, "literal_ops": copy.deepcopy(options[literal]["ops"])}
    return "\n".join(lines), cause, pending
