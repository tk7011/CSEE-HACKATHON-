"""Replace or add? When a new rule is of the same kind as an active rule and covers some of the same products,
suppliers or warehouses, a small focused call decides what the planner wants (Taha, 16:55: no word matching):
    replace   "Castorella is closed in weeks 6 to 8 instead"    -> remove R1, add the new rule
    both      "no orders from Castorella in weeks 9 and 10 either" -> add next to R1
    unclear   the planner's words leave it open                  -> question naming R1
The model reads the planner's sentence and both rules' plain descriptions; code only applies the answer. If the call
fails, we ask (a question costs at most this rule; a wrong replace or a duplicate rule costs -0.5).
"""

from __future__ import annotations

from .deps import llm

RELATION_SCHEMA = {
    "name": "rule_relation",
    "strict": True,
    "schema": {
        "type": "object", "additionalProperties": False,
        "required": ["decision", "because"],
        "properties": {
            "decision": {"type": "string", "enum": ["replace", "both", "unclear"]},
            "because": {"type": "string"},
        },
    },
}

SYSTEM = """A supply planner already has an active rule, and now writes a message with a new rule of the same kind.
Decide what the planner wants:
- "replace": the new rule takes the place of the active one (the old one no longer holds: a correction, a moved
  date, a new value for the same thing)
- "both": the new rule comes in addition; the active one still holds
- "unclear": the message truly leaves it open
because: the planner's words that decide it, copied exactly from the message (for "replace" these must be words
that say the old rule no longer holds or is changed; a new rule that merely contradicts the old one is "unclear")."""


def relation(message: str, new_description: str, old: dict, deadline_s: float, call=llm.chat_json,
             same_scope: bool = True) -> dict:
    """{"decision": replace|both|unclear, "because": str}. Raises llm.LLMError if unusable."""
    model = (llm.MODELS.get("fallbacks") or [None])[0]
    scope = ("The two rules cover the same products, suppliers and warehouses." if same_scope else
             "The new rule covers only PART of what the active rule covers (other weeks, warehouses or products): "
             "answer replace only if the planner says the active rule no longer holds.")
    user = (f"Active rule {old.get('id')}: {old.get('description') or old.get('label')}\n"
            f"New rule as we read it: {new_description}\n{scope}\n"
            f"The planner's message: {message}")
    result = call([{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
                  schema=RELATION_SCHEMA, model=model, deadline_s=deadline_s)
    out = result.data if hasattr(result, "data") else result
    if not isinstance(out, dict) or out.get("decision") not in ("replace", "both", "unclear"):
        raise llm.LLMError("bad_output", "no usable decision")
    return out
