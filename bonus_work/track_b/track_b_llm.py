"""Optional OpenAI path for steps 1 and 4 (only OpenAI models are allowed in the final system).

Used only when OPENAI_API_KEY is set (the key is read from that variable and nowhere else) and
TRACK_B_OFFLINE is not "1". Every call has a timeout; every rule the model returns must pass
shared/rules.py validate_rule against db.sqlite. If anything fails, the caller uses the deterministic
reader instead, so the demo always works offline.

Model: TRACK_B_MODEL, else the team's OPENAI_MODEL (default gpt-6.2-astra, as in service/llm.py).
Calls go through urllib with Structured Outputs (strict JSON Schema), so no extra dependency is needed.
The rule schema is the contract's own (shared/schema/parse_result.openai.json, $defs/rule).
"""
from __future__ import annotations

import json
import os
import urllib.request

from world import REPO, World, rules

API_URL = "https://api.openai.com/v1/chat/completions"
MODEL = os.environ.get("TRACK_B_MODEL") or os.environ.get("OPENAI_MODEL", "gpt-6.2-astra")  # same as service/llm.py
TIMEOUT_S = float(os.environ.get("TRACK_B_TIMEOUT_S", "60"))


def available() -> bool:
    return bool(os.environ.get("OPENAI_API_KEY")) and os.environ.get("TRACK_B_OFFLINE") != "1"


def _rule_defs() -> dict:
    schema = json.load(open(REPO / "shared" / "schema" / "parse_result.openai.json"))["schema"]
    return schema["$defs"]


def _world_text(world: World) -> str:
    lines = ["Calendar: plan weeks 1-13; week 1 starts Monday 4 January 2027, each week Monday-Sunday. A week belongs "
             "to the month of its Monday: January = weeks 1-4, February = 5-8, March = 9-13. Orders count in the week "
             "they are placed. A closure blocks every week it touches. 'Accept no orders'/'closed' = order weeks.",
             "Products (id: name, category):"]
    lines += [f"  {pid}: {p['name']} ({p['category']})" for pid, p in world.products.items()]
    lines.append("Suppliers (id: name, country):")
    lines += [f"  {sid}: {s['name']} ({s['country'] or 'unknown'})" for sid, s in world.suppliers.items()]
    lines.append("Current lanes (supplier, product): price EUR, lead time weeks, minimum order quantity:")
    lines += [f"  ({s},{p}): {l['price']}, {l['lead']}, {l['moq']}" for (s, p), l in sorted(world.lanes.items())]
    lines.append("Retailers (id: name, warehouse): " + "; ".join(f"{r}: {v['name']} ({v['warehouse']})"
                                                               for r, v in world.retailers.items()))
    return "\n".join(lines)


def _call(system: str, user: str, name: str, schema: dict) -> dict:
    body = {"model": MODEL, "temperature": 0,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}}}
    req = urllib.request.Request(API_URL, data=json.dumps(body).encode(), method="POST", headers={
        "Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
        answer = json.load(resp)
    return json.loads(answer["choices"][0]["message"]["content"])


# ---------------------------------------------------------------- step 1: news

NEWS_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["level", "products", "retailers", "reasons", "summary"],
    "properties": {
        "level": {"type": "string", "enum": ["high", "watch", "none"]},
        "products": {"type": "array", "items": {"type": "integer"}},
        "retailers": {"type": "array", "items": {"type": "integer"}},
        "reasons": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
    },
}


def assess_news(doc, world: World) -> dict:
    system = ("You warn a supply-chain planner about news that is a risk for their purchase plan (weeks 1-13 of 2027). "
              "level=high: it hits products we buy from a supplier in the affected place, inside the plan, with less "
              "supply or higher prices. watch: it concerns our products/retailers but falls outside the plan or gives "
              "no number to plan with. none: not about our products, suppliers or retailers. Give short reasons "
              "(exposure, origin, impact, timing) and a two-sentence summary for the planner.\n\n" + _world_text(world))
    out = _call(system, f"News item {doc.name}:\n\n{doc.body}", "news_risk", NEWS_SCHEMA)
    ids = set(world.products)
    out["products"] = [p for p in out["products"] if p in ids]
    out["retailers"] = [r for r in out["retailers"] if r in world.retailers]
    return out


# ---------------------------------------------------------------- step 4: replies

def _reply_schema() -> dict:
    return {
        "type": "object", "additionalProperties": False, "required": ["findings"], "$defs": _rule_defs(),
        "properties": {"findings": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["kind", "quote", "text", "ask", "rules"],
            "properties": {
                "kind": {"type": "string", "enum": ["rule", "question", "confirmed", "info", "out_of_horizon"]},
                "quote": {"type": "string"},
                "text": {"type": "string"},
                "ask": {"type": ["string", "null"]},
                "rules": {"type": "array", "items": {"$ref": "#/$defs/rule"}},
            }}}},
    }


def read_reply(doc, world: World, supplier_id: int) -> dict:
    system = ("You read a supplier's reply for a planner and find every constraint for the purchase plan. "
              "Return one finding per statement: kind=rule with the contract rules (types: sum_limit for quantity "
              "caps per week/month/in total, data_change price / price_pct for new prices, multiple_of for pack "
              "sizes, line_max max_units 0 for closures and 'not before week N', data_change lane for a product the "
              "supplier does not sell yet: price, lead_time_weeks, min_order_quantity). Scope the rules to the "
              "replying supplier. Values the reply says are unchanged: kind=confirmed (compare with the lanes). "
              "Vague dates: kind=question with your literal reading in rules and the question in ask. Things outside "
              "weeks 1-13: out_of_horizon. Statements with no constraint: info. Never invent a value the reply does "
              "not give: then kind=question with no rules. quote = the exact sentence. Every key must be present; "
              "unused ones null.\n\n" + _world_text(world))
    user = f"Reply from supplier {supplier_id} ({world.suppliers[supplier_id]['name']}), file {doc.name}:\n\n{doc.body}"
    out = _call(system, user, "reply_rules", _reply_schema())
    data = rules.load_data(str(world_db()))
    findings = []
    for f in out["findings"]:
        ops = []
        for r in f["rules"]:
            r = rules.normalize_rule(r)
            r["source"] = {"kind": "supplier_reply", "file": doc.name, "quote": f["quote"]}
            problems = rules.validate_rule(r, data)
            if problems:
                raise ValueError(f"model rule invalid: {problems}")
            r.setdefault("description", rules.describe(r))
            ops.append(r)
        findings.append({"kind": f["kind"], "quote": f["quote"], "text": f["text"], "ops": ops, "ask": f["ask"]})
    return {"findings": findings}


def world_db():
    from world import DB_PATH
    return DB_PATH
