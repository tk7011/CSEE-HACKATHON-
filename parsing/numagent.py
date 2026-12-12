"""Numbers written in words: a second reading of the numbers a quote states (Taha, 18:17: "an agent that
understands numbers", no word lists).

Our number check reads digits literally ("500", "1.5k", "90,000"). When the model's number is not found that way
("one and a half thousand", "a dozen", "half of the 800"), this small call lists the numbers the quote states, each
with the exact words it comes from. Code keeps a number only if its words are really in the quote, and accepts the
model's value only if this second reading gives the same value. Two independent readings agreeing is the evidence.
"""

from __future__ import annotations

from .deps import llm

NUM_SCHEMA = {
    "name": "stated_numbers",
    "strict": True,
    "schema": {
        "type": "object", "additionalProperties": False,
        "required": ["numbers"],
        "properties": {"numbers": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["words", "value"],
            "properties": {"words": {"type": "string"}, "value": {"type": "number"}},
        }}},
    },
}

SYSTEM = """List every number the planner's words state, including numbers written in words ("one and a half
thousand" = 1500, "a dozen" = 12, "a quarter" = 25 when it means a percentage of 100, "three weeks" = 3) and simple
arithmetic the words state directly ("half of 800" = 400, "two pallets of 300" = 600). For each: words = the exact
words it comes from, copied character for character; value = the number. Don't invent numbers that aren't said."""


def stated_numbers(quote: str, deadline_s: float, call=llm.chat_json) -> list[float]:
    """The values the quote states, by a second reading; only those whose words are really in the quote."""
    model = (llm.MODELS.get("fallbacks") or [None])[0]
    result = call([{"role": "system", "content": SYSTEM}, {"role": "user", "content": quote}],
                  schema=NUM_SCHEMA, model=model, deadline_s=deadline_s)
    out = result.data if hasattr(result, "data") else result
    if not isinstance(out, dict) or not isinstance(out.get("numbers"), list):
        raise llm.LLMError("bad_output", "no usable numbers")
    low = " ".join(quote.lower().split())
    values = []
    for n in out["numbers"]:
        words = " ".join(str(n.get("words") or "").lower().split())
        if words and words in low and isinstance(n.get("value"), (int, float)):
            values.append(float(n["value"]))
    return values
