"""Check the extended cases without solving anything (a few seconds).

    python eval/extended/tools/validate_cases.py

For every case file in eval/extended/cases:
  1. format: the keys and types of the kit's case files (INTERFACE.md section 3), check types and data-change
     kinds that tests/checker.py knows, rule names, new_rules, attachments present in eval/extended/documents;
  2. conversation logic: a turn with answers_previous follows a turn that expects a question / data_gap, every
     such question turn has if_guessed, question / data_gap / decline turns have mention groups;
  3. reference plans: the stored plan of each proposal turn (reference/plans.json) obeys the basic constraints
     and every active rule when graded by tests/checker.py, and costs exactly the case's reference_cost;
  4. the checks agree with shared/rules.py: regenerating them from tools/specs.py gives the same JSON
     (so a case file never drifts from its source or from the contract's rule_to_checks).
Exit code 1 if anything fails.
"""

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXT = HERE.parent
REPO = EXT.parent.parent
sys.path[:0] = [str(HERE), str(REPO / "tests"), str(REPO / "shared"), str(REPO / "shared" / "tools")]
import checker  # noqa: E402

CHECK_TYPES = {"end_stock_min", "start_stock_min", "lost_sales_max", "start_stock_max_on_arrival", "line_max", "sum",
               "order_size_min", "stock_value_max", "cost_max", "multiple"}
CHANGE_KINDS = {"lane", "price", "lead_time", "min_order_quantity", "demand", "capacity"}
TYPES = {"proposal", "question", "data_gap", "decline"}
TURN_KEYS = {"say", "files", "expect", "mention", "if_question", "answers_previous"}


def main() -> int:
    problems, n_turns, n_plans = [], 0, 0
    plans = json.loads((EXT / "reference" / "plans.json").read_text())
    index = json.loads((EXT / "reference" / "index.json").read_text())
    data = checker.load_data(str(REPO / "data" / "db.sqlite"))
    files = sorted((EXT / "cases").glob("*.json"))
    import make_cases  # regenerate checks from the specs (no solving: uses State only)
    specs = {s["id"]: s for s in make_cases.CASES}
    for path in files:
        case = json.loads(path.read_text())
        cid = case["id"]

        def bad(msg, turn=None):
            problems.append(f"{cid}" + (f" turn {turn}" if turn else "") + f": {msg}")

        if path.stem != cid:
            bad("file name differs from id")
        if case.get("level") not in (1, 2, 3, 4, 5, "long") or not case.get("title") or case.get("core") is not False:
            bad("level/title/core")
        spec = specs.get(cid)
        if spec is None or len(spec["turns"]) != len(case["turns"]):
            bad("no spec in tools/specs.py with the same number of turns")
        state = make_cases.State()
        for i, turn in enumerate(case["turns"], 1):
            n_turns += 1
            missing = TURN_KEYS - turn.keys()
            if missing:
                bad(f"missing keys {missing}", i)
                continue
            if not turn["expect"] or not set(turn["expect"]) <= TYPES:
                bad(f"expect {turn['expect']}", i)
            for name in turn["files"]:
                if not (EXT / "documents" / name).is_file():
                    bad(f"attachment {name} missing", i)
            if not all(isinstance(g, list) and g and all(isinstance(w, str) and w for w in g) for g in turn["mention"]):
                bad("mention must be a list of non-empty word lists", i)
            if turn["answers_previous"]:
                if i == 1 or case["turns"][i - 2]["expect"][0] == "proposal":
                    bad("answers_previous without a question turn before", i)
            first = turn["expect"][0]
            nxt = case["turns"][i] if i < len(case["turns"]) else None
            if first in ("question", "data_gap") and nxt and nxt["answers_previous"] and "if_guessed" not in turn:
                bad("question turn followed by an answer needs if_guessed", i)
            if first == "proposal":
                aa = turn.get("after_approval")
                if not aa:
                    bad("proposal turn without after_approval", i)
                    continue
                names = [r["rule"] for r in aa["rules"]]
                if len(set(names)) != len(names) or not set(aa["new_rules"]) <= set(names):
                    bad("rule names / new_rules", i)
                for r in aa["rules"]:
                    for c in r["checks"]:
                        if c["type"] not in CHECK_TYPES:
                            bad(f"unknown check type {c['type']}", i)
                if not set(aa["data_changes"]) <= CHANGE_KINDS:
                    bad(f"unknown data change kinds {set(aa['data_changes']) - CHANGE_KINDS}", i)
                key = index.get(f"{cid}/{i}")
                if key not in plans or plans[key].get("orders") is None:
                    bad("no reference plan", i)
                    continue
                orders = [{"SupplierId": s, "ProductId": p, "WarehouseId": w, "OrderWeek": wk, "Quantity": q}
                          for s, p, w, wk, q in plans[key]["orders"]]
                res = checker.check_plan(data, orders, aa["rules"], aa["data_changes"])
                n_plans += 1
                if not res["valid"]:
                    bad(f"reference plan breaks basic constraints: {res['basic_violations'][:2]}", i)
                if not res["all_rules_obeyed"]:
                    bad(f"reference plan breaks rules: {[k for k, v in res['rules'].items() if not v['obeyed']]}", i)
                if abs(res["cost"] - aa["reference_cost"]) > 0.011:
                    bad(f"reference_cost {aa['reference_cost']} but the plan costs {res['cost']:.2f}", i)
                # 4: same checks as the source spec gives today (cost_max / lost-sales guards are added at build time)
                if spec:
                    t = spec["turns"][i - 1]
                    state.apply(t.get("add", []), t.get("remove", []), t.get("fix"))
                    want = state.expected()
                    if want["data_changes"] != aa["data_changes"]:
                        bad("data_changes differ from tools/specs.py + shared/rules.py", i)
                    got = {r["rule"]: [c for c in r["checks"] if c["type"] not in ("cost_max",) and
                                       not (c["type"] == "lost_sales_max" and t.get("lost_sales_guard"))]
                           for r in aa["rules"]}
                    if got != {r["rule"]: r["checks"] for r in want["rules"]}:
                        bad("checks differ from tools/specs.py + shared/rules.py", i)
            else:
                if "after_approval" in turn:
                    bad("non-proposal turn with after_approval", i)
    # 5: two rewordings for every turn, matching today's wording, different from it and from each other
    from rewords import REWORDS
    seen = set()
    for path in files:
        case = json.loads(path.read_text())
        for i, turn in enumerate(case["turns"], 1):
            entry = REWORDS.get((case["id"], i))
            if not entry or entry[0] != turn["say"]:
                problems.append(f"{case['id']} turn {i}: rewords.py missing or out of date")
                continue
            if len({*entry}) != 3 or seen & set(entry[1:]):
                problems.append(f"{case['id']} turn {i}: rewordings must differ from the original and from all others")
            seen |= set(entry[1:])
    if len(REWORDS) != n_turns:
        problems.append(f"rewords.py has {len(REWORDS)} entries for {n_turns} turns")
    print(f"{len(files)} cases, {n_turns} turns, {n_plans} reference plans re-graded with tests/checker.py, "
          f"{2 * len(REWORDS)} rewordings checked")
    for p in problems:
        print("FAIL", p)
    print("OK" if not problems else f"{len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
