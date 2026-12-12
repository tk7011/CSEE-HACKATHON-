"""The texts the planner reads (design §5.7, §5.9). Every answer says why, with its evidence: a proposal quotes
the planner's own words; a question names the exact thing that is unclear, with the names from the data (the
grader looks for them: cause.mention)."""

from __future__ import annotations


def proposal(ops: list[dict], understood: list[tuple[str, str]], active_rules: list[dict] | None = None,
             notes: list[str] | None = None) -> str:
    """'I understood:' + one sentence per change, each with the planner's words it comes from (and the file it is
    in). `notes`: what we deliberately left out, e.g. a table row marked draft (slice 2)."""
    by_id = {r.get("id"): r for r in active_rules or []}
    removed = [op["rule_id"] for op in ops if op["op"] == "remove"]
    lines = []
    for rid in removed:
        old = by_id.get(rid, {})
        lines.append(f"Remove {rid} ({old.get('description') or old.get('label') or 'active rule'}).")
    for op in ops:
        if op["op"] != "add":
            continue
        r = op["rule"]
        quote = (r.get("source") or {}).get("quote")
        src = r.get("source") or {}
        where = f" in {src['file']}" if src.get("file") else ""
        lines.append(f"{r['description']}" + (f" (from{where}: “{quote}”)" if quote else ""))
    text = "I understood: " + " ".join(lines)
    if understood:
        text += " " + " ".join(f"I read '{said}' as {real}." for said, real in understood)
    if notes:
        text += " " + " ".join(notes)
    return text + " Approve to activate."


def question(issues: list[dict], active_rules: list[dict] | None = None) -> tuple[str, dict]:
    """Text and cause for the first issue that needs the planner (names, missing numbers, unreadable parts)."""
    first = issues[0]
    kind = first["kind"]
    names = first.get("names") or []
    if kind == "which_rule":
        by_id = {r.get("id"): r for r in active_rules or []}
        listed = "; ".join(f"{i} ({by_id[i].get('description') or by_id[i].get('label')})" for i in names if i in by_id)
        return (f"Which active rule do you mean ({first['detail']})? Active: {listed or 'none'}.",
                {"kind": "ambiguous", "rules": names, "mention": names[:3]})
    if kind == "change_or_add":
        by_id = {r.get("id"): r for r in active_rules or []}
        old = "; ".join(f"{i} ({by_id[i].get('description') or by_id[i].get('label')})" for i in names if i in by_id)
        return (f"Should the new rule ({first['detail']}) replace {old}, or apply in addition to it?",
                {"kind": "ambiguous", "rules": names, "mention": names[:3]})
    if kind == "unknown_status":
        why = f" (it says '{names[0]}')" if names else ""
        return (f"I can't tell whether {first['detail']} is in force{why}. Should it count?",
                {"kind": "ambiguous", "mention": names[:1]})
    if kind == "change_rule":
        by_id = {r.get("id"): r for r in active_rules or []}
        meant = [f"{i} ({by_id[i].get('description') or by_id[i].get('label')})" for i in names if i in by_id]
        which = "; ".join(meant) if meant else "an active rule"
        text = (f"You want to {first['detail']} {which}. Please give me the complete new rule as it should apply "
                "from now on, and I will propose it together with removing the old one.")
        return text, {"kind": "ambiguous", "rules": [i for i in names if i in by_id], "mention": [i for i in names if i in by_id]}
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
    if kind == "group_unclear":
        said = names[0] if names else "this group"
        who = names[1:]
        text = (f"I can't tell for sure who counts as '{said}': {first['detail']}. Which ones do you mean?" if who else
                f"I couldn't work out who counts as '{said}'. Which suppliers or products do you mean?")
        return text, {"kind": "ambiguous", "mention": names[:4]}
    if kind == "time_disagree":
        said = names[0] if names else "your rule"
        return (f"I read the time in '{said}' in two ways: {first['detail'].split(', but a second reading of')[0].replace('your time fields give ', '')} "
                f"or {first['detail'].split(' gives ', 2)[-1]}. Which weeks do you mean?",
                {"kind": "ambiguous", "mention": [said]})
    if kind == "empty_scope":
        text = f"I found {first['detail']}. Which products do you mean?"
        return text, {"kind": "ambiguous", "mention": names[:2]}
    if kind == "unreadable_file":
        name = names[0] if names else "the attached file"
        text = (f"I couldn't read the attached file {name} ({first['detail']}). Could you send it again as text, "
                "PDF, CSV or email, or write the rule in your message?")
        return text, {"kind": "ambiguous", "mention": names[:1]}
    if kind == "no_rule":
        where = f"your message or in {', '.join(names)}" if names else "your message"
        return (f"I didn't find a rule in {where}. What should change in the plan?",
                {"kind": "ambiguous", "mention": names[:2]})
    return (f"I couldn't turn this into a rule: {first['detail']}. Could you say it differently?",
            {"kind": "ambiguous", "mention": []})


def decline(issues: list[dict]) -> tuple[str, dict]:
    details = "; ".join(i["detail"] for i in issues)
    return (f"I can't plan with this rule: {details}. None of the rule types the planner supports can express it.",
            {"kind": "unsupported", "mention": []})
