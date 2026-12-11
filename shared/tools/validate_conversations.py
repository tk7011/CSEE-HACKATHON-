"""Proves shared/conversation_fixtures.json is true for our data and matches the contract (v0.4).

    python shared/tools/validate_conversations.py            # check the fixtures themselves
    python shared/tools/validate_conversations.py --parser   # also run parsing.parse() on each and compare

For every scenario it checks:
  - the reply (rules in wire form) passes shared/schema/parse_result.schema.json (if `jsonschema` is installed;
    it is a dev-only check, the service does not need it),
  - its text contains every cause.mention word, with the kit's own word matcher (tests/run_tests.py),
  - every added rule passes rules.validate_rule and expands with rules.rule_to_checks,
  - the facts behind it: a data_gap names a value that really is missing or wrong in db.sqlite, a conflict is
    found by rules.find_conflicts, an impossible rule by rules.impossible_reason, a document contradiction
    really differs from the data, an undo equals rules.invert_ops(history[-1]).
Plus the date, month and name tables, the schema / rules.PARAM_KEYS agreement, and the manual's examples.
"""
import copy
import json
import os
import re
import statistics
import sys
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import rules as R  # noqa: E402
from run_tests import contains_word  # noqa: E402  the grader's own matcher

DB = os.path.join(ROOT, "data", "db.sqlite")
FIX = os.path.join(HERE, "..", "conversation_fixtures.json")
SCHEMA = os.path.join(HERE, "..", "schema")
BAD = 0


def fail(msg):
    global BAD
    BAD += 1
    print("FAIL", msg)


def wire_result(res: dict) -> dict:
    """ParseResult with every rule in wire form (what the LLM returns under strict structured outputs)."""
    res = copy.deepcopy(res)

    def fix_ops(ops):
        return None if ops is None else [dict(op, rule=R.to_wire(op["rule"])) if op["op"] == "add" else
                                         {"op": "remove", "rule_id": op["rule_id"]} for op in ops]
    res["ops"] = fix_ops(res["ops"])
    if res.get("pending"):
        p = res["pending"]
        p["literal_ops"], p["draft_ops"] = fix_ops(p.get("literal_ops")), fix_ops(p.get("draft_ops"))
        if p.get("options"):
            p["options"] = [dict(o, ops=fix_ops(o["ops"])) for o in p["options"]]
    return res


def all_ops(res: dict) -> list:
    ops = list(res["ops"])
    p = res.get("pending") or {}
    ops += (p.get("literal_ops") or []) + (p.get("draft_ops") or [])
    for o in p.get("options") or []:
        ops += o["ops"]
    return ops


def value_is_bad(data: dict, m: dict) -> bool:
    """Is the value a data_gap asks for really missing or implausible in db.sqlite?"""
    if m["entity"] == "lane":
        lane = data["lanes"].get(tuple(m["id"]))
        if lane is None:
            return True
        if m["field"] == "lead_time_weeks":
            return lane["lead_time_weeks"] is None
        if m["field"] == "price":  # implausible: 10x the median price of the product's other lanes
            others = [l["price"] for (s, p), l in data["lanes"].items() if p == m["id"][1] and (s, p) != tuple(m["id"])]
            return bool(others) and lane["price"] > 10 * statistics.median(others)
    if m["entity"] == "supplier" and m["field"] == "country":
        return data["suppliers"][m["id"][0]]["country"] in (None, "", "TH")
    if m["entity"] == "product" and m["field"] == "shelf_life_days":
        return not data["products"][m["id"][0]]["shelf_life_days"]
    return False


def check_scenarios(fx, data, validator):
    by_id = {s["id"]: s for s in fx["scenarios"]}
    for s in fx["scenarios"]:
        tag, res = s["id"], s["result"]
        if validator:
            errs = sorted(validator.iter_errors(wire_result(res)), key=str)
            if errs:
                fail(f"{tag}: schema: {errs[0].message[:200]} at {list(errs[0].absolute_path)}")
        c = res.get("cause") or {}
        for word in c.get("mention", []):
            if not contains_word(res["text"], word):
                fail(f"{tag}: text does not name {word!r}")
        if res["type"] != "proposal" and not c:
            fail(f"{tag}: {res['type']} without a cause")
        if res["type"] in ("question", "data_gap") and not res.get("pending"):
            fail(f"{tag}: {res['type']} without pending")
        active = s.get("active", [])
        for op in all_ops(res):
            if op["op"] == "add":
                probs = R.validate_rule(op["rule"])
                if probs:
                    fail(f"{tag}: invalid rule {probs}")
                else:
                    R.rule_to_checks(op["rule"], R.apply_rule_changes(data, [op["rule"]]))
            elif op["rule_id"] not in {r["id"] for r in active} | {r["rule"]["id"] for h in s.get("history", []) for r in h["ops"] if "rule" in r}:
                fail(f"{tag}: removes unknown rule {op['rule_id']}")
        # facts behind the answer
        for m in (res.get("pending") or {}).get("missing") or []:
            if not value_is_bad(data, m):
                fail(f"{tag}: {m} is not missing or wrong in db.sqlite")
        if c.get("kind") == "conflict":
            hits = R.find_conflicts(s["new_rule"], active, data)
            if sorted(hits) != sorted(c["rules"]):
                fail(f"{tag}: find_conflicts gives {hits}, fixture says {c['rules']}")
        if s.get("new_rule") and c.get("kind") != "conflict" and active and R.find_conflicts(s["new_rule"], active, data):
            fail(f"{tag}: find_conflicts reports a conflict the fixture does not expect")
        if s.get("impossible"):
            why = R.impossible_reason([s["new_rule"]], data)
            if not why:
                fail(f"{tag}: impossible_reason finds nothing")
            for word in c.get("mention", []):
                if word.lower() in ("week 7", "1,585") and word.split()[-1].replace(",", "") not in why.replace(",", ""):
                    fail(f"{tag}: impossible_reason ({why}) does not support {word!r}")
        if s.get("contradiction"):
            k = s["contradiction"]
            if abs(data["lanes"][k["supplier"], k["product"]]["price"] - k["document"]) < 1e-9:
                fail(f"{tag}: document and data agree")
        if s.get("history"):
            want = R.invert_ops(s["history"][-1])
            got = [op if op["op"] == "remove" else {"op": "add", "rule": R.normalize_rule(op["rule"])} for op in res["ops"]]
            want = [op if op["op"] == "remove" else {"op": "add", "rule": R.normalize_rule(op["rule"])} for op in want]
            if got != want:
                fail(f"{tag}: undo ops differ from rules.invert_ops")
        if s.get("pending_from") and s["pending_from"] not in by_id:
            fail(f"{tag}: pending_from {s['pending_from']} unknown")
        print(f"  ok {tag}: {res['type']} ({c.get('kind', 'rules')}) {s['topic']}")


def check_tables(fx):
    for d in fx["dates"]:
        got = R.weeks_overlapping(date.fromisoformat(d["first"]), date.fromisoformat(d["last"]))
        if got != d["weeks"]:
            fail(f"date {d['text']!r}: {got} != {d['weeks']}")
    for d in fx["week_of"]:
        if R.week_of_date(date.fromisoformat(d["date"])) != d["week"]:
            fail(f"week_of {d['text']!r}")
    for m in fx["months"]:
        month = ["January", "February", "March", "April"].index(m["text"]) + 1
        if [w for w in R.WEEKS if R.month_of_week(w) == month] != m["weeks"] or R.MONTH_WEEKS.get(month, []) != m["weeks"]:
            fail(f"month {m['text']}")
    for n in fx["names"]:
        hits = R.resolve_name(n["text"])
        if not hits or (hits[0]["kind"], hits[0]["id"], hits[0]["exact"]) != (n["kind"], n["id"], n["exact"]):
            fail(f"name {n['text']!r}: {hits[:2]}")
    print(f"  ok tables: {len(fx['dates'])} date ranges, {len(fx['week_of'])} dates, {len(fx['months'])} months, {len(fx['names'])} names")


def check_schema_vs_code(rule_schema):
    defs = rule_schema["$defs"]
    for t, keys in R.PARAM_KEYS.items():
        props = tuple(defs[f"rule_{t}"]["properties"]["params"]["properties"])
        if props != keys:
            fail(f"schema params of {t} {props} != rules.PARAM_KEYS {keys}")
    if set(R.PARAM_KEYS) != R.RULE_TYPES:
        fail("rules.PARAM_KEYS and RULE_TYPES differ")
    ch = defs["rule_data_change"]["properties"]["params"]["properties"]["changes"]["properties"]
    for kind, keys in R.CHANGE_KEYS.items():
        if tuple(ch[kind]["items"]["properties"]) != keys:
            fail(f"schema change kind {kind} != rules.CHANGE_KEYS")
    print("  ok schema and rules.py agree on every type, parameter and change kind")


def check_fixture_rules(validator_rule):
    """Every rule of the 17-case fixtures and every complete JSON example of the manual is valid in both forms."""
    n = 0
    fx = json.load(open(os.path.join(HERE, "..", "rules_fixtures.json")))["cases"]
    rules = [op["rule"] for c in fx.values() for t in c["turns"] for op in t.get("ops", []) if op["op"] == "add"]
    manual = open(os.path.join(ROOT, "docs", "RULE_MANUAL.md")).read()
    for m in re.finditer(r'`(\{"type":.*?\})`', manual):
        try:
            r = json.loads(m.group(1))
        except json.JSONDecodeError:
            continue  # shortened examples ("…") are for reading only
        r.setdefault("description", "")
        rules.append(r)
    for r in rules:
        if r["type"] == "line_max":
            r = dict(r, params={"max_units": 0, **r.get("params", {})})
        probs = R.validate_rule(r)
        if probs:
            fail(f"rule {r.get('id', r['description'][:40])}: {probs}")
        if validator_rule:
            errs = list(validator_rule.iter_errors(R.to_wire(r)))
            if errs:
                fail(f"rule {r.get('id', r['description'][:40])}: schema: {errs[0].message[:160]}")
        if R.normalize_rule(R.to_wire(r)) != R.normalize_rule(r):
            fail(f"rule {r.get('id')}: to_wire / normalize_rule do not round-trip")
        n += 1
    print(f"  ok {n} rules (17-case fixtures + manual examples) valid in stored and wire form, round-trip exact")


def check_openai_schema():
    """The strict-mode rules of OpenAI Structured Outputs: root is an object (no anyOf at the root), every
    object lists all its properties as required and forbids others, no range keywords left."""
    for name in sorted(os.listdir(os.path.join(SCHEMA, "openai"))):
        _check_strict(json.load(open(os.path.join(SCHEMA, "openai", name))), name, small=True)
    _check_strict(json.load(open(os.path.join(SCHEMA, "parse_result.openai.json"))), "parse_result.openai.json", small=False)


def _depth_and_props(node, defs, seen=()):
    """Object nesting (following $ref) and the number of object properties, as strict mode counts them."""
    if isinstance(node, dict):
        if "$ref" in node:
            k = node["$ref"].split("/")[-1]
            return (0, 0) if k in seen else _depth_and_props(defs[k], defs, seen + (k,))
        d, n = 0, len(node.get("properties", {}))
        for k, v in node.items():
            if k == "$defs":
                continue
            dd, nn = _depth_and_props(v, defs, seen)
            d, n = max(d, dd + (k == "properties")), n + nn
        return d, n
    if isinstance(node, list):
        res = [_depth_and_props(v, defs, seen) for v in node] or [(0, 0)]
        return max(r[0] for r in res), sum(r[1] for r in res)
    return 0, 0


def _check_strict(doc, name, small):
    problems, depth = [], [0]

    def walk(node, path, d):
        depth[0] = max(depth[0], d)
        if isinstance(node, dict):
            if node.get("type") == "object" or "properties" in node:
                if node.get("additionalProperties") is not False:
                    problems.append(f"{path}: additionalProperties")
                if set(node.get("required", [])) != set(node.get("properties", {})):
                    problems.append(f"{path}: not all properties required")
            for k in ("minimum", "maximum", "minItems", "pattern", "oneOf", "allOf", "not"):
                if k in node:
                    problems.append(f"{path}: {k}")
            for k, v in node.items():
                walk(v, f"{path}/{k}", d + (k == "properties"))
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{path}/{i}", d)
    s = doc["schema"]
    if s.get("type") != "object" or "anyOf" in s:
        problems.append("root must be an object")
    walk(s, "#", 0)
    d, n = _depth_and_props(s, s.get("$defs", {}))
    if small and (d > 5 or n > 100):
        problems.append(f"over the older limits: nesting {d} > 5 or {n} > 100 properties")
    for p in problems[:5]:
        fail(f"openai schema {name}: {p}")
    if not small:
        print(f"  ok OpenAI strict schemas: roots are objects, every object closed and fully required; full schema "
              f"nesting {d}, {n} properties; each per-type schema within 5 levels / 100 properties")


def check_schema_rejects(validator_rule):
    """The full schema really rejects wrong rules (so it is worth running)."""
    good = R.to_wire({"type": "stock_min", "description": "x", "scope": {"products": [7]}, "params": {"days": 30}})
    bad = [("week 14", {**good, "scope": {**good["scope"], "weeks": [14]}}),
           ("product 31", {**good, "scope": {**good["scope"], "products": [31]}}),
           ("days as text", {**good, "params": {**good["params"], "days": "30"}}),
           ("unknown param", {**good, "params": {**good["params"], "weeks_cover": 2}}),
           ("unknown type", {**good, "type": "stock_target"})]
    for name, r in bad:
        if validator_rule.is_valid(r):
            fail(f"schema accepts a rule with {name}")
    if not validator_rule.is_valid(good):
        fail("schema rejects a good rule")
    print(f"  ok full schema rejects {len(bad)} kinds of wrong rule and accepts the right one")


def run_parser(fx):
    sys.path.insert(0, ROOT)
    from parsing.parse import parse
    by_id = {s["id"]: s for s in fx["scenarios"]}
    agree = 0
    for s in fx["scenarios"]:
        files = [{"name": f["name"], "content": f["content"].encode()} for f in s.get("files", [])]
        pend = by_id[s["pending_from"]]["result"]["pending"] if s.get("pending_from") else None
        got = parse(s["say"], files, s.get("active", []), DB, pend)
        ok = got.get("type") == s["result"]["type"] and all(contains_word(got.get("text", ""), w)
                                                           for w in (s["result"].get("cause") or {}).get("mention", []))
        agree += ok
        print(f"  {'ok  ' if ok else 'DIFF'} parser {s['id']}: {got.get('type')} vs {s['result']['type']}")
    print(f"parser agrees on {agree}/{len(fx['scenarios'])} scenarios (type + named cause)")


def main():
    fx = json.load(open(FIX))
    data = R.load_data(DB)
    try:
        import jsonschema
        pr = jsonschema.Draft202012Validator(json.load(open(os.path.join(SCHEMA, "parse_result.schema.json"))))
        rs = jsonschema.Draft202012Validator(json.load(open(os.path.join(SCHEMA, "rule.schema.json"))))
    except ImportError:
        pr = rs = None
        print("  (jsonschema not installed: schema checks skipped; pip install jsonschema to run them)")
    check_schema_vs_code(json.load(open(os.path.join(SCHEMA, "rule.schema.json"))))
    check_openai_schema()
    if rs:
        check_schema_rejects(rs)
    check_fixture_rules(rs)
    check_scenarios(fx, data, pr)
    check_tables(fx)
    if "--parser" in sys.argv:
        run_parser(fx)
    print("ALL CONVERSATION FIXTURES HOLD" if not BAD else f"{BAD} problems")
    sys.exit(1 if BAD else 0)


if __name__ == "__main__":
    main()
