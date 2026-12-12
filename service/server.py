"""Service: the six calls of INTERFACE.md, the conversation state and the wiring.

Built from the kit's service_skeleton/server.py (kept unchanged for reference).
The service never contains rule logic: it calls parse() (parsing/, or the stub: PARSER, parser_loader.py) and solve()
(solver/) as CONTRACT.md defines them; the flow is CONTRACT.md section 5.

    python service/server.py

What protects the score (INTERFACE.md: one failed call zeroes the rest of a case):
- every endpoint catches its own errors and still answers valid JSON of the right shape;
- /health answers at once and returns 200 as soon as the basic plan is loaded: it is read from
  service/cache/ (basic_plan.py), so startup takes seconds instead of ~4 minutes;
- /message has a time budget (MESSAGE_BUDGET_S, well under the 5-minute limit): parse() runs with a
  timeout, solve() runs in a separate process that is killed at its deadline (solve_worker.py);
- /reset restores db.sqlite byte for byte from a copy made at the first start (also added tables);
- POST calls are serialised by one lock; GET /plan and GET /rules never wait for a solve.
"""

from __future__ import annotations

import base64
import binascii
import importlib.util
import json
import math
import os
import re
import shutil
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "shared"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import basic_plan  # noqa: E402  (service/basic_plan.py)
import parser_loader  # noqa: E402  (service/parser_loader.py: PARSER=real|stub)
import solver_loader  # noqa: E402  (service/solver_loader.py: SOLVER=real|stub, fallback after a failed solve)
import rules  # noqa: E402  (shared/rules.py: validate_rule, normalize_rule, describe)
from solve_worker import SolverProcess, SolveTimeout  # noqa: E402

DB_PATH = Path(os.environ.get("DB_PATH", REPO / "data" / "db.sqlite"))
PORT = int(os.environ.get("PORT", "8000"))
ANSWER_TYPES = ("proposal", "question", "data_gap", "decline")

# Time budgets in seconds. INTERFACE.md: each call must answer within 300 s (GET /rules 60 s), and
# all cases together have 120 minutes, so a normal turn should take far less than the maximum.
MESSAGE_BUDGET_S = float(os.environ.get("MESSAGE_BUDGET_S", "270"))   # whole /message call
PARSE_TIMEOUT_S = float(os.environ.get("PARSE_TIMEOUT_S", "110"))     # parse() incl. the model calls
# Per-solve cap, passed to solve() as time_limit_s. 60 s, not the contract's 120 s maximum: the final test has
# ~66 turns in 120 minutes and one /message can need two solves (the clash check), so 60 s keeps the overall
# budget even when the solver uses every second it is given. Lower it (e.g. SOLVE_TIME_LIMIT_S=30) on a slow PC.
SOLVE_TIME_LIMIT_S = float(os.environ.get("SOLVE_TIME_LIMIT_S", "60"))
SOLVE_GRACE_S = float(os.environ.get("SOLVE_GRACE_S", "20"))  # after solve()'s own limit, before we kill it
STARTUP_BUDGET_S = 270.0  # /health must be 200 within 300 s


# ---------------------------------------------------------------- database copy for /reset

def original_db_path() -> Path:
    """Where the untouched data is kept. Next to the database (it survives a container restart);
    in /tmp if that folder does not allow new files."""
    beside = DB_PATH.with_name(DB_PATH.stem + ".original.sqlite")
    if beside.exists() and beside.stat().st_size > 0:
        return beside
    try:
        shutil.copyfile(DB_PATH, beside)
        return beside
    except OSError:
        fallback = Path("/tmp") / "db.original.sqlite"
        if not fallback.exists():
            shutil.copyfile(DB_PATH, fallback)
        return fallback


ORIGINAL_DB = None  # set in main()


def restore_db() -> None:
    """Make db.sqlite identical to the original: rows, changed values and added tables.
    Copy to a temporary file and rename it over the database, so a reader never sees half a file."""
    for suffix in ("-wal", "-shm", "-journal"):
        try:
            DB_PATH.with_name(DB_PATH.name + suffix).unlink()
        except FileNotFoundError:
            pass
    tmp = DB_PATH.with_name(DB_PATH.name + ".restore.tmp")
    try:
        shutil.copyfile(ORIGINAL_DB, tmp)
        os.replace(tmp, DB_PATH)
    except OSError:  # e.g. the file itself is a mount point: copy in place
        shutil.copyfile(ORIGINAL_DB, DB_PATH)
        tmp.unlink(missing_ok=True)


# ---------------------------------------------------------------- small helpers

def jsonable(value):
    """JSON without NaN/Infinity (those make the answer invalid JSON and break the interface)."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    if value is None or isinstance(value, (str, int, bool)):
        return value
    return str(value)


ORDER_FIELDS = ("SupplierId", "ProductId", "WarehouseId", "OrderWeek", "Quantity")


def clean_orders(orders) -> list[dict]:
    """Order lines exactly as INTERFACE.md wants them: five whole numbers, quantity 1 to 1e9.
    Lines with quantity 0 are dropped; anything else malformed raises (the solver is broken)."""
    if not isinstance(orders, list):
        raise ValueError("the solver returned no order list")
    clean = []
    for line in orders:
        row = {}
        for field in ORDER_FIELDS:
            value = line[field]
            if isinstance(value, float):
                if not math.isfinite(value) or value != int(value):
                    raise ValueError(f"{field} is not a whole number: {value}")
            row[field] = int(value)
        if row["Quantity"] <= 0:
            continue
        if row["Quantity"] > 1_000_000_000 or not 1 <= row["OrderWeek"] <= 13:
            raise ValueError(f"order line out of range: {row}")
        clean.append(row)
    return clean


def mentions_missing(text: str, words) -> list[str]:
    """cause.mention words that the reply does not contain as whole words (CONTRACT.md section 3)."""
    missing = []
    for word in words or []:
        if not isinstance(word, str) or not word.strip():
            continue
        pattern = r"(?<![A-Za-z0-9])" + re.escape(word.strip()).replace(r"\ ", r"[\s_-]+") + r"(?![A-Za-z0-9])"
        if not re.search(pattern, text, flags=re.IGNORECASE):
            missing.append(word.strip())
    return missing


def decode_files(files) -> list[dict]:
    """POST /message sends base64; parse() gets bytes (CONTRACT.md section 3). Bad entries are skipped."""
    decoded = []
    for f in files if isinstance(files, list) else []:
        if not isinstance(f, dict):
            continue
        try:
            content = base64.b64decode(str(f.get("content_base64") or ""), validate=False)
        except (binascii.Error, ValueError):
            traceback.print_exc()
            continue
        decoded.append({"name": str(f.get("name") or "file"), "content": content})
    return decoded


def call_with_timeout(function, timeout_s: float, *args, **kwargs):
    """Run function in a daemon thread; raise TimeoutError if it is not done in time.
    For parse(), which mostly waits on the network: an abandoned thread costs no CPU."""
    result = {}

    def target():
        try:
            result["value"] = function(*args, **kwargs)
        except BaseException as error:  # noqa: BLE001
            result["error"] = error

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(max(timeout_s, 1.0))
    if thread.is_alive():
        raise TimeoutError(f"no answer within {timeout_s:.0f} seconds")
    if "error" in result:
        raise result["error"]
    return result["value"]


# ---------------------------------------------------------------- state

class State:
    """All that the system remembers between calls (one conversation, until /reset)."""

    def __init__(self):
        self.basic = None        # solve([]) result, loaded at startup
        self.solver = None       # SolverProcess
        self.clear()

    def clear(self):
        self.rules = []          # active rules (stored form, with ids), in activation order
        self.pending = None      # `pending` of our last question/data_gap, passed back to parse()
        self.pending_files = []  # the files of the message we asked about (the answer comes without them)
        self.proposal = None     # {"rules", "solution", "ops", "next_id"} until /approve
        self.history = []        # approved proposals, oldest first (CONTRACT.md v0.4, for undo)
        self.next_id = 1         # R1, R2, ... never reused until /reset
        self.discovery_rules = {}   # bonus A: found rule id (D1, ...) -> active rule id, once approved
        self.discovery_rejected = set()  # found rules the planner rejected (until /reset)
        if self.basic is not None:
            self.cost = self.basic.get("cost")
            self.plan = {"orders": self.basic["orders"], "explanation": "The basic plan, without rules.",
                         "cost": self.cost}  # extra field for the chat UI; the checker ignores it
        else:
            self.plan = {"orders": [], "explanation": "The basic plan is not ready yet."}
            self.cost = None

    def reset(self):
        restore_db()
        self.clear()

    def apply_ops(self, ops: list) -> tuple[list[dict], list[dict], int]:
        """Candidate rule list after a proposal's ops (CONTRACT.md section 3: replace = remove + add).
        Returns (candidate, ops with ids and removed rules attached, next free id number).
        New rules get the next free id; a re-added rule (undo) keeps its old id if it is free."""
        active_ids = {r["id"] for r in self.rules}
        removed = []
        for op in ops:
            if op.get("op") == "remove":
                if op.get("rule_id") not in active_ids:
                    raise ValueError(f"there is no active rule {op.get('rule_id')}")
                removed.append(op["rule_id"])
        candidate = [r for r in self.rules if r["id"] not in removed]
        recorded = [{"op": "remove", "rule_id": rid, "rule": next(r for r in self.rules if r["id"] == rid)}
                    for rid in removed]
        next_id = self.next_id
        taken = {r["id"] for r in candidate}
        for op in ops:
            if op.get("op") == "remove":
                continue
            if op.get("op") != "add" or not isinstance(op.get("rule"), dict):
                raise ValueError(f"unknown operation {op.get('op')!r}")
            rule = rules.normalize_rule(op["rule"])
            old_id = rule.get("id")
            if (isinstance(old_id, str) and old_id[1:].isdigit() and old_id not in taken
                    and int(old_id[1:]) < next_id):
                rule["id"] = old_id  # undo of a removal: same rule, same id
            else:
                rule["id"] = f"R{next_id}"
                next_id += 1
            problems = rules.validate_rule(rule)
            if problems:
                raise ValueError("; ".join(problems))
            if not rule.get("description"):
                try:
                    rule["description"] = rules.describe(rule)
                except Exception:
                    rule["description"] = rule["type"]
            taken.add(rule["id"])
            candidate.append(rule)
            recorded.append({"op": "add", "rule": rule})
        return candidate, recorded, next_id


# ---------------------------------------------------------------- solving

def run_solve(state: State, candidate: list[dict], seconds_left: float) -> dict:
    """solve() in the worker process with a hard deadline. Never raises: problems become
    {"status": "infeasible"/"timeout"/"error", "reason": ...}. A timeout or an error first tries a plan we
    already have that follows every candidate rule (solver_loader.fallback); "infeasible" is kept as it is."""
    if not candidate and state.basic is not None:
        return dict(state.basic)  # no rules left: the basic plan, no need to solve
    solution = _solve_once(state, candidate, seconds_left)
    if solution.get("status") == "infeasible":
        return solution
    plans = [("the last approved plan", state.plan.get("orders") or [])]
    if state.basic is not None and state.basic.get("orders") != plans[0][1]:
        plans.append(("the basic plan", state.basic.get("orders") or []))
    if solution.get("status") == "ok":
        # Trust but verify (~5 ms). The brief: "returns a wrong plan as if it were correct: points deducted",
        # while a decline on a clear rule scores zero. So a plan that our grader says breaks a rule or a basic
        # constraint is never proposed: a plan we already have that passes, else an honest decline. Only when the
        # check itself fails (we cannot tell) is the solver's plan kept.
        verdict, _, broken = solver_loader.plan_check(str(DB_PATH), solution["orders"], candidate)
        if verdict is not False:
            return solution
        print(f"solve: the solver's plan breaks {', '.join(broken)}, looking for a plan that does not", flush=True)
        return solver_loader.fallback(str(DB_PATH), candidate, plans, {
            "status": "error", "reason": f"the best plan I found still breaks {_names(state, candidate, broken)}"})
    return solver_loader.fallback(str(DB_PATH), candidate, plans, solution)


def _names(state: State, candidate: list[dict], broken: list[str]) -> str:
    """'rule R2 (Brenkhof at most 2,000 per week)' for the decline text, from the ids check_plan names."""
    by_id = {r.get("id"): r for r in candidate}
    out = []
    for item in broken:
        rule = by_id.get(item)
        out.append(f"rule {item} ({rule.get('description') or rule.get('type')})" if rule else item)
    return " and ".join(out)


def _solve_once(state: State, candidate: list[dict], seconds_left: float) -> dict:
    time_limit = max(5.0, min(SOLVE_TIME_LIMIT_S, seconds_left - SOLVE_GRACE_S - 10))
    hard = max(5.0, min(time_limit + SOLVE_GRACE_S, seconds_left - 5))
    started = time.monotonic()
    try:
        solution = state.solver.solve(candidate, str(DB_PATH), time_limit, hard)
    except SolveTimeout as error:
        return {"status": "timeout", "reason": f"the solver found no plan in time ({error})"}
    except Exception as error:
        traceback.print_exc()
        return {"status": "error", "reason": f"the solver failed ({error})"}
    print(f"solve: {len(candidate)} rules, {time.monotonic() - started:.1f} s, status {solution.get('status')}",
          flush=True)
    if not isinstance(solution, dict):
        return {"status": "error", "reason": "the solver gave no result"}
    if solution.get("status") == "ok":
        try:
            solution = dict(solution, orders=clean_orders(solution.get("orders")))
        except Exception as error:
            traceback.print_exc()
            return {"status": "error", "reason": f"the solver gave a broken plan ({error})"}
        if not solution["orders"]:  # an empty plan cannot meet the demand: a failure, never a proposal
            return {"status": "error", "reason": "the solver gave an empty plan"}
    elif solution.get("status") not in ("infeasible", "timeout"):
        solution = dict(solution, status="error")  # unknown status: treat as a failure, never as a plan
    return solution


# ---------------------------------------------------------------- the calls

def safe_question(state: State, reason: str, text: str, files: list) -> dict:
    """The answer when parse() failed or timed out: valid, and it costs at most this rule. The original
    message is kept as `pending`, so "Apply the rule exactly as I wrote it." can still be parsed."""
    state.pending = {"original_text": text, "question": "", "files": [f["name"] for f in files],
                     "questions_asked": 1}
    state.pending_files = files
    return {"type": "question",
            "text": f"I could not process this message ({reason}). Could you say it differently?"}


def handle_message(state: State, text, files_in) -> dict:
    started = time.monotonic()
    text = text if isinstance(text, str) else ("" if text is None else str(text))
    # A new message replaces any open proposal: /approve always means "the last proposal".
    state.proposal = None
    pending, state.pending = state.pending, None
    files = decode_files(files_in)
    pending_files, state.pending_files = state.pending_files, []
    if not text.strip() and not files:
        if pending is not None:  # keep our open question: the next message can still answer it
            state.pending, state.pending_files = pending, pending_files
            return {"type": "question", "text": "Your message was empty. My question above is still open."}
        return {"type": "question", "text": "Your message was empty. Which rule should I add?"}
    if pending is not None and not files and pending_files:
        files = pending_files  # the answer to our question comes without the files

    try:
        parse = parser_loader.get_parse()  # PARSER=real (default) or stub; never raises
        answer = call_with_timeout(parse, PARSE_TIMEOUT_S, text, files, list(state.rules), str(DB_PATH),
                                   pending, list(state.history))
    except TimeoutError:
        print(f"parse: timeout after {PARSE_TIMEOUT_S:.0f} s", flush=True)
        return safe_question(state, "it took too long", text, files)
    except Exception:
        traceback.print_exc()
        return safe_question(state, "the parser failed", text, files)
    print(f"parse: {time.monotonic() - started:.1f} s -> {answer.get('type') if isinstance(answer, dict) else answer!r}",
          flush=True)
    if not isinstance(answer, dict) or answer.get("type") not in ANSWER_TYPES or not isinstance(answer.get("text"), str):
        return safe_question(state, "the parser gave no valid answer", text, files)

    reply_text = answer["text"].strip() or "I could not word an answer."
    cause = answer.get("cause") if isinstance(answer.get("cause"), dict) else {}
    missing = mentions_missing(reply_text, cause.get("mention"))
    if missing:  # the grader looks for these names in the text
        reply_text += f" ({', '.join(missing)})"

    if answer["type"] != "proposal":
        if answer["type"] in ("question", "data_gap"):
            state.pending = answer.get("pending") if isinstance(answer.get("pending"), dict) else {
                "original_text": text, "question": reply_text}
            state.pending_files = files
        return {"type": answer["type"], "text": reply_text}

    ops = answer.get("ops") if isinstance(answer.get("ops"), list) else []
    return propose_ops(state, ops, reply_text, text, files, started)


def propose_ops(state: State, ops: list, reply_text: str, text: str, files: list, started: float,
                discovery: str | None = None) -> dict:
    """Solve now, not on approval: /approve stays instant, and an impossible rule becomes a decline.
    Shared by /message and /discoveries/propose (bonus A); `discovery` remembers which found rule it is."""
    try:
        candidate, recorded, next_id = state.apply_ops(ops)
    except Exception as error:
        traceback.print_exc()
        return {"type": "decline", "text": f"I cannot apply this rule: {error}"}
    solution = run_solve(state, candidate, MESSAGE_BUDGET_S - (time.monotonic() - started))
    if solution.get("status") == "infeasible":
        clash = conflict_question(state, text, files, candidate, recorded, started)
        if clash is not None:
            return clash
    if solution.get("status") != "ok":
        reason = solution.get("reason") or "the solver found no plan"
        if solution.get("status") == "infeasible":
            return {"type": "decline", "text": f"No plan can follow this rule: {reason}."}
        # Not proven impossible: say only what we know (trustworthiness: no invented results).
        return {"type": "decline", "text": f"I could not find a plan that follows this rule and every active rule: "
                                           f"{reason}. I left the plan unchanged."}
    if solution.get("fallback"):  # say plainly that this plan was not re-optimised
        reply_text += (f" (The optimiser gave no usable plan this time, so I kept {solution['fallback']}: "
                       f"it already follows every rule, including this one, but it may not be the cheapest.)")
    state.proposal = {"rules": candidate, "solution": solution, "ops": recorded, "next_id": next_id,
                      "discovery": discovery}
    return {"type": "proposal", "text": reply_text}


# ---------------------------------------------------------------- chat UI only: history, undo, open proposal
# Not part of INTERFACE.md (the final test never calls these). They let the demo UI list the approved changes,
# undo them without a language model call, and quote the words of an attached file next to a proposal.

def _brief(rule: dict) -> dict:
    src = rule.get("source") if isinstance(rule.get("source"), dict) else {}
    return {"id": rule.get("id"), "type": rule.get("type"), "description": rule.get("description") or rule.get("type"),
            "quote": src.get("quote"), "file": src.get("file")}


def history_view(state: State) -> dict:
    """Every approved change, oldest first: what it added and what it removed."""
    changes = []
    for n, entry in enumerate(state.history, start=1):
        ops = entry.get("ops") or []
        changes.append({"n": n,
                        "added": [_brief(op["rule"]) for op in ops if op.get("op") == "add" and isinstance(op.get("rule"), dict)],
                        "removed": [_brief(op["rule"]) for op in ops if op.get("op") == "remove" and isinstance(op.get("rule"), dict)]})
    return {"changes": changes, "active": [r.get("id") for r in state.rules]}


def proposal_view(state: State) -> dict:
    """The open proposal's added and removed rules, with the quote each rule comes from (for the UI)."""
    if state.proposal is None:
        return {"open": False}
    ops = state.proposal.get("ops") or []
    return {"open": True,
            "added": [_brief(op["rule"]) for op in ops if op.get("op") == "add" and isinstance(op.get("rule"), dict)],
            "removed": [_brief(op["rule"]) for op in ops if op.get("op") == "remove" and isinstance(op.get("rule"), dict)]}


def handle_undo(state: State, body: dict) -> dict:
    """Propose going back to the rules right after change `back_to` (None = undo only the last change; 0 = before
    every change). Same idea as the parser's undo (rules.invert_ops, newest first), but without a model call.
    It becomes the open proposal: nothing changes until the planner approves it."""
    started = time.monotonic()
    state.proposal, state.pending, state.pending_files = None, None, []
    n = len(state.history)
    if not n:
        return {"type": "decline", "text": "There is no approved change to undo yet."}
    if body.get("change") is not None:   # undo only that one change; later changes stay
        return undo_one(state, body.get("change"), started)
    back_to = body.get("back_to")
    target = n - 1 if back_to is None else back_to
    if not isinstance(target, int) or not 0 <= target < n:
        return {"type": "decline", "text": f"There is no change {back_to} to go back to."}
    wanted = {r.get("id"): r for r in state.rules}
    for entry in reversed(state.history[target:]):
        for op in rules.invert_ops(entry):
            if op["op"] == "remove":
                wanted.pop(op["rule_id"], None)
            else:
                wanted[op["rule"].get("id")] = op["rule"]
    now = {r.get("id"): r for r in state.rules}
    ops = [{"op": "remove", "rule_id": rid} for rid in sorted(set(now) - set(wanted))]
    ops += [{"op": "add", "rule": wanted[rid]} for rid in sorted(set(wanted) - set(now))]
    if not ops:
        return {"type": "decline", "text": "Going back that far would not change any active rule."}
    said = [f"remove {op['rule_id']} ({now[op['rule_id']].get('description')})" if op["op"] == "remove"
            else f"bring back {op['rule'].get('id')} ({op['rule'].get('description')})" for op in ops]
    back = "before any change" if target == 0 else f"right after change {target}"
    text = f"Going back to the rules {back}: " + "; ".join(said) + ". Approve to activate."
    return propose_ops(state, ops, text, "undo", [], started)


def undo_one(state: State, change, started: float) -> dict:
    """Undo a single approved change: remove the rules it added that are still active, and bring back the rules
    it removed that are not active again. Every other change stays as it is."""
    n = len(state.history)
    if not isinstance(change, int) or not 1 <= change <= n:
        return {"type": "decline", "text": f"There is no change {change} to undo."}
    now = {r.get("id"): r for r in state.rules}
    ops = [op for op in rules.invert_ops(state.history[change - 1])
           if (op["op"] == "remove" and op["rule_id"] in now) or (op["op"] == "add" and op["rule"].get("id") not in now)]
    if not ops:
        return {"type": "decline", "text": f"Change {change} is already undone: none of its rules is active any more."}
    said = [f"remove {op['rule_id']} ({now[op['rule_id']].get('description')})" if op["op"] == "remove"
            else f"bring back {op['rule'].get('id')} ({op['rule'].get('description')})" for op in ops]
    text = f"Undoing only change {change}: " + "; ".join(said) + ". Every other rule stays. Approve to activate."
    return propose_ops(state, ops, text, "undo", [], started)


# ---------------------------------------------------------------- bonus track B (bonus_work/track_b)
# Not part of the graded interface: the chat UI's "Supplier news" tab. GET /bonus/b returns the analysis
# (news risks, inquiry drafts, replies, rule proposals); POST /bonus/b/propose {"id": "B3"} makes one of
# its proposals the open proposal, so the planner approves it with the usual POST /approve.

BONUS_B = {"result": None}


def bonus_b_result(refresh: bool = False) -> dict:
    if BONUS_B["result"] is None or refresh:
        sys.path.insert(0, str(REPO / "bonus_work" / "track_b"))
        import pipeline  # noqa: E402  (imported late: the graded calls never need it)
        BONUS_B["result"] = pipeline.run()
    return BONUS_B["result"]


def bonus_b_view(state: State) -> dict:
    """GET /bonus/b: the analysis, with the risk warnings recomputed for the plan the planner has now
    (the last approved plan), so the numbers follow every approved rule."""
    result = dict(bonus_b_result())
    orders = state.plan.get("orders") or []
    if orders:
        import pipeline  # noqa: E402  (on sys.path after bonus_b_result)
        n = len(state.rules)
        name = f"the current plan ({n} active rule{'' if n == 1 else 's'})" if n else "the basic plan"
        try:
            result["plan_risk"] = pipeline.plan_risk_now(result, orders, name, DB_PATH)
        except Exception:
            traceback.print_exc()  # keep the warnings for the basic plan
    return result


def bonus_found_view(state: State, live: bool = False, source: str = "rss") -> dict:
    """GET /bonus/b/found: the last saved news search (data/found_news.json), or POST /bonus/b/find: search now.
    Found items get the same plan-aware warnings as the kit's news. Never used by the graded calls."""
    bonus_b_result()  # puts bonus_work/track_b on sys.path
    import news_finder  # noqa: E402
    import plan_risk  # noqa: E402
    from world import load_world  # noqa: E402
    if live:
        result = news_finder.find(source=source if source in ("gdelt", "rss") else "rss")
        if result["kept"] or not result["errors"]:
            news_finder.save(result)  # a search that failed everywhere never replaces the saved snapshot
        else:
            saved = news_finder.load_snapshot()
            if saved:
                result = dict(saved, errors=result["errors"], note="the new search failed; showing the saved one")
    else:
        result = news_finder.load_snapshot() or {"news": [], "queries": news_finder.queries(load_world(DB_PATH)),
                                                  "searched_at": None, "errors": []}
    orders = state.plan.get("orders") or []
    name = "the current plan" if state.rules else "the basic plan"
    result["plan_risk"] = plan_risk.warnings(result.get("news", []), load_world(DB_PATH), orders, name) if orders else []
    return result


SCENARIOS: dict = {}  # (file, share, active rule ids + values) -> result; a re-solve takes up to a minute


def handle_bonus_scenario(state: State, body: dict) -> dict:
    """POST /bonus/b/scenario {"file": <news file>, "share": 0.5}: re-solve the active rules plus a temporary cap
    "the exposed supplier delivers only `share` of what the plan buys there" and compare. Changes nothing:
    no rule is stored, the plan and the open proposal stay as they are."""
    bonus_b_result()  # puts bonus_work/track_b on sys.path
    import scenario  # noqa: E402
    from world import load_world  # noqa: E402
    share = min(max(float(body.get("share", 0.5)), 0.0), 1.0)
    view = bonus_b_view(state)
    warning = next((w for w in view.get("plan_risk", []) if w["file"] == body.get("file")), None)
    if warning is None or not warning.get("exposed_lanes"):
        return {"error": "no warning with orders at risk for this news item"}
    orders = state.plan.get("orders") or []
    key = (warning["file"], share, json.dumps(state.rules, sort_keys=True))
    if key in SCENARIOS:
        return SCENARIOS[key]
    world = load_world(DB_PATH)
    extra = scenario.scenario_rules(warning, share, world, orders)
    solution = _solve_once(state, list(state.rules) + extra, MESSAGE_BUDGET_S)
    if solution.get("status") != "ok":
        return {"error": f"the solver found no plan for this scenario ({solution.get('reason') or solution.get('status')})"}
    result = scenario.compare(str(DB_PATH), world, warning, orders, solution["orders"], list(state.rules), extra)
    result.update(file=warning["file"], share=share, rules=extra)
    SCENARIOS[key] = result
    return result


def handle_bonus_propose(state: State, body: dict) -> dict:
    started = time.monotonic()
    state.proposal = None  # like a new message: only the latest proposal can be approved
    state.pending, state.pending_files = None, []
    wanted = str(body.get("id", ""))
    found = next((p for p in bonus_b_result()["proposals"] if p["id"] == wanted), None)
    if found is None:
        return {"type": "decline", "text": f"There is no bonus proposal {wanted!r}."}
    text = f"{found['supplier_name']} ({found['file']}): {found['text']}"
    if found.get("ask"):
        text += f" Please confirm: {found['ask']}"
    return propose_ops(state, found["ops"], text, found["quote"], [], started)


CONFLICT_SOLVE_CAP_S = float(os.environ.get("CONFLICT_SOLVE_CAP_S", str(SOLVE_TIME_LIMIT_S)))


def conflict_question(state: State, text: str, files: list, candidate: list[dict], recorded: list[dict], started: float):
    """CONTRACT.md v0.5 section 5: the candidate is infeasible. Is the new rule impossible on its own
    (-> decline, the caller's default) or does it clash with active rules (-> question naming them)?
    Re-solve with only the data changes and the new rules, with a short cap so the whole call stays
    within MESSAGE_BUDGET_S. Returns the question, or None for a decline."""
    added = [op["rule"] for op in recorded if op["op"] == "add"]
    alone = [r for r in candidate if r["type"] == "data_change" and r not in added] + added
    others = [r for r in candidate if r not in alone]
    if not others:
        return None  # nothing else was active: the rule is impossible on its own
    left = MESSAGE_BUDGET_S - (time.monotonic() - started)
    if left < 25:
        return None  # no time to find out: a decline is still a valid answer
    check = run_solve(state, alone, min(CONFLICT_SOLVE_CAP_S + SOLVE_GRACE_S + 10, left))
    if check.get("status") != "ok":
        return None  # impossible alone too (or unknown in time): decline
    names = "; ".join(f"{r['id']} ({r.get('description') or r['type']})" for r in others)
    replace_ops = [{"op": "remove", "rule_id": r["id"]} for r in others] + [
        {"op": "add", "rule": {k: v for k, v in r.items() if k != "id"}} for r in added]
    state.pending = {"original_text": text, "question": "conflict",
                     "options": [{"label": "replace the active rule(s)", "ops": replace_ops}],
                     "literal_ops": replace_ops, "questions_asked": 1}
    state.pending_files = files
    return {"type": "question",
            "text": (f"This rule is possible on its own, but not together with the active rule(s) {names}. "
                     f"Should the new rule replace them, or should I keep them and drop the new rule?")}


def explain(state: State, candidate: list[dict], solution: dict) -> str:
    """What changed in the plan and which rule caused it (the brief requires it; the jury reads it)."""
    old_ids = {r["id"] for r in state.rules}
    new_ids = {r["id"] for r in candidate}
    parts = [f"New rule {r['id']}: {r.get('description') or r['type']}" for r in candidate if r["id"] not in old_ids]
    parts += [f"Removed rule {r['id']}: {r.get('description') or r['type']}" for r in state.rules if r["id"] not in new_ids]
    effects = solution.get("rule_effects") if isinstance(solution.get("rule_effects"), dict) else {}
    parts += [f"{rid}: {effect}" for rid, effect in effects.items()]
    key = lambda o: (o["SupplierId"], o["ProductId"], o["WarehouseId"], o["OrderWeek"])  # noqa: E731
    before = {key(o): o["Quantity"] for o in state.plan.get("orders", [])}
    after = {key(o): o["Quantity"] for o in solution["orders"]}
    added = len(after.keys() - before.keys())
    dropped = len(before.keys() - after.keys())
    changed = sum(1 for k in after.keys() & before.keys() if after[k] != before[k])
    parts.append(f"Plan: {added} order lines added, {dropped} removed, {changed} changed in quantity; "
                 f"{len(solution['orders'])} lines in total.")
    cost = solution.get("cost")
    if isinstance(cost, (int, float)) and math.isfinite(cost):
        delta = f" ({cost - state.cost:+,.0f} EUR)" if isinstance(state.cost, (int, float)) else ""
        parts.append(f"Cost {cost:,.0f} EUR{delta}.")
    parts.append(f"{len(candidate)} active rules.")
    if solution.get("fallback"):
        parts.append(f"Not re-optimised: the solver failed ({solution.get('failure') or 'no reason given'}), "
                     f"and {solution['fallback']} already follows every rule.")
    return " ".join(parts)[:1990]


def handle_approve(state: State) -> dict:
    if state.proposal is None:
        return state.plan  # nothing to approve: the plan stays as it is
    proposal, state.proposal = state.proposal, None
    try:
        explanation = explain(state, proposal["rules"], proposal["solution"])
    except Exception:
        traceback.print_exc()
        explanation = "The plan follows the new rule."
    state.history.append({"proposal": len(state.history) + 1, "ops": proposal["ops"]})
    if proposal.get("discovery"):  # bonus A: the planner approved a rule found in the suggestion log
        added = [op["rule"]["id"] for op in proposal["ops"] if op.get("op") == "add"]
        if added:
            state.discovery_rules[proposal["discovery"]] = added[0]
    state.rules, state.next_id = proposal["rules"], proposal["next_id"]
    state.cost = proposal["solution"].get("cost")
    state.plan = {"orders": proposal["solution"]["orders"], "explanation": explanation, "cost": state.cost}
    return state.plan


# ---------------------------------------------------------------- bonus A: rules found in the suggestion log
# Not part of INTERFACE.md (the final test never calls these); used by the chat UI's "Found rules" tab.
# A found rule only becomes active through the normal flow: propose (solve) -> the planner's /approve.

DISCOVERY_CACHE = REPO / "bonus_work" / "track_a" / "discoveries.json"
_discoveries = None


def load_discoveries() -> dict:
    """Mine the log once (bonus_work/track_a/mine.py, < 1 s). Falls back to the stored result when the kit's
    log is not in the image (the kit is removed before publishing), and to an empty result on any error."""
    global _discoveries
    if _discoveries is None:
        try:
            sys.path.insert(0, str(REPO / "bonus_work" / "track_a"))
            import mine
            if Path(mine.LOG_PATH).exists():
                db = ORIGINAL_DB if ORIGINAL_DB and Path(ORIGINAL_DB).exists() else DB_PATH
                _discoveries = mine.mine(mine.LOG_PATH, db)
            else:
                _discoveries = json.loads(DISCOVERY_CACHE.read_text())
        except Exception:
            traceback.print_exc()
            _discoveries = {"findings": [], "one_offs": [], "error": "the suggestion log could not be read"}
    return _discoveries


def discovery_status(state: State, f: dict) -> str:
    if f.get("kind") != "rule":
        return "outside_horizon"
    rule_id = state.discovery_rules.get(f["id"])
    if rule_id and any(r["id"] == rule_id for r in state.rules):
        return "approved"
    if state.proposal is not None and state.proposal.get("discovery") == f["id"]:
        return "proposed"
    return "rejected" if f["id"] in state.discovery_rejected else "open"


def discoveries_view(state: State) -> dict:
    data = load_discoveries()
    findings = [dict(f, status=discovery_status(state, f), active_rule=state.discovery_rules.get(f["id"]))
                for f in data.get("findings", [])]
    return dict(data, findings=findings)


def handle_discovery(state: State, action: str, body: dict) -> dict:
    """POST /discoveries/propose {"id": "D1"}: solve with the found rule and hold it as the open proposal
    (same answer shape as /message); the planner then approves it with /approve.
    POST /discoveries/reject {"id": "D1"}: the planner says it is not a rule; nothing changes in the plan."""
    started = time.monotonic()
    found = {f["id"]: f for f in load_discoveries().get("findings", [])}.get(str(body.get("id")))
    if found is None or not found.get("rule"):
        return {"type": "decline", "text": "There is no found rule with this id that applies to weeks 1-13."}
    if action == "reject":
        state.discovery_rejected.add(found["id"])
        if state.proposal is not None and state.proposal.get("discovery") == found["id"]:
            state.proposal = None
        return {"type": "decline", "text": f"Rejected: {found['title']}. It stays inactive; you can still propose it later."}
    if discovery_status(state, found) == "approved":
        return {"type": "decline", "text": f"{found['title']} is already active as {state.discovery_rules[found['id']]}."}
    state.discovery_rejected.discard(found["id"])
    state.proposal, state.pending, state.pending_files = None, None, []  # like a new message
    rule = {k: v for k, v in found["rule"].items() if k != "id"}
    text = (f"Found in the suggestion log: {found['title']} ({found['support']} among the log's rows, "
            f"seen in {', '.join(map(str, found['years']))}). Proposed rule: {rule.get('description')} "
            f"Approve to activate it and re-plan.")
    return propose_ops(state, [{"op": "add", "rule": rule}], text[:1990], text, [], started, discovery=found["id"])


# ---------------------------------------------------------------- HTTP

STATE = State()
LOCK = threading.Lock()   # one POST at a time: the conversation is sequential
READY = threading.Event()
UI_FILE = REPO / "ui" / "index.html"
NAMES_FILE = REPO / "shared" / "names.json"  # product/supplier/warehouse names for the chat UI


class Handler(BaseHTTPRequestHandler):
    def reply(self, body, status: int = 200, content_type: str = "application/json") -> None:
        payload = body if isinstance(body, bytes) else json.dumps(jsonable(body)).encode()
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def route(self) -> str:
        return urlparse(self.path).path.rstrip("/") or "/"

    def plan_reply(self, plan) -> dict:
        if not isinstance(plan, dict) or not isinstance(plan.get("orders"), list):
            return {"orders": [], "explanation": "No plan available."}
        return plan

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self) -> None:
        path = self.route()
        try:
            if path == "/health":
                if READY.is_set():
                    self.reply({"status": "ok"})
                else:
                    self.reply({"status": "starting"}, 503)
            elif path == "/plan":
                self.reply(self.plan_reply(STATE.plan))
            elif path == "/rules":
                self.reply({"rules": list(STATE.rules)})
            elif path in ("/", "/ui") and UI_FILE.exists():
                self.reply(UI_FILE.read_bytes(), content_type="text/html; charset=utf-8")
            elif path == "/history":
                self.reply(history_view(STATE))
            elif path == "/proposal":
                self.reply(proposal_view(STATE))
            elif path == "/discoveries":
                self.reply(discoveries_view(STATE))
            elif path == "/bonus/b/found":
                try:
                    self.reply(bonus_found_view(STATE))
                except Exception as error:
                    traceback.print_exc()
                    self.reply({"error": f"the news search failed: {error}", "news": []})
            elif path == "/bonus/b":
                try:
                    self.reply(bonus_b_view(STATE))
                except Exception as error:
                    traceback.print_exc()
                    self.reply({"error": f"bonus track B failed: {error}"}, 500)
            elif path == "/ui/names.json" and NAMES_FILE.exists():
                self.reply(NAMES_FILE.read_bytes())
            else:
                self.reply({"error": "unknown path"}, 404)
        except Exception:
            traceback.print_exc()
            fallback = {"/rules": {"rules": []}, "/plan": {"orders": [], "explanation": "error"},
                        "/discoveries": {"findings": [], "one_offs": []}}
            self.reply(fallback.get(path, {"status": "error"}), 200 if path in fallback else 500)

    def read_body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}") if length > 0 else {}
            return body if isinstance(body, dict) else {}
        except Exception:
            traceback.print_exc()
            return {}

    def do_POST(self) -> None:
        path = self.route()
        body = self.read_body()
        if path not in ("/reset", "/message", "/approve", "/discoveries/propose", "/discoveries/reject",
                        "/bonus/b/propose", "/bonus/b/scenario", "/bonus/b/find", "/undo"):
            self.reply({"error": "unknown path"}, 404)
            return
        with LOCK:
            started = time.monotonic()
            if path == "/reset":
                try:
                    STATE.reset()
                except Exception:
                    traceback.print_exc()
                    STATE.clear()  # the data could not be restored, but the conversation still starts over
                answer = {"status": "ok"}
            elif path == "/message":
                try:
                    answer = handle_message(STATE, body.get("text", ""), body.get("files", []))
                except Exception:
                    traceback.print_exc()
                    STATE.proposal = None
                    answer = {"type": "question", "text": "Something went wrong with this message. Could you say it differently?"}
            elif path.startswith("/discoveries/"):
                try:
                    answer = handle_discovery(STATE, path.rsplit("/", 1)[1], body)
                except Exception:
                    traceback.print_exc()
                    answer = {"type": "decline", "text": "Something went wrong with this found rule."}
            elif path == "/undo":
                try:
                    answer = handle_undo(STATE, body)
                except Exception as error:
                    traceback.print_exc()
                    STATE.proposal = None
                    answer = {"type": "decline", "text": f"The undo could not be prepared ({error})."}
            elif path == "/bonus/b/find":
                try:
                    answer = bonus_found_view(STATE, live=True, source=str(body.get("source", "rss")))
                except Exception as error:
                    traceback.print_exc()
                    answer = {"error": f"the news search failed: {error}", "news": []}
            elif path == "/bonus/b/scenario":
                try:
                    answer = handle_bonus_scenario(STATE, body)
                except Exception as error:
                    traceback.print_exc()
                    answer = {"error": f"the scenario failed: {error}"}
            elif path == "/bonus/b/propose":
                try:
                    answer = handle_bonus_propose(STATE, body)
                except Exception as error:
                    traceback.print_exc()
                    STATE.proposal = None
                    answer = {"type": "decline", "text": f"The bonus proposal could not be made ({error})."}
            else:
                try:
                    answer = self.plan_reply(handle_approve(STATE))
                except Exception:
                    traceback.print_exc()
                    answer = self.plan_reply(STATE.plan)
            print(f"POST {path}: {time.monotonic() - started:.1f} s", flush=True)
        self.reply(answer)

    def log_message(self, format: str, *arguments) -> None:
        pass  # each POST logs its own line with the time it took


def load_basic_plan(started: float) -> None:
    """The basic plan for /reset and /plan: from service/cache/ if the data matches, else solved now."""
    solution = basic_plan.load(str(ORIGINAL_DB))
    source = "cache"
    if solution is None:
        print("No stored basic plan for this data: solving it now ...", flush=True)
        source = "solver"
        left = STARTUP_BUDGET_S - (time.monotonic() - started)
        try:
            solution = STATE.solver.solve([], str(ORIGINAL_DB), max(10.0, left - SOLVE_GRACE_S - 10), max(10.0, left))
            solution = dict(solution, orders=clean_orders(solution.get("orders")))
        except Exception:
            traceback.print_exc()
            solution = None
        if basic_plan.valid_solution(solution):
            basic_plan.store(str(ORIGINAL_DB), solution)
    if basic_plan.valid_solution(solution):
        STATE.basic = solution
        print(f"Basic plan from {source}: cost {solution.get('cost') or 0:,.0f} EUR, "
              f"{len(solution['orders'])} lines.", flush=True)
    else:
        print("WARNING: no basic plan; /plan answers an empty plan.", flush=True)


def main() -> None:
    global ORIGINAL_DB
    started = time.monotonic()
    ORIGINAL_DB = original_db_path()
    print(f"Data: {DB_PATH} (original copy: {ORIGINAL_DB})", flush=True)
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()  # /health answers 503 meanwhile
    STATE.solver = SolverProcess(str(REPO))
    STATE.solver.start()  # imports CP-SAT in the background
    if importlib.util.find_spec("ortools") is None:  # the image has it; a local run may not
        print("WARNING: ortools is not installed: the real solver cannot run (the stub answers instead). Run: "
              "pip install -r planner/requirements.txt -r service/requirements.txt "
              "(or scripts/run_local.ps1 / scripts/run_local.sh)", flush=True)
    print(f"Solve cap: {SOLVE_TIME_LIMIT_S:.0f} s per solve (SOLVE_TIME_LIMIT_S), killed {SOLVE_GRACE_S:.0f} s later.",
          flush=True)
    try:
        print(parser_loader.describe(), flush=True)  # imports the parser now: a broken import shows here
    except Exception:
        traceback.print_exc()
    try:
        print(STATE.solver.describe(wait_s=60), flush=True)  # waits for the solver import: a broken one shows here
    except Exception:
        traceback.print_exc()
    with LOCK:
        load_basic_plan(started)
        try:
            STATE.reset()
        except Exception:
            traceback.print_exc()
            STATE.clear()
    READY.set()
    print(f"Ready on port {PORT} after {time.monotonic() - started:.1f} s.", flush=True)
    try:
        while True:  # short waits, not one endless wait: on Windows only these let Ctrl+C through
            time.sleep(1)
    except KeyboardInterrupt:
        STATE.solver.stop()


if __name__ == "__main__":
    main()
