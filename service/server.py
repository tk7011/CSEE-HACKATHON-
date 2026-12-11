"""Service: the six calls of INTERFACE.md, the conversation state and the wiring.

Built from the kit's service_skeleton/server.py (kept unchanged for reference).
The service never contains rule logic: it calls parse() (parsing/) and solve()
(solver/) through Contract 2 in CONTRACT.md.

    python service/server.py
"""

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

DB_PATH = Path(os.environ.get("DB_PATH", REPO / "data" / "db.sqlite"))
# The original data, so that a reset can restore it.
ORIGINAL_DB_PATH = DB_PATH.with_suffix(".original.sqlite")
PORT = int(os.environ.get("PORT", "8000"))
ANSWER_TYPES = ("proposal", "question", "data_gap", "decline")


class State:
    """All that the system remembers between calls."""

    def __init__(self):
        self.rules = []
        self.pending_proposal = None
        self.plan = None
        self.basic_plan = None

    def reset(self):
        shutil.copyfile(ORIGINAL_DB_PATH, DB_PATH)
        self.rules, self.pending_proposal = [], None
        # The plan without rules is always the same, so calculate it only one time.
        if self.basic_plan is None:
            self.basic_plan = solve([], str(DB_PATH))
        self.plan = self.basic_plan


def handle_message(state: State, text: str, files: list) -> dict:
    # A failed call zeroes the rest of the case, so any error becomes a valid answer.
    state.pending_proposal = None
    try:
        answer = parse(text, files, state.rules, str(DB_PATH))
    except Exception:
        traceback.print_exc()
        return {"type": "question", "text": "I could not process this message. Could you say it differently?"}
    if answer.get("type") not in ANSWER_TYPES or not isinstance(answer.get("text"), str):
        return {"type": "question", "text": "I could not process this message. Could you say it differently?"}
    if answer["type"] == "proposal":
        state.pending_proposal = answer.get("rule")
    return {"type": answer["type"], "text": answer["text"]}


def handle_approve(state: State) -> dict:
    if state.pending_proposal is not None:
        rules = state.rules + [state.pending_proposal]
        state.pending_proposal = None
        try:
            state.plan = solve(rules, str(DB_PATH))
            state.rules = rules
        except Exception:
            traceback.print_exc()
            # Keep the last good plan: a reply without "orders" would zero the rest of the case.
            return {"orders": state.plan["orders"], "explanation": "The new rule could not be applied; the plan is unchanged."}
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
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        if self.path == "/reset":
            STATE.reset()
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
