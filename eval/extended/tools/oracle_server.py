"""A fake service that gives the EXPECTED answer to every turn of a case folder (evaluation tooling only).

It proves that a case folder is consistent end to end through the real tests/run_tests.py: the expected reply
types, the mention words, the answers_previous chain, the attachments and the reference plans. A correct folder
scores 100% (every reference plan obeys its checks and costs exactly its reference cost).

    python eval/extended/tools/oracle_server.py --port 8799 &
    python tests/run_tests.py --url http://localhost:8799 --cases eval/extended/cases --report /tmp/oracle.json
    python eval/run_eval.py --url http://localhost:8799 --set extended-reworded --no-log    # the rewordings too

It knows the cases by their messages, so it only works for the folder it was started with (default:
eval/extended/cases, plans from eval/extended/reference/).
"""

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

EXT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(EXT / "tools"))
from rewords import REWORDS  # noqa: E402

ORIGINAL_OF = {w: original for original, *words in REWORDS.values() for w in words}


def load(cases_dir: Path):
    plans = json.loads((EXT / "reference" / "plans.json").read_text())
    index = json.loads((EXT / "reference" / "index.json").read_text())
    cases = [json.loads(p.read_text()) for p in sorted(cases_dir.glob("*.json"))]

    def orders(key):
        return [{"SupplierId": s, "ProductId": p, "WarehouseId": w, "OrderWeek": wk, "Quantity": q}
                for s, p, w, wk, q in plans[key]["orders"]]

    return cases, {k: orders(v) for k, v in index.items()}


class Oracle:
    def __init__(self, cases, plans):
        self.cases, self.plans = cases, plans
        self.reset()

    def reset(self):
        self.case, self.turn, self.pending = None, -1, None
        self.plan = self.plans["basic"]

    def find(self, text):
        """The (case, turn index) this message belongs to: the next turn of the current case, else a first turn.
        A rewording from rewords.py counts as its original."""
        text = ORIGINAL_OF.get(text, text)
        if self.case is not None:
            for i in range(self.turn + 1, len(self.case["turns"])):
                if self.case["turns"][i]["say"] == text:
                    return self.case, i
        for case in self.cases:
            if case["turns"][0]["say"] == text:
                return case, 0
        return None, None

    def message(self, text):
        case, i = self.find(text)
        if case is None:
            return {"type": "decline", "text": "oracle: unknown message"}
        self.case, self.turn = case, i
        turn = case["turns"][i]
        kind = turn["expect"][0]
        words = " ".join(group[0] for group in turn["mention"])
        if kind == "proposal":
            self.pending = self.plans[f"{case['id']}/{i + 1}"]
            return {"type": "proposal", "text": "oracle proposal"}
        return {"type": kind, "text": f"oracle {kind}: {words}".strip()}

    def approve(self):
        if self.pending is not None:
            self.plan, self.pending = self.pending, None
        return {"orders": self.plan, "explanation": "oracle: reference plan of this turn"}


def serve(port, oracle):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, body):
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/health":
                self._send({"status": "ok"})
            elif self.path == "/plan":
                self._send({"orders": oracle.plan, "explanation": "oracle"})
            elif self.path == "/rules":
                self._send({"rules": []})
            else:
                self.send_error(404)

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            if self.path == "/reset":
                oracle.reset()
                self._send({"status": "ok"})
            elif self.path == "/message":
                self._send(oracle.message(body.get("text", "")))
            elif self.path == "/approve":
                self._send(oracle.approve())
            else:
                self.send_error(404)

        def log_message(self, *args):
            pass

    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8799)
    ap.add_argument("--cases", default=str(EXT / "cases"))
    a = ap.parse_args()
    cases, plans = load(Path(a.cases))
    print(f"oracle: {len(cases)} cases on port {a.port}", file=sys.stderr, flush=True)
    serve(a.port, Oracle(cases, plans))
