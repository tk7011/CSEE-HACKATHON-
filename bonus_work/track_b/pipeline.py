"""Bonus track B end to end: news -> risk warnings -> inquiry drafts -> prepared replies -> rule proposals.

    python bonus_work/track_b/pipeline.py              # markdown report on stdout
    python bonus_work/track_b/pipeline.py --json out.json
    TRACK_B_OFFLINE=1 python bonus_work/track_b/pipeline.py   # never call OpenAI, even with a key

The service serves the same result at GET /bonus/b, and POST /bonus/b/propose turns one proposal into
the open proposal of the chat, so the planner approves it with the usual Approve button (POST /approve).
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import inquiries  # noqa: E402
import track_b_llm as llm  # noqa: E402
import news  # noqa: E402
import plan_risk  # noqa: E402
import replies  # noqa: E402
from world import DB_PATH, load_news, load_replies, load_world, rules  # noqa: E402


def run(use_llm: bool | None = None, db_path=None) -> dict:
    world = load_world(db_path or DB_PATH)
    use_llm = llm.available() if use_llm is None else (use_llm and llm.available())
    notes = []

    risks = news.assess_all(load_news(), world)
    if use_llm:
        for r, doc in zip(risks, sorted(load_news(), key=lambda d: [x["file"] for x in risks].index(d.name))):
            try:
                r.update(llm.assess_news(doc, world), by="openai")
            except Exception as error:  # keep the deterministic assessment
                notes.append(f"news {doc.name}: OpenAI failed ({error}); used the offline reader")

    bodies = {d.name: d.body for d in load_news()}
    warnings = plan_risk.warnings(risks, world, world.basic_orders, "the basic plan", bodies)
    drafts = inquiries.draft_inquiries(risks, world)
    rank = {}  # supplier -> (rank, why) of the best-ranked item that asks them
    for risk in risks:
        if risk["level"] == "high":
            for r in plan_risk.whom_to_ask(risk, world):
                if r["supplier"] not in rank or r["rank"] < rank[r["supplier"]][0]:
                    rank[r["supplier"]] = (r["rank"], r["why"])
    for d in drafts:
        d["priority"], d["why"] = rank.get(d["supplier"], (9, ""))
    drafts.sort(key=lambda d: (d["priority"], d["supplier_name"]))
    asked = {d["supplier"] for d in drafts}

    read = []
    for doc in load_replies():
        result = replies.read_reply(doc, world)
        if use_llm and result["supplier"]:
            try:
                result.update(llm.read_reply(doc, world, result["supplier"]), by="openai")
                props = [f for f in result["findings"] if f["ops"]]
                result["nothing_useful"] = not props and not any(f["kind"] == "question" for f in result["findings"])
                result["verdict"] = f"{len(props)} rule proposal(s)" if not result["nothing_useful"] else \
                    "Nothing useful for the plan. " + " ".join(f["text"] for f in result["findings"])
            except Exception as error:
                notes.append(f"reply {doc.name}: OpenAI failed ({error}); used the offline reader")
        result["answers_our_inquiry"] = result["supplier"] in asked
        read.append(result)

    proposals = []
    for result in read:
        for f in result["findings"]:
            if not f["ops"]:
                continue
            proposals.append({"id": f"B{len(proposals) + 1}", "supplier": result["supplier"],
                              "supplier_name": result["supplier_name"], "file": result["file"],
                              "text": f["text"], "quote": f["quote"], "ask": f["ask"],
                              "ops": [{"op": "add", "rule": r} for r in f["ops"]]})
    data = rules.load_data(str(db_path or DB_PATH))
    for p in proposals:
        p["valid"] = all(not rules.validate_rule(op["rule"], data) for op in p["ops"])
        p["impact"] = _impact(p, world, db_path or DB_PATH) if p["valid"] else ""

    return {"mode": "openai" if use_llm else "offline", "notes": notes,
            "news": risks, "plan_risk": warnings, "inquiries": drafts, "replies": read, "proposals": proposals,
            "summary": _summary(risks, drafts, read, proposals)}


def plan_risk_now(result: dict, orders: list, plan_name: str, db_path=None) -> list[dict]:
    """The warnings of `result` recomputed for another plan (the service passes the last approved plan)."""
    world = load_world(db_path or DB_PATH)
    bodies = {d.name: d.body for d in load_news()}
    return plan_risk.warnings(result["news"], world, orders, plan_name, bodies)


def _impact(p: dict, world, db_path) -> str:
    """What the rule means for today's basic plan, graded with the kit's checker (rules.check_plan):
    which checks the basic plan breaks, and how its cost moves under a data change. The re-solve itself
    happens in the service when the planner proposes the rule."""
    if not world.basic_orders:
        return ""
    try:
        base = rules.check_plan(str(db_path), world.basic_orders, [])["cost"]
        res = rules.check_plan(str(db_path), world.basic_orders, [op["rule"] for op in p["ops"]])
    except Exception as error:
        return f"(could not check the basic plan: {error})"
    broken = [v for r in res["rules"].values() for v in r["violations"]]
    parts = []
    if broken:
        parts.append(f"The basic plan breaks this {len(broken)} time(s), e.g. {broken[0]}")
    elif any(op["rule"]["type"] != "data_change" for op in p["ops"]):
        parts.append("The basic plan already follows this.")
    if abs(res["cost"] - base) >= 1:
        parts.append(f"At today's order quantities the cost moves by {res['cost'] - base:+,.0f} EUR.")
    elif not parts:
        parts.append("No order of today's basic plan is affected; it matters once the re-plan moves orders here.")
    return " ".join(parts)


def _summary(risks, drafts, read, proposals) -> str:
    high = [r["title"] for r in risks if r["level"] == "high"]
    empty = [r["supplier_name"] for r in read if r["nothing_useful"]]
    return (f"{len(high)} risk(s): {'; '.join(high) or 'none'}. {len(drafts)} inquiry drafts. "
            f"{len(proposals)} rule proposals from {len(read) - len(empty)} replies"
            + (f"; nothing useful from {', '.join(empty)}." if empty else "."))


def markdown(result: dict) -> str:
    out = [f"# Bonus track B report ({result['mode']})", "", result["summary"], ""]
    out += ["## 1. News", "", "| Level | Item | Why |", "|---|---|---|"]
    for r in result["news"]:
        out.append(f"| {r['level']} | {r['title']} | {r['summary']} |")
    out += ["", "### What it means for the plan", ""]
    for w in result.get("plan_risk", []):
        out.append(f"- **{w['level']}**: {w['text']}")
        for p in w["products"]:
            alts = "; ".join(f"{a['name']} ({a['country']}, {a['price']:.2f} EUR, lead {a['lead_weeks']} wk)"
                             for a in p["alternatives"]) or "no other seller in the data"
            out.append(f"  - {p['name']}: {p['units_at_risk']:,} of {p['plan_units']:,} planned units at risk; "
                       f"other sellers: {alts}")
    out += ["", "## 2. Inquiry drafts (not sent), most useful first", ""]
    for d in result["inquiries"]:
        out += [f"**To {d['supplier_name']}** ({d['purpose']}{'; ' + d['note'] if d['note'] else ''})",
                f"Why: {d.get('why', '')}",
                f"Subject: {d['subject']}", "", "```", d["body"], "```", ""]
    out += ["## 3. Replies", ""]
    for r in result["replies"]:
        out.append(f"- **{r['supplier_name']}**: {r['verdict']}")
    out += ["", "## 4. Rule proposals (approve one by one)", ""]
    for p in result["proposals"]:
        ask = f" **Confirm:** {p['ask']}" if p["ask"] else ""
        out.append(f"- **{p['id']}** {p['supplier_name']}: {p['text']}{ask}")
        out.append(f"  > {p['quote']}")
        if p.get("impact"):
            out.append(f"  Impact: {p['impact']}")
        for op in p["ops"]:
            out.append(f"  `{json.dumps({k: v for k, v in op['rule'].items() if k != 'source'})}`")
    if result["notes"]:
        out += ["", "Notes: " + "; ".join(result["notes"])]
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", help="write the full result to this file")
    ap.add_argument("--offline", action="store_true", help="never call OpenAI")
    args = ap.parse_args()
    try:
        result = run(use_llm=False if args.offline else None)
    except Exception:
        traceback.print_exc()
        sys.exit(1)
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=2, default=str))
    print(markdown(result))


if __name__ == "__main__":
    main()
