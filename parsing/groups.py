"""Groups the data doesn't name: "suppliers outside the EU", "our Asian suppliers", "toiletries", "chips"
(Taha, 16:50: no region tables, no word lists; an agent that understands the group).

One focused call gets the group as the planner said it and every supplier (with its country) or every product (with
its category); it answers for each one: in / out / can't tell, with the reason. Code checks:
- every supplier/product of the data got an answer (none invented, none skipped)
- "can't tell" because a data value is missing (a supplier without a country) -> data_gap naming it (never guess)
- "can't tell" with the value present -> a question naming the supplier/product and the group
- nobody in the group -> a question ("no supplier in the data is ...")
The members become supplier_names / product_names of the rule (made by code from the data, so the name check
doesn't ask for them in the message).
"""

from __future__ import annotations

from .deps import llm

GROUP_SCHEMA = {
    "name": "group_members",
    "strict": True,
    "schema": {
        "type": "object", "additionalProperties": False,
        "required": ["members"],
        "properties": {"members": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["name", "member", "because"],
            "properties": {
                "name": {"type": "string"},
                "member": {"type": "string", "enum": ["in", "out", "cant_tell"]},
                "because": {"type": "string"},
            }}}},
    },
}

SYSTEM = """A supply planner names a group of {what}: "{said}". For EACH {one} below, decide whether it belongs to
that group: "in", "out", or "cant_tell" only when the information given is missing or not enough. Use general
knowledge (countries, regions, what a product is). Country codes like "DE" or "TH" are countries. because: one short
reason ("Thailand is not in the EU", "no country given"). Answer every {one} exactly once, with its name as listed."""


def _entities(of: str, data: dict) -> list[tuple[int, str, str]]:
    if of == "suppliers":
        return [(i, s["name"], f"country: {s.get('country') if s.get('country') not in (None, '') else 'not given'}")
                for i, s in sorted(data["suppliers"].items())]
    return [(i, p["name"], f"category: {p.get('category')}") for i, p in sorted(data["products"].items())]


def judge_group(said: str, of: str, data: dict, deadline_s: float, call=llm.chat_json) -> dict:
    """{"in": [ids], "out": [ids], "cant_tell": [(id, because)]}. Raises llm.LLMError if the answer is unusable
    (not every one answered, or names that aren't in the data)."""
    of = "suppliers" if of == "suppliers" else "products"
    items = _entities(of, data)
    model = (llm.MODELS.get("fallbacks") or [None])[0]
    system = SYSTEM.format(what=of, said=said, one=of[:-1])
    user = "\n".join(f"- {name} ({info})" for _, name, info in items)
    result = call([{"role": "system", "content": system}, {"role": "user", "content": user}],
                  schema=GROUP_SCHEMA, model=model, deadline_s=deadline_s)
    answer = result.data if hasattr(result, "data") else result
    by_name = {name.lower(): i for i, name, _ in items}
    out = {"in": [], "out": [], "cant_tell": []}
    seen = set()
    for m in (answer or {}).get("members", []) if isinstance(answer, dict) else []:
        i = by_name.get(str(m.get("name", "")).strip().lower())
        if i is None or i in seen or m.get("member") not in out:
            continue
        seen.add(i)
        out[m["member"]].append((i, m.get("because") or "") if m["member"] == "cant_tell" else i)
    if seen != set(by_name.values()):
        raise llm.LLMError("bad_output", "the group answer doesn't cover every one")
    return out


def gap_items(of: str, cant_tell: list[tuple[int, str]], data: dict, said: str) -> tuple[list[dict], list[dict]]:
    """Split "can't tell" into data gaps (a missing value) and questions (the value is there, still unclear)."""
    gaps, unclear = [], []
    for i, because in cant_tell:
        if of == "suppliers":
            country = data["suppliers"][i].get("country")
            if country in (None, ""):
                gaps.append({"entity": "supplier", "id": i, "name": data["suppliers"][i]["name"], "field": "country",
                             "value": country, "why": "no country", "context": f"count as {said}",
                             "products": sorted(p for (s, p) in data["lanes"] if s == i)})
                continue
            unclear.append({"name": data["suppliers"][i]["name"], "because": because})
        else:
            unclear.append({"name": data["products"][i]["name"], "because": because})
    return gaps, unclear
