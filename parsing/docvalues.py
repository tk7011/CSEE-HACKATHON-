"""A value in an attached document that differs from our data (CONTRACT §3 "Document versus data", Taha 18:17).

A supplier's price list, a notice or an email states a price, a lead time, a minimum order, a capacity or a demand.
Code compares it with our data:
    same value                                   -> no change (nothing to approve)
    different, the planner asks to use the file  -> proposal; the text names the old and the new value
    different, the file only mentions it         -> question naming both values; the clear rules wait in draft_ops
Whether the planner's message asks to use the document is decided by a small focused model call (no word
matching): "Wiszelka sent their new prices. Please plan with them." -> use; "Here are the meeting notes, apply the
Siamelle decision." while the notes mention a new price in passing -> not asked.
"""

from __future__ import annotations

from .deps import llm

DOC_SCHEMA = {
    "name": "document_values",
    "strict": True,
    "schema": {
        "type": "object", "additionalProperties": False,
        "required": ["decision", "because"],
        "properties": {
            "decision": {"type": "string", "enum": ["use", "not_asked", "unclear"]},
            "because": {"type": "string"},
        },
    },
}

SYSTEM = """A supply planner attached a document. It states some values that differ from our planning data (listed
below). Decide from the planner's MESSAGE whether they ask us to plan with the document's values:
- "use": the message asks to apply / plan with / update to the document's values (or to everything in the document)
- "not_asked": the message asks for something else in the document, and these values are only mentioned there
- "unclear": the message leaves it open
because: the planner's words that decide it, copied exactly (or "" for unclear)."""

_FIELDS = {"price": "price", "lead_time": "lead_time_weeks", "min_order_quantity": "min_order_quantity"}


def differences(rule: dict, data: dict) -> tuple[dict, list[str]]:
    """(the rule's changes without the values our data already has, a sentence per remaining value naming the old
    and the new value). Only absolute values are compared; relative ones (+8%) always change something."""
    kept: dict = {}
    said: list[str] = []
    for kind, items in (rule.get("params", {}).get("changes") or {}).items():
        for it in items:
            old = _old_value(kind, it, data)
            new = _new_value(kind, it)
            if old is not None and new is not None and _same(old, new):
                continue
            kept.setdefault(kind, []).append(it)
            said.append(_sentence(kind, it, old, new, data))
    return kept, said


def _old_value(kind: str, it: dict, data: dict):
    if kind in _FIELDS and it.get("supplier") is not None and it.get("product") is not None:
        return (data["lanes"].get((it["supplier"], it["product"])) or {}).get(_FIELDS[kind])
    if kind == "capacity":
        from .deps import rules
        wh = data["warehouses"].get(it.get("warehouse"))
        return rules.checker.capacity_in_week(wh, it.get("week")) if wh else None
    if kind == "demand":
        return data["demand"].get((it.get("product"), it.get("warehouse"), it.get("week")))
    if kind == "attribute":
        return (data.get(it.get("entity", "") + "s") or {}).get(it.get("id"), {}).get(it.get("field"))
    return None


def _new_value(kind: str, it: dict):
    key = {"price": "price", "lead_time": "lead_time_weeks", "min_order_quantity": "min_order_quantity",
           "capacity": "capacity", "demand": "quantity", "attribute": "value"}.get(kind)
    return it.get(key) if key else None


def _same(a, b) -> bool:
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return str(a).strip().lower() == str(b).strip().lower()


def _sentence(kind: str, it: dict, old, new, data: dict) -> str:
    sup = data["suppliers"].get(it.get("supplier"), {}).get("name")
    prod = data["products"].get(it.get("product"), {}).get("name")
    wh = data["warehouses"].get(it.get("warehouse"), {}).get("name")
    what = {"price": f"the price of {prod} from {sup}", "lead_time": f"the lead time of {prod} from {sup}",
            "min_order_quantity": f"the minimum order of {prod} from {sup}",
            "capacity": f"the capacity of {wh} in week {it.get('week')}",
            "demand": f"the forecast of {prod} in {wh} in week {it.get('week')}"}.get(kind, kind.replace("_", " "))
    if old is None or new is None:
        return f"{what} changes"
    return f"{what}: {old:g} in our data, {new:g} in the document" if isinstance(old, (int, float)) and \
        isinstance(new, (int, float)) else f"{what}: {old} in our data, {new} in the document"


def asks_to_use(message: str, file_names: list[str], sentences: list[str], deadline_s: float,
                call=llm.chat_json) -> dict:
    """{"decision": use|not_asked|unclear, "because"}. Raises llm.LLMError if unusable."""
    model = (llm.MODELS.get("fallbacks") or [None])[0]
    user = (f"The planner's message: {message}\nAttached: {', '.join(file_names)}\n"
            "Values in the document that differ from our data:\n- " + "\n- ".join(sentences))
    result = call([{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
                  schema=DOC_SCHEMA, model=model, deadline_s=deadline_s)
    out = result.data if hasattr(result, "data") else result
    if not isinstance(out, dict) or out.get("decision") not in ("use", "not_asked", "unclear"):
        raise llm.LLMError("bad_output", "no usable decision")
    return out
