"""Tests of the service's guards, with fake parse() and solve() that hang, crash or return garbage.

    python eval/test_service_guards.py

No HTTP and no real solver: it imports service/server.py, swaps in fakes and calls the handlers.
Checks that every case still gives a valid answer within its budget and that /plan never changes
without /approve.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import textwrap
import time
import types
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "service"))
import server  # noqa: E402
from solve_worker import SolverProcess  # noqa: E402

FAILS = []
ADD = {"op": "add", "rule": {"type": "stock_min", "description": "test rule",
                             "scope": {"products": [1], "warehouses": None, "suppliers": None, "weeks": None},
                             "params": {"days": 10}}}

FAKE_SOLVER = textwrap.dedent('''
    import time, os
    def solve(rules, db_path, time_limit_s=120.0):
        mode = rules[-1].get("description") if rules else ""
        if mode == "hang":
            time.sleep(3600)
        if mode == "crash":
            raise RuntimeError("boom")
        if mode == "die":
            os._exit(1)
        if mode == "nan":
            return {"status": "ok", "orders": [{"SupplierId": 1, "ProductId": 1, "WarehouseId": 1,
                    "OrderWeek": 1, "Quantity": float("nan")}], "cost": float("nan")}
        if mode == "clash" and len(rules) > 1:
            return {"status": "infeasible", "orders": [], "cost": None, "reason": "clash"}
        if mode == "infeasible":
            return {"status": "infeasible", "orders": [], "cost": None, "reason": "too much stock"}
        return {"status": "ok", "orders": [{"SupplierId": 1, "ProductId": 1, "WarehouseId": 1,
                "OrderWeek": 2, "Quantity": 100.0}, {"SupplierId": 1, "ProductId": 2, "WarehouseId": 1,
                "OrderWeek": 2, "Quantity": 0}], "cost": 1000.0, "rule_effects": {}}
''')


def check(name, ok, detail=""):
    print(f"{'ok  ' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        FAILS.append(name)


def valid(a):
    return isinstance(a, dict) and a.get("type") in server.ANSWER_TYPES and isinstance(a.get("text"), str)


def fake_parser(behaviour):
    def parse(text, files, active_rules, db_path, pending=None, history=None):
        if behaviour == "hang":
            time.sleep(3600)
        if behaviour == "crash":
            raise ValueError("parser bug")
        if behaviour == "garbage":
            return ["not", "a", "dict"]
        if behaviour == "question":
            return {"type": "question", "text": "Which warehouse?", "cause": {"mention": ["Hamburg", "warehouse"]},
                    "pending": {"original_text": text}}
        rule = dict(ADD["rule"], description=behaviour.split(":")[-1])  # "solver:<mode>" tells the fake solver
        return {"type": "proposal", "text": "I understood.", "ops": [{"op": "add", "rule": rule}]}
    return parse


def main():
    tmp = Path(tempfile.mkdtemp())
    (tmp / "solver").mkdir()
    (tmp / "solver" / "__init__.py").write_text("from .solve import solve\n")
    (tmp / "solver" / "solve.py").write_text(FAKE_SOLVER)
    shutil.copyfile(REPO / "data" / "db.sqlite", tmp / "db.sqlite")
    server.DB_PATH = tmp / "db.sqlite"
    server.ORIGINAL_DB = server.original_db_path()
    server.PARSE_TIMEOUT_S = 2
    server.SOLVE_TIME_LIMIT_S = 1
    server.SOLVE_GRACE_S = 2
    state = server.State()
    state.basic = {"status": "ok", "orders": [{"SupplierId": 1, "ProductId": 1, "WarehouseId": 1,
                                                "OrderWeek": 1, "Quantity": 5}], "cost": 10.0}
    state.solver = SolverProcess(str(tmp))
    state.reset()
    basic_plan = state.plan

    fake = types.ModuleType("parsing")
    sys.modules["parsing"] = fake
    for behaviour, expect in [("hang", "question"), ("crash", "question"), ("garbage", "question"),
                              ("solver:hang", "decline"), ("solver:crash", "decline"), ("solver:die", "decline"),
                              ("solver:nan", "decline"), ("solver:infeasible", "decline"), ("solver:ok", "proposal")]:
        fake.parse = fake_parser(behaviour)
        if behaviour == "solver:ok":
            # The fake solver's toy plans would fail the real grader (they meet no demand); from here on this test
            # is about the guards, so grading says "passes". The grader path is tested in eval/test_solver_switch.py.
            server.solver_loader.plan_check = lambda *a, **k: (True, 10.0, [])
        started = time.monotonic()
        answer = server.handle_message(state, "a rule", [])
        took = time.monotonic() - started
        check(f"{behaviour} -> {expect}", valid(answer) and answer["type"] == expect and took < 15,
              f"({took:.1f} s) {answer}")
        check(f"{behaviour}: plan unchanged before approve", state.plan == basic_plan)

    plan = server.handle_approve(state)
    check("approve activates", plan["orders"] == [{"SupplierId": 1, "ProductId": 1, "WarehouseId": 1,
                                                   "OrderWeek": 2, "Quantity": 100}] and len(state.rules) == 1,
          str(plan)[:200])
    check("ids", state.rules[0]["id"] == "R1" and state.history[0]["ops"][0]["rule"]["id"] == "R1")
    check("approve twice keeps plan", server.handle_approve(state) == plan)

    # replace = remove + add: the new rule gets R2, never R1 again
    fake.parse = lambda *a, **k: {"type": "proposal", "text": "Replace.", "ops": [
        {"op": "remove", "rule_id": "R1"}, {"op": "add", "rule": dict(ADD["rule"], description="ok")}]}
    server.handle_message(state, "replace it", [])
    server.handle_approve(state)
    check("replace gives R2", [r["id"] for r in state.rules] == ["R2"], str([r["id"] for r in state.rules]))
    # undo: re-add R1 with its old id, remove R2
    old = state.history[-1]["ops"]
    fake.parse = lambda *a, **k: {"type": "proposal", "text": "Undo.", "ops": server.rules.invert_ops({"ops": old})}
    server.handle_message(state, "undo", [])
    server.handle_approve(state)
    check("undo restores R1", [r["id"] for r in state.rules] == ["R1"], str([r["id"] for r in state.rules]))
    # removing an unknown rule is a decline, not a crash
    fake.parse = lambda *a, **k: {"type": "proposal", "text": "x", "ops": [{"op": "remove", "rule_id": "R9"}]}
    check("remove unknown -> decline", server.handle_message(state, "drop R9", [])["type"] == "decline")
    # remove the last rule -> basic plan without solving
    fake.parse = lambda *a, **k: {"type": "proposal", "text": "x", "ops": [{"op": "remove", "rule_id": "R1"}]}
    server.handle_message(state, "drop R1", [])
    check("remove all -> basic plan", server.handle_approve(state)["orders"] == basic_plan["orders"])

    # question: the mention words are appended, files come back with the answer
    seen = {}
    fake.parse = fake_parser("question")
    answer = server.handle_message(state, "keep 20 days", [{"name": "a.txt", "content_base64": "aGVsbG8="}])
    check("mention appended", "Hamburg" in answer["text"], answer["text"])

    def capture(text, files, active, db, pending=None, history=None):
        seen.update(files=files, pending=pending)
        return {"type": "decline", "text": "no"}
    fake.parse = capture
    answer = server.handle_message(state, "   ", [])
    check("empty answer keeps the open question", answer["type"] == "question" and state.pending is not None
          and state.pending_files, str(answer))
    server.handle_message(state, "Hamburg", [])
    check("files passed again with the answer", seen["files"] and seen["files"][0]["content"] == b"hello")
    check("pending passed back", seen["pending"] == {"original_text": "keep 20 days"})

    # v0.5: infeasible only together with an active rule -> question naming it; impossible alone -> decline
    state.reset()
    fake.parse = fake_parser("solver:ok")
    server.handle_message(state, "first", [])
    server.handle_approve(state)
    fake.parse = fake_parser("solver:clash")
    answer = server.handle_message(state, "clashing", [])
    check("clash -> question naming R1", answer["type"] == "question" and "R1" in answer["text"], str(answer))
    check("clash: literal reading replaces R1", state.pending["literal_ops"][0] == {"op": "remove", "rule_id": "R1"})
    state.reset()
    answer = server.handle_message(state, "clashing alone", [])
    check("clash with nothing active -> proposal", answer["type"] == "proposal", str(answer))
    fake.parse = fake_parser("solver:infeasible")
    server.handle_message(state, "x", [])
    answer = server.handle_message(state, "impossible", [])
    check("impossible alone -> decline", answer["type"] == "decline", str(answer))

    state.reset()
    check("reset clears", state.rules == [] and state.history == [] and state.next_id == 1 and state.plan == basic_plan)
    state.solver.stop()
    print(f"\n{len(FAILS)} failed")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
