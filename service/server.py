"""Service: the six calls of INTERFACE.md, the conversation state and the wiring.

Built from the kit's service_skeleton/server.py (kept unchanged for reference).
The service never contains rule logic: it calls parse() (parsing/) and solve()
(solver/) as CONTRACT.md defines them; the flow is CONTRACT.md section 5.

    python service/server.py
"""

import base64
import json
import os
import shutil
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from parsing import parse  # noqa: E402
from solver import solve  # noqa: E402
sys.path.insert(0, str(REPO / "shared"))
import rules  # noqa: E402  (shared/rules.py: validate_rule)

DB_PATH = Path(os.environ.get("DB_PATH", REPO / "data" / "db.sqlite"))
# The original data, so that a reset can restore it.
ORIGINAL_DB_PATH = DB_PATH.with_suffix(".original.sqlite")
PORT = int(os.environ.get("PORT", "8000"))
ANSWER_TYPES = ("proposal", "question", "data_gap", "decline")


def safe_question(reason: str) -> dict:
    """The answer when something went wrong: valid, and it costs at most this rule."""
    return {"type": "question", "text": f"I could not process this message ({reason}). Could you say it differently?"}


def decode_files(files: list) -> list[dict]:
    """POST /message sends base64; parse() gets bytes (CONTRACT.md section 3)."""
    decoded = []
    for f in files or []:
        try:
            decoded.append({"name": f.get("name", ""), "content": base64.b64decode(f.get("content_base64", ""))})
        except Exception:
            traceback.print_exc()
    return decoded


class State:
    """All that the system remembers between calls."""

    def __init__(self):
        self.rules = []          # active rules, with ids, in activation order
        self.pending = None      # `pending` of our last question/data_gap, passed back to parse()
        self.proposal = None     # {"rules": candidate rules, "solution": solve() result, "text": ...}
        self.plan = None         # {"orders", "explanation"} of the ACTIVE rules
        self.cost = None
        self.basic = None
        self.next_id = 1

    def reset(self):
        shutil.copyfile(ORIGINAL_DB_PATH, DB_PATH)
        self.rules, self.pending, self.proposal, self.next_id = [], None, None, 1
        # The plan without rules is always the same, so calculate it only one time.
        if self.basic is None:
            solution = solve([], str(DB_PATH))
            if solution.get("status") != "ok":
                raise RuntimeError(f"no basic plan: {solution.get('reason')}")
            self.basic = solution
        self.plan = {"orders": self.basic["orders"], "explanation": "The basic plan, without rules."}
        self.cost = self.basic.get("cost")

    def apply_ops(self, ops: list) -> list[dict]:
        """Candidate rule list after a proposal's ops. Replace = remove + add (CONTRACT.md section 3).
        New rules get the next free ids; they count only once the proposal is approved."""
        removed = {op.get("rule_id") for op in ops if op.get("op") == "remove"}
        candidate = [r for r in self.rules if r["id"] not in removed]
        next_id = self.next_id
        for op in ops:
            if op.get("op") == "add":
                rule = dict(op["rule"], id=f"R{next_id}")
                next_id += 1
                problems = rules.validate_rule(rule)
                if problems:
                    raise ValueError("; ".join(problems))
                candidate.append(rule)
        return candidate


def handle_message(state: State, text: str, files: list) -> dict:
    # A failed call zeroes the rest of the case, so any error becomes a valid answer.
    state.proposal = None
    pending, state.pending = state.pending, None
    try:
        answer = parse(text, decode_files(files), state.rules, str(DB_PATH), pending)
    except Exception:
        traceback.print_exc()
        return safe_question("the parser failed")
    if answer.get("type") not in ANSWER_TYPES or not isinstance(answer.get("text"), str):
        return safe_question("the parser gave no valid answer")
    if answer["type"] != "proposal":
        state.pending = answer.get("pending")
        return {"type": answer["type"], "text": answer["text"]}
    # Solve now, not on approval: /approve stays instant, and an impossible rule becomes a decline.
    try:
        candidate = state.apply_ops(answer.get("ops") or [])
        solution = solve(candidate, str(DB_PATH))
    except Exception as error:
        traceback.print_exc()
        return {"type": "decline", "text": f"I cannot apply this rule: {error}"}
    if solution.get("status") != "ok":
        return {"type": "decline", "text": f"No plan can follow this rule: {solution.get('reason') or 'the solver found no plan'}."}
    added = sum(1 for op in answer.get("ops") or [] if op.get("op") == "add")
    state.proposal = {"rules": candidate, "solution": solution, "next_id": state.next_id + added}
    return {"type": "proposal", "text": answer["text"]}


def explain(state: State, candidate: list[dict], solution: dict) -> str:
    """What changed in the plan and which rule caused it (the brief requires it)."""
    old_ids = {r["id"] for r in state.rules}
    new_ids = {r["id"] for r in candidate}
    parts = [f"New rule {r['id']}: {r.get('description', r['type'])}" for r in candidate if r["id"] not in old_ids]
    parts += [f"Removed rule {r['id']}: {r.get('description', r['type'])}" for r in state.rules if r["id"] not in new_ids]
    parts += [f"{rid}: {effect}" for rid, effect in (solution.get("rule_effects") or {}).items()]
    if solution.get("cost") is not None and state.cost is not None:
        parts.append(f"Cost {solution['cost']:,.0f} EUR ({solution['cost'] - state.cost:+,.0f} EUR).")
    parts.append(f"{len(solution['orders'])} order lines, {len(candidate)} active rules.")
    return " ".join(parts)


def handle_approve(state: State) -> dict:
    if state.proposal is not None:
        candidate, solution, next_id = (state.proposal[k] for k in ("rules", "solution", "next_id"))
        state.proposal = None
        try:
            explanation = explain(state, candidate, solution)
        except Exception:
            traceback.print_exc()
            explanation = "The plan follows the new rule."
        state.rules, state.cost, state.next_id = candidate, solution.get("cost"), next_id
        state.plan = {"orders": solution["orders"], "explanation": explanation}
    return state.plan


STATE = State()


class Handler(BaseHTTPRequestHandler):
    def reply(self, body: dict, status: int = 200) -> None:
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:
        if self.path == "/health":
            self.reply({"status": "ok"})
        elif self.path == "/plan":
            self.reply(STATE.plan)
        elif self.path == "/rules":
            self.reply({"rules": STATE.rules})
        else:
            self.reply({"error": "unknown path"}, 404)

    def do_POST(self) -> None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                body = {}
        except Exception:
            traceback.print_exc()
            body = {}
        if self.path == "/reset":
            try:
                STATE.reset()
            except Exception:
                traceback.print_exc()
            self.reply({"status": "ok"})
        elif self.path == "/message":
            self.reply(handle_message(STATE, body.get("text", ""), body.get("files", [])))
        elif self.path == "/approve":
            self.reply(handle_approve(STATE))
        else:
            self.reply({"error": "unknown path"}, 404)

    def log_message(self, format: str, *arguments) -> None:
        print(f"{self.command} {self.path}", flush=True)


def main() -> None:
    if not ORIGINAL_DB_PATH.exists():
        shutil.copyfile(DB_PATH, ORIGINAL_DB_PATH)
    print("Calculating the basic plan ...", flush=True)
    STATE.reset()
    print(f"Ready on port {PORT}.", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
