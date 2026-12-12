"""Build the extended cases (eval/extended/cases/*.json) from tools/specs.py.

    python eval/extended/tools/make_cases.py              # build; solve only what is not in the reference cache
    python eval/extended/tools/make_cases.py --only x-101,x-L01
    python eval/extended/tools/make_cases.py --time 60    # solver budget (deterministic seconds) for new solves

For every turn:
  - checks       = shared/rules.py rule_to_checks(rule, data with the active data changes applied)
  - data_changes = rules.absolute_changes(base data, active data_change rules + data fixes)
  - reference_cost = the checker's cost of a plan that CP-SAT finds under exactly these checks and data changes
                   (tools/reference_solve.py; plans are kept in reference/plans.json so anyone can re-grade them)
  - a surcharge rule gets the cost_max check that INTERFACE.md section 4 describes: halfway between our reference plan
    and the plan that ignores the rule (the reference plan of the turn before)
  - a demand increase (lost_sales_guard) gets a lost_sales_max check per product and warehouse: halfway between the
    reference plan's lost sales and those of the plan that ignores the change, when ignoring it loses more
  - prove_infeasible: CP-SAT must prove that the active rules + these rules have no plan
Writes eval/extended/REPORT.md with what was checked.
"""

import argparse
import copy
import hashlib
import json
import math
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXT = HERE.parent
REPO = EXT.parent.parent
sys.path[:0] = [str(HERE), str(REPO / "shared"), str(REPO / "tests"), str(REPO / "shared" / "tools")]
import checker  # noqa: E402
import documents  # noqa: E402
import jsonfmt  # noqa: E402
import reference_solve  # noqa: E402
import rules as R  # noqa: E402
from specs import CASES  # noqa: E402

DB = str(REPO / "data" / "db.sqlite")
PLANS = EXT / "reference" / "plans.json"
INDEX = EXT / "reference" / "index.json"   # "x-101/1" -> plan key, "basic" -> the plan without rules
BASE = R.load_data(DB)


# ---------------------------------------------------------------- state of one conversation

class State:
    """Active rules of a case, in approval order. Ids R1, R2, ... are never reused (CONTRACT.md)."""

    def __init__(self):
        self.rules = []      # [(id, rule)]
        self.fixes = []      # data_change rules made from data fixes (not graded as rules)
        self.next = 1

    def copy(self):
        return copy.deepcopy(self)

    def apply(self, add=(), remove=(), fix=None):
        new_ids = []
        for rid in remove:
            assert any(r[0] == rid for r in self.rules), f"remove {rid}: not active"
            self.rules = [r for r in self.rules if r[0] != rid]
        for rule in add:
            problems = R.validate_rule(rule, BASE)
            assert not problems, (rule["description"], problems)
            rid = f"R{self.next}"
            self.next += 1
            self.rules.append((rid, rule))
            new_ids.append(rid)
        if fix:
            self.fixes.append({"type": "data_change", "description": "data fix", "scope": {}, "params": {"changes": fix}})
        return new_ids

    def change_rules(self):
        # Fixes first: they correct the data that later rules are read against.
        return self.fixes + [r for _, r in self.rules if r["type"] == "data_change"]

    def expected(self, extra_checks=None):
        """The kit's {rules, data_changes}: one entry per active rule with its checker checks."""
        data, _ = R._apply_sequential(BASE, self.change_rules())
        changes = R.absolute_changes(BASE, self.change_rules())
        out = []
        for rid, rule in self.rules:
            checks = R.rule_to_checks(rule, data)
            checks += (extra_checks or {}).get(rid, [])
            out.append({"rule": rid, "description": rule["description"], "checks": checks})
        return {"rules": out, "data_changes": changes}


# ---------------------------------------------------------------- solving with a cache

def _key(expected, det):
    blob = json.dumps([expected["rules"], expected["data_changes"], det], sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:20]


class Solver:
    def __init__(self, det):
        self.det = det
        self.plans = json.loads(PLANS.read_text()) if PLANS.exists() else {}
        self.used = set()
        self.solved = 0
        self.index = json.loads(INDEX.read_text()) if INDEX.exists() else {}

    def solve(self, expected):
        key = _key(expected, self.det)
        self.used.add(key)
        if key not in self.plans or self.plans[key]["status"] not in ("FEASIBLE", "OPTIMAL", "INFEASIBLE"):
            r = reference_solve.solve(expected["rules"], expected["data_changes"], self.det)
            self.solved += 1
            entry = {k: r.get(k) for k in ("status", "secs", "bound")}
            if r.get("orders") is not None:
                entry["orders"] = [[o["SupplierId"], o["ProductId"], o["WarehouseId"], o["OrderWeek"], o["Quantity"]]
                                   for o in r["orders"]]
            self.plans[key] = entry
            self.save()
            print(f"    solved {key}: {r['status']} {r.get('cost')} in {r['secs']} s", flush=True)
        return key, self.plans[key]

    def save(self):
        PLANS.parent.mkdir(parents=True, exist_ok=True)
        PLANS.write_text(json.dumps(self.plans, separators=(",", ":"), sort_keys=True))


def orders_of(entry):
    return [{"SupplierId": s, "ProductId": p, "WarehouseId": w, "OrderWeek": wk, "Quantity": q}
            for s, p, w, wk, q in entry.get("orders") or []]


def grade(orders, expected):
    return checker.check_plan(reference_solve.base_data(), orders,
                              expected["rules"], expected["data_changes"])


# ---------------------------------------------------------------- building one case

def build_case(spec, solver, report):
    state = State()
    basic_key, basic = solver.solve(state.expected())  # the basic plan
    solver.index["basic"] = basic_key
    prev_orders = orders_of(basic)
    turns = []
    for i, t in enumerate(spec["turns"]):
        expect = t.get("expect", ["proposal"])
        out = {"say": t["say"], "files": t.get("files", []), "expect": expect, "mention": t.get("mention", []),
               "if_question": t.get("if_question"), "answers_previous": t.get("answers_previous", False)}
        line = {"case": spec["id"], "turn": i + 1, "expect": "/".join(expect), "notes": []}
        if t.get("debatable"):
            line["notes"].append("debatable")
        if expect[0] == "proposal":
            new_ids = state.apply(t.get("add", []), t.get("remove", []), t.get("fix"))
            expected = state.expected()
            extra = {}
            for rid, rule in state.rules:
                if rid in new_ids and rule["type"] == "surcharge":
                    extra[rid] = [cost_max_check(expected, rid, solver, prev_orders, line)]
                if rid in new_ids and t.get("lost_sales_guard"):
                    extra[rid] = lost_sales_checks(expected, rule, solver, prev_orders, line)
            if extra:
                expected = state.expected(extra)
            key, entry = solver.solve(expected)
            solver.index[f"{spec['id']}/{i + 1}"] = key
            assert entry.get("orders") is not None, f"{spec['id']} turn {i + 1}: no reference plan ({entry['status']})"
            orders = orders_of(entry)
            res = grade(orders, expected)
            assert res["valid"] and res["all_rules_obeyed"], (spec["id"], i + 1, res["basic_violations"], res["rules"])
            # Does the new rule change the plan? Grade the plan from before against the new expectations.
            before = grade(prev_orders, expected)
            broken = [n for n in new_ids if not before["rules"][n]["obeyed"]]
            line.update(reference=round(res["cost"], 2), status=entry["status"], bound=entry.get("bound"),
                        binding=", ".join(broken) if broken else ("changes data" if expected["data_changes"] != turns_dc(turns)
                                                                     else ("removal" if t.get("remove") and not new_ids else "no")))
            out["after_approval"] = {"new_rules": new_ids, "reference_cost": round(res["cost"], 2), **expected,
                                     "_plan": key}
            prev_orders = orders
        else:
            if t.get("guess"):
                g = state.copy()
                g.apply(**t["guess"])
                out["if_guessed"] = g.expected()
                gres = grade(prev_orders, out["if_guessed"])
                line["notes"].append("plan before the question already obeys the guess" if gres["all_rules_obeyed"]
                                     else "guess differs from the plan before")
            if t.get("prove_infeasible"):
                p = state.copy()
                p.apply(t["prove_infeasible"])
                _, entry = solver.solve(p.expected())
                line["notes"].append(f"infeasible proven: {entry['status']}")
                assert entry["status"] == "INFEASIBLE", f"{spec['id']} turn {i + 1}: expected no plan, got {entry['status']}"
            assert expect[0] == "proposal" or t.get("mention") is not None, "non-proposal turns need mention"
        if t.get("answers_previous"):
            assert i > 0 and spec["turns"][i - 1].get("expect", ["proposal"])[0] != "proposal", "answers_previous needs a question before"
        report.append(line)
        turns.append(out)
    return {"id": spec["id"], "level": spec["level"], "title": spec["title"], "core": False, "turns": turns}


def turns_dc(turns):
    for t in reversed(turns):
        if t.get("after_approval"):
            return t["after_approval"]["data_changes"]
    return {}


def cost_max_check(expected, rid, solver, prev_orders, line):
    """INTERFACE.md: 'A rule that only adds a cost gets a check on the total cost of the plan, set halfway between our
    reference plan and a plan that ignores the rule.'"""
    _, entry = solver.solve(expected)
    ref = grade(orders_of(entry), expected)["cost"]
    ignore = grade(prev_orders, expected)["cost"]
    assert ignore > ref, f"the plan that ignores the fee ({ignore:,.0f}) is not dearer than the reference ({ref:,.0f})"
    value = round((ref + ignore) / 2, 2)
    line["notes"].append(f"cost_max {value:,.0f} (reference {ref:,.0f}, ignoring the fee {ignore:,.0f})")
    return {"type": "cost_max", "value": value}


def lost_sales_checks(expected, rule, solver, prev_orders, line):
    """INTERFACE.md: such rules may 'get a check on the lost sales of a product in one warehouse or more', failing
    a plan that loses clearly more than the reference plan. Our threshold: halfway between the reference plan and
    the plan that ignores the change (only where ignoring it loses more)."""
    _, entry = solver.solve(expected)
    cdata = checker.apply_changes(reference_solve.base_data(), expected["data_changes"])
    pairs = sorted({(c["product"], c["warehouse"]) for c in expected["data_changes"].get("demand", [])})
    out = []
    for p, w in pairs:
        def lost(orders):
            lines, _ = checker.read_orders(cdata, orders)
            sim = checker.simulate(cdata, lines)
            return sum(v for (pp, ww, _), v in sim["lost_sales"].items() if pp == p and ww == w)
        ref, ign = lost(orders_of(entry)), lost(prev_orders)
        if ign > ref:
            value = (ref + ign) // 2
            out.append({"type": "lost_sales_max", "products": [p], "warehouses": [w], "weeks": None, "value": value})
            line["notes"].append(f"lost_sales_max p{p} w{w} {value} (reference {ref}, ignoring {ign})")
        else:
            line["notes"].append(f"no lost-sales check p{p} w{w} (ignoring the change loses {ign}, reference {ref})")
    return out


# ---------------------------------------------------------------- output

def write_case(case):
    for t in case["turns"]:
        if t.get("after_approval"):
            t["after_approval"].pop("_plan", None)
    (EXT / "cases" / f"{case['id']}.json").write_text(dumps(case) + "\n")


def dumps(obj, level=0):
    """Like shared/tools/jsonfmt.py, but a list of short flat lists (check items) goes on one line, as in the kit."""
    pad, inner = " " * level, " " * (level + 1)
    if isinstance(obj, dict):
        if not obj:
            return "{}"
        return "{\n" + ",\n".join(f"{inner}{json.dumps(k, ensure_ascii=False)}: {dumps(v, level + 1)}" for k, v in obj.items()) + "\n" + pad + "}"
    if isinstance(obj, list):
        if all(not isinstance(x, (dict, list)) for x in obj) or all(
                isinstance(x, list) and all(not isinstance(y, (dict, list)) for y in x) for x in obj):
            return json.dumps(obj, ensure_ascii=False)
        return "[\n" + ",\n".join(inner + dumps(x, level + 1) for x in obj) + "\n" + pad + "]"
    return json.dumps(obj, ensure_ascii=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--time", type=float, default=60.0)
    a = ap.parse_args()
    only = set(filter(None, a.only.split(",")))
    documents.write_all(EXT / "documents")
    (EXT / "cases").mkdir(parents=True, exist_ok=True)
    solver = Solver(a.time)
    report = []
    for spec in CASES:
        if only and spec["id"] not in only:
            continue
        print(spec["id"], spec["title"], flush=True)
        case = build_case(spec, solver, report)
        write_case(case)
    if not only:
        # keep only plans that a case uses
        solver.plans = {k: v for k, v in solver.plans.items() if k in solver.used}
        solver.save()
    INDEX.write_text(json.dumps(dict(sorted(solver.index.items())), indent=1))
    (EXT / "reference" / "build_report.json").write_text(json.dumps(report, indent=1))
    print(f"done: {len(report)} turns, {solver.solved} new solves")


if __name__ == "__main__":
    main()
