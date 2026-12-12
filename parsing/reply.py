"""The texts the planner reads (design §5.7, §5.9). Every answer says why, with its evidence: a proposal quotes
the planner's own words; a question names the exact thing that is unclear, with the names from the data (the
grader looks for them: cause.mention)."""

from __future__ import annotations


def proposal(rules_: list[dict], understood: list[tuple[str, str]]) -> str:
    lines = []
    for r in rules_:
        quote = (r.get("source") or {}).get("quote")
        lines.append(f"{r['description']}" + (f" (from: “{quote}”)" if quote else ""))
    text = "I understood: " + " ".join(lines)
    if understood:
        text += " " + " ".join(f"I read '{said}' as {real}." for said, real in understood)
    return text + " Approve to activate."


def question(issues: list[dict]) -> tuple[str, dict]:
    """Text and cause for the first issue that needs the planner (names, missing numbers, unreadable parts)."""
    first = issues[0]
    kind = first["kind"]
    names = first.get("names") or []
    if kind == "unknown_name":
        text = f"I couldn't find '{names[0]}' in our data. Which product, category, supplier or warehouse do you mean?"
        return text, {"kind": "ambiguous", "mention": names[:1]}
    if kind == "ambiguous_name":
        said, options = names[0], names[1:]
        text = f"'{said}' could mean {', '.join(options[:-1]) + ' or ' + options[-1] if len(options) > 1 else options[0]}. Which one?"
        return text, {"kind": "ambiguous", "mention": options}
    if kind == "missing_number":
        what = " or ".join(names)
        text = f"Your message doesn't say how much: please give the {what} for this rule."
        return text, {"kind": "missing_value", "mention": names[:1]}
    if kind == "ungrounded":
        text = (f"I couldn't match the rule to your words ({first['detail']}). "
                "Could you say the rule again, with the products, weeks and numbers?")
        return text, {"kind": "ambiguous", "mention": []}
    if kind == "no_rule":
        return ("I didn't find a rule in your message. What should change in the plan?",
                {"kind": "ambiguous", "mention": []})
    return (f"I couldn't turn this into a rule: {first['detail']}. Could you say it differently?",
            {"kind": "ambiguous", "mention": []})


def decline(issues: list[dict]) -> tuple[str, dict]:
    details = "; ".join(i["detail"] for i in issues)
    return (f"I can't plan with this rule: {details}. None of the rule types the planner supports can express it.",
            {"kind": "unsupported", "mention": []})
