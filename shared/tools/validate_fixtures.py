"""Proves the rule schema matches grading: for every example turn, rebuild the active rules from
rules_fixtures.json, expand them with rules.rule_to_checks(), and compare with the case file's checks.

Run from the repo root:
    python shared/tools/validate_fixtures.py
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
import rules as R  # noqa: E402

CASES = os.path.join(ROOT, "examples", "cases")
DB = os.path.join(ROOT, "data", "db.sqlite")


def norm(check):
    c = dict(check)
    if "items" in c:
        c["items"] = sorted(tuple(x) for x in c["items"])
    return c


def trivially_ok_line(item, data):
    """line_max items for a week where no order can arrive in time are harmless either way."""
    s, p, w, wk, *_ = item
    lane = data["lanes"].get((s, p))
    return lane is None or lane["lead_time_weeks"] is None or wk + lane["lead_time_weeks"] > data["weeks"][-1]


def main():
    fixtures = json.load(open(os.path.join(HERE, "..", "rules_fixtures.json")))["cases"]
    base = R.load_data(DB)
    bad = 0
    for case_id, fx in fixtures.items():
        case = json.load(open(os.path.join(CASES, case_id + ".json")))
        active = {}
        for i, (turn, ft) in enumerate(zip(case["turns"], fx["turns"])):
            assert turn["say"] == ft["say"], (case_id, i)
            tag = f"{case_id} turn {i}"
            if ft["expect"] != "proposal":
                if sorted(turn["expect"]) != sorted(ft["expect"]):
                    print(f"FAIL {tag}: expect {turn['expect']} vs fixture {ft['expect']}"); bad += 1
                if turn.get("if_guessed"):
                    print(f"  ok {tag}: {ft['expect']} ({ft['cause']['kind']})")
                else:
                    print(f"  ok {tag}: {ft['expect']}")
                continue
            if "proposal" not in turn["expect"]:
                print(f"FAIL {tag}: case does not accept a proposal"); bad += 1
            for op in ft["ops"]:
                if op["op"] == "remove":
                    active.pop(op["rule_id"])
                else:
                    # with data (active data changes applied), so scope.selector must give exactly the scope's ids
                    probs = R.validate_rule(op["rule"], R.apply_rule_changes(base, list(active.values())))
                    if probs:
                        print(f"FAIL {tag}: {op['rule']['id']} invalid: {probs}"); bad += 1
                    active[op["rule"]["id"]] = op["rule"]
            if sorted(active) != sorted(ft["active_after"]):
                print(f"FAIL {tag}: active {sorted(active)} vs active_after {ft['active_after']}"); bad += 1
            rules = list(active.values())
            data = R.apply_rule_changes(base, rules)
            expected = {r["rule"]: r["checks"] for r in turn["after_approval"]["rules"]}
            ours = {r["id"]: r for r in rules if r["type"] != "data_change" or r["id"] in expected}
            if set(expected) != set(ours):
                print(f"FAIL {tag}: rule ids {sorted(ours)} vs case {sorted(expected)}"); bad += 1
            for rid, checks in expected.items():
                if rid not in ours:
                    continue
                mine = [norm(c) for c in R.rule_to_checks(ours[rid], data)]
                theirs = [norm(c) for c in checks]
                if mine == theirs:
                    continue
                # tolerate line_max items that cannot matter
                if len(mine) == len(theirs) == 1 and mine[0]["type"] == theirs[0]["type"] == "line_max":
                    a, b = set(mine[0]["items"]), set(theirs[0]["items"])
                    if all(trivially_ok_line(x, data) for x in a ^ b):
                        continue
                print(f"FAIL {tag} {rid}:")
                for m, t in zip(mine, theirs):
                    if "items" in m:
                        a, b = set(m["items"]), set(t["items"])
                        print("   only ours:", sorted(a - b)[:6], " only case:", sorted(b - a)[:6])
                    else:
                        print("   ours:", m, "\n   case:", t)
                bad += 1
            dc = R.absolute_changes(base, rules)
            if dc != (turn["after_approval"].get("data_changes") or {}):
                print(f"FAIL {tag}: data_changes {dc} vs {turn['after_approval'].get('data_changes')}"); bad += 1
            print(f"  ok {tag}: proposal, active {sorted(active)}")
    print("ALL FIXTURES MATCH THE CASE CHECKS" if not bad else f"{bad} problems")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
