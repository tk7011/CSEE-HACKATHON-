"""Live check of the parser against the REAL model (needs OPENAI_API_KEY in the shell, never in a file).

    python parsing/tools/live_check.py                       # ex-01..ex-10 and ex-17, first turns
    python parsing/tools/live_check.py --cases ex-08,ex-09,ex-10,ex-17   # the document cases (slice 2)
    python parsing/tools/live_check.py --cases ex-01,ex-03   # some cases
    python parsing/tools/live_check.py --reworded            # also Iram's 3 rewordings per turn

For each message it prints the expected answer type, ours, whether our rules give the same checks as the
expected rules (rules.rule_to_checks, the checks tests/checker.py grades), and the seconds. Paste the output to
Taha's status file / the chat. Only first turns (no active rules, no pending) are checked in slice 1.

Whole conversations (practice on the kit, the exam on the extended set):

    python parsing/tools/live_check.py --turns all                          # all 17 kit cases, every turn
    python parsing/tools/live_check.py --turns all --reworded               # + the 3 kit rewordings of every turn
    python parsing/tools/live_check.py --set extended --turns all           # the 52 extended cases (exam)
    python parsing/tools/live_check.py --set extended --turns all --reworded --cases x-204,x-404

A conversation is played like tests/run_tests.py plays it against the service, with the service's own state logic
(service/server.py State.apply_ops / handle_message / handle_approve) but WITHOUT solving: proposals are approved
at once (ids R1, R2, ... in approval order, history entries with removed rules attached), our question/data_gap
`pending` goes back to parse() with the next message. The planner answers our questions as the kit runner does
(prepared answer if the case has one and we named the cause, else "Apply the rule exactly as I wrote it.", at most
2 per turn); a proposal where a question was expected is approved anyway and the case's next answer turn is skipped.
A proposal turn is right when the checks of ALL our active rules (data changes applied) equal the case's checks after
approval, and our data changes have the same effect. No solver runs, so "decline because infeasible" and conflict
questions of the service are not reproduced here.
"""

from __future__ import annotations

import argparse
import ast
import copy
import json
import re
import statistics
import sys
import time
from pathlib import Path

# Windows opens files as cp1252 unless Python runs in UTF-8 mode; shared/rules.py reads names.json without an
# encoding, so "münchen" would be garbled there and "München" not recognised (live run 2026-12-12). The service
# runs on Linux in Docker, where this never happens. Re-run ourselves in UTF-8 mode on Windows.
# Only when run as a script: a test that imports this module must not restart pytest (Windows, 14:56).
if __name__ == "__main__" and sys.platform == "win32" and not sys.flags.utf8_mode:
    import subprocess
    sys.exit(subprocess.run([sys.executable, "-X", "utf8", *sys.argv]).returncode)

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "shared"), str(ROOT / "service")]

from parsing import parse  # noqa: E402
from parsing.deps import llm, rules  # noqa: E402

DB = str(ROOT / "data" / "db.sqlite")
FIXTURES = json.loads((ROOT / "shared" / "rules_fixtures.json").read_text(encoding="utf-8"))["cases"]
REWORDS = json.loads((ROOT / "shared" / "reword_fixtures.json").read_text(encoding="utf-8"))["cases"]
SLICE1 = ["ex-01", "ex-02", "ex-03", "ex-04", "ex-05", "ex-06", "ex-07"]
SLICE2 = ["ex-08", "ex-09", "ex-10", "ex-17"]          # documents
DOCS = ROOT / "examples" / "documents"


def _files(case: str) -> list[dict]:
    """The turn's attachments as parse() gets them from the service: {"name", "content": bytes}."""
    case_file = json.loads((ROOT / "examples" / "cases" / f"{case}.json").read_text(encoding="utf-8"))
    names = case_file["turns"][0].get("files") or []
    return [{"name": n, "content": (DOCS / n).read_bytes()} for n in names]


def _checks(rule_list, data):
    out = []
    for r in rule_list:
        out += [json.dumps(c, sort_keys=True) for c in rules.rule_to_checks(r, data)]
    return sorted(out)


def run(cases: list[str], reworded: bool) -> int:
    if not llm.has_key():
        print("OPENAI_API_KEY is not set in this shell: export it first (never write it into a file).")
        return 2
    data = rules.load_data(DB)
    rows, times, same = [], [], 0
    for case in cases:
        turn = FIXTURES[case]["turns"][0]
        expected = [op["rule"] for op in turn.get("ops") or [] if op["op"] == "add"]
        texts = [("original", turn["say"])]
        if reworded:
            texts += [(f"reword {i + 1}", t) for i, t in enumerate(REWORDS[case][0]["rewordings"])]
        files = _files(case)
        for label, text in texts:
            t0 = time.monotonic()
            out = parse(text, files, [], DB)
            secs = time.monotonic() - t0
            times.append(secs)
            ours = [op["rule"] for op in out.get("ops") or [] if op["op"] == "add"]
            exp_type = turn["expect"] if isinstance(turn["expect"], str) else "/".join(turn["expect"])
            ok = out["type"] in exp_type.split("/") and (out["type"] != "proposal" or _checks(ours, data) == _checks(expected, data))
            same += ok
            rows.append((case, label, exp_type, out["type"], "yes" if ok else "NO", f"{secs:.1f}", text[:70],
                         "" if ok else out["text"][:160]))
    for r in rows:
        print(" | ".join(r))
    p95 = sorted(times)[max(0, int(len(times) * 0.95) - 1)]
    print(f"\n{same}/{len(rows)} right, median {statistics.median(times):.1f} s, p95 {p95:.1f} s, max {max(times):.1f} s")
    return 0


# ================================================================ whole conversations (--turns all, --set extended)

SETS = {"kit": ROOT / "examples" / "cases", "extended": ROOT / "eval" / "extended" / "cases"}
EXT_REWORDS = ROOT / "eval" / "extended" / "tools" / "rewords.py"
COVERAGE = ROOT / "eval" / "extended" / "COVERAGE.md"
ASKING = ("question", "data_gap")
GUARD_CHECKS = ("cost_max", "lost_sales_max")   # check type == the rule type that would give it directly
MAX_QUESTIONS_PER_TURN = 2          # tests/run_tests.py


def _kit_runner():
    """The kit's own word matching and default answer (tests/run_tests.py, tests/scoring.json), so a question is
    judged exactly as the final test judges it. Imported lazily: it is standard library only, no side effects."""
    tests = str(ROOT / "tests")
    if tests not in sys.path:
        sys.path.insert(0, tests)
    import checker as kit_checker  # noqa: E402
    import run_tests  # noqa: E402
    scoring = json.loads((ROOT / "tests" / "scoring.json").read_text(encoding="utf-8"))
    return run_tests.contains_words, scoring["default_answer"], kit_checker


def _mentions_missing(text: str, words) -> list[str]:
    """service/server.py mentions_missing: cause.mention words the reply lacks (the service appends them)."""
    missing = []
    for word in words or []:
        if not isinstance(word, str) or not word.strip():
            continue
        pattern = r"(?<![A-Za-z0-9])" + re.escape(word.strip()).replace(r"\ ", r"[\s_-]+") + r"(?![A-Za-z0-9])"
        if not re.search(pattern, text, flags=re.IGNORECASE):
            missing.append(word.strip())
    return missing


class Conversation:
    """The service's state for one case (service/server.py State, handle_message, handle_approve), minus solving.
    Reimplemented here because importing service/server.py starts nothing but pulls in the solver worker."""

    def __init__(self, parse_fn):
        self.parse_fn = parse_fn
        self.rules: list[dict] = []     # active rules with ids, in activation order
        self.history: list[dict] = []   # {"proposal": n, "ops": [...]} with removed rules attached
        self.pending = None
        self.pending_files: list[dict] = []
        self.proposal = None            # (candidate, recorded ops, next_id) until approve()
        self.next_id = 1
        self.calls: list[float] = []    # seconds of every parse() call

    def apply_ops(self, ops: list) -> tuple[list[dict], list[dict], int]:
        """State.apply_ops: removes first, then adds with the next free id (an undo keeps its old free id)."""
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
                rule["id"] = old_id
            else:
                rule["id"] = f"R{next_id}"
                next_id += 1
            problems = rules.validate_rule(rule)
            if problems:
                raise ValueError("; ".join(problems))
            taken.add(rule["id"])
            candidate.append(rule)
            recorded.append({"op": "add", "rule": rule})
        return candidate, recorded, next_id

    def message(self, text: str, files: list[dict]) -> dict:
        """handle_message without the solve: {"type", "text"}."""
        self.proposal = None
        pending, self.pending = self.pending, None
        pending_files, self.pending_files = self.pending_files, []
        if pending is not None and not files and pending_files:
            files = pending_files  # the answer to our question comes without the files
        t0 = time.monotonic()
        try:
            answer = self.parse_fn(text, files, list(self.rules), DB, pending, list(self.history))
        except Exception as error:  # the service turns this into a safe question
            answer = {"type": "question", "text": f"I could not process this message (the parser failed: {error})",
                      "pending": {"original_text": text, "question": "", "questions_asked": 1}}
        finally:
            self.calls.append(time.monotonic() - t0)
        if not isinstance(answer, dict) or answer.get("type") not in ("proposal", "question", "data_gap", "decline") \
                or not isinstance(answer.get("text"), str):
            answer = {"type": "question", "text": "I could not process this message (no valid answer).",
                      "pending": {"original_text": text, "question": "", "questions_asked": 1}}
        reply = answer["text"].strip() or "I could not word an answer."
        if SHOW:   # --show: every answer in full, also the right ones and the questions before them
            print(f"    >> planner: {text}\n    << {answer['type']}: {reply}")
        cause = answer.get("cause") if isinstance(answer.get("cause"), dict) else {}
        missing = _mentions_missing(reply, cause.get("mention"))
        if missing:
            reply += f" ({', '.join(missing)})"
        if answer["type"] != "proposal":
            if answer["type"] in ASKING:
                self.pending = answer.get("pending") if isinstance(answer.get("pending"), dict) else {
                    "original_text": text, "question": reply}
                self.pending_files = files
            return {"type": answer["type"], "text": reply}
        ops = answer.get("ops") if isinstance(answer.get("ops"), list) else []
        try:
            self.proposal = self.apply_ops(ops)
        except Exception as error:
            return {"type": "decline", "text": f"I cannot apply this rule: {error}"}
        return {"type": "proposal", "text": reply}

    def approve(self) -> None:
        """handle_approve: the proposal becomes the active rule set."""
        if self.proposal is None:
            return
        candidate, recorded, next_id = self.proposal
        self.proposal = None
        self.history.append({"proposal": len(self.history) + 1, "ops": recorded})
        self.rules, self.next_id = candidate, next_id


def _trivial_line(item, data) -> bool:
    """shared/tools/validate_fixtures.py: a line_max item for a week where no order can arrive in time is harmless."""
    s, p, _w, wk, *_ = item
    lane = data["lanes"].get((s, p))
    return lane is None or lane["lead_time_weeks"] is None or wk + lane["lead_time_weeks"] > data["weeks"][-1]


def _check_set(checks: list[dict], data) -> set[str]:
    """Checks as a set of JSON strings: items sorted, harmless line_max items dropped."""
    out = set()
    for check in checks:
        c = dict(check)
        if "items" in c:
            items = [list(x) for x in c["items"]]
            if c.get("type") == "line_max":
                items = [x for x in items if not _trivial_line(x, data)]
                if not items:
                    continue
            c["items"] = sorted(items)
        out.add(json.dumps(c, sort_keys=True))
    return out


def _same_effect(base, kit_checker, ours_rules: list[dict], expected_changes: dict) -> bool:
    """Our data_change rules change the data exactly as the case's data_changes do (compared on the applied data,
    so splitting a price change into weeks differently does not matter)."""
    ours = rules.absolute_changes(base, ours_rules)
    if not ours and not expected_changes:
        return True
    a = kit_checker.apply_changes(base, ours)
    b = kit_checker.apply_changes(base, expected_changes or {})
    return all(a[k] == b[k] for k in ("lanes", "demand", "warehouses", "stock", "open_arrivals"))


def compare(active: list[dict], expected: dict, base, kit_checker) -> tuple[bool, str]:
    """Our active rules vs the case's {"rules": [{"checks"}], "data_changes"} (after_approval or if_guessed)."""
    try:
        data = rules.apply_rule_changes(base, active)
        ours = _check_set([c for r in active for c in rules.rule_to_checks(r, data)], data)
        exp_data = kit_checker.apply_changes(base, expected.get("data_changes") or {})
        theirs = _check_set([c for r in expected.get("rules", []) for c in r.get("checks", [])], exp_data)
        same_data = _same_effect(base, kit_checker, active, expected.get("data_changes") or {})
    except Exception as error:  # a broken rule of ours: not the same
        return False, f"checks failed: {type(error).__name__}: {error}"
    # The extended build adds plan-derived guards that no rule JSON gives (eval/extended/README.md: a cost_max for
    # a surcharge, lost_sales_max for a demand increase), halfway between two solved plans. Without a solver we
    # cannot grade them; the surcharge's own checks and the demand change's data effect are still compared.
    our_types = {r.get("type") for r in active}
    theirs = {c for c in theirs if c in ours or json.loads(c)["type"] not in GUARD_CHECKS
              or json.loads(c)["type"] in our_types}
    if ours == theirs and same_data:
        return True, ""
    why = []
    if ours != theirs:
        why.append(f"{len(ours - theirs)} checks only ours, {len(theirs - ours)} only expected")
    if not same_data:
        why.append("data changes differ")
    return False, "; ".join(why)


def _files_of(turn: dict, docs: Path) -> list[dict]:
    return [{"name": n, "content": (docs / n).read_bytes()} for n in turn.get("files") or []]


def play_turn(conv: Conversation, turn: dict, docs: Path, base, kit) -> dict:
    """One turn as tests/run_tests.py run_turn plays it. Returns ours, right, why, guessed, text."""
    contains_words, default_answer, kit_checker = kit
    expect = turn["expect"] if isinstance(turn["expect"], list) else [turn["expect"]]
    mention = turn.get("mention") or []
    reply = conv.message(turn["say"], _files_of(turn, docs))
    chain = [reply["type"]]
    rec = {"guessed": False, "text": reply["text"]}

    if "proposal" in expect:
        asked_without_need, questions = False, 0
        while reply["type"] in ASKING and questions < MAX_QUESTIONS_PER_TURN:
            questions += 1
            if reply["type"] in expect and turn.get("if_question") and contains_words(reply["text"], mention):
                answer = turn["if_question"]
            else:
                asked_without_need, answer = True, default_answer
            reply = conv.message(answer, [])
            chain.append(reply["type"])
            rec["text"] = reply["text"]
        if reply["type"] != "proposal":
            return {**rec, "ours": ">".join(chain), "right": False, "why": "no proposal"}
        conv.approve()
        same, why = compare(conv.rules, turn["after_approval"], base, kit_checker)
        if asked_without_need:
            why = "; ".join(filter(None, ["asked without need", why]))
        return {**rec, "ours": ">".join(chain) + f", same checks {'yes' if same else 'NO'}",
                "right": same and not asked_without_need, "why": why}

    if reply["type"] != "proposal":
        if reply["type"] not in expect:
            return {**rec, "ours": reply["type"], "right": False, "why": "wrong type"}
        if not contains_words(reply["text"], mention):
            return {**rec, "ours": reply["type"] + ", mention NO", "right": False,
                    "why": f"text does not name the cause (one of {mention})"}
        return {**rec, "ours": reply["type"] + ", mention yes", "right": True, "why": ""}

    # A proposal where a question/decline was expected: the kit planner approves it anyway.
    conv.approve()
    rec["guessed"] = True
    if turn.get("if_guessed"):
        same, _ = compare(conv.rules, turn["if_guessed"], base, kit_checker)
        why = f"proposed without the needed question; guess {'right (0 points)' if same else 'wrong'}"
    else:
        why = "proposed a rule that needed a decline or a question"
    return {**rec, "ours": "proposal", "right": False, "why": why}


def play_case(case: dict, docs: Path, parse_fn, base, kit, max_turns: int | None = None):
    """Yield one row per turn of the case (tests/run_tests.py run_case: skip the answer turn after a guess)."""
    conv = Conversation(parse_fn)
    previous = None
    for number, turn in enumerate(case["turns"][:max_turns], 1):
        expect = turn["expect"] if isinstance(turn["expect"], list) else [turn["expect"]]
        n_calls = len(conv.calls)
        if turn.get("answers_previous") and previous is not None and previous.get("guessed"):
            rec = {"ours": "skipped", "right": False, "guessed": False, "text": "",
                   "why": "skipped: we did not ask, so the planner did not answer"}
        else:
            rec = play_turn(conv, turn, docs, base, kit)
        rec.update(number=number, expect="/".join(expect), say=turn["say"],
                   seconds=sum(conv.calls[n_calls:]), calls=conv.calls[n_calls:])
        previous = rec
        yield rec


def _ext_rewords() -> dict:
    """eval/extended/tools/rewords.py REWORDS {(case, turn): (original, rw1, rw2)}, read as a literal (not run).
    If this branch does not have the file yet, read it from origin/main (read-only git)."""
    source = None
    if EXT_REWORDS.exists():
        source = EXT_REWORDS.read_text(encoding="utf-8")
    else:
        import subprocess
        got = subprocess.run(["git", "-C", str(ROOT), "show", "origin/main:eval/extended/tools/rewords.py"],
                             capture_output=True, text=True, encoding="utf-8")
        if got.returncode == 0:
            source = got.stdout
    if source is None:
        raise SystemExit("eval/extended/tools/rewords.py is missing (merge main into this branch first).")
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "REWORDS" for t in node.targets):
            return ast.literal_eval(node.value)
    raise SystemExit("rewords.py has no REWORDS literal.")


def variants(set_name: str, case: dict, reworded: bool) -> list[tuple[str, dict]]:
    """The case itself, plus (with --reworded) a copy per rewording with every `say` swapped, like
    eval/run_eval.py write_reworded / write_extended_reworded."""
    out = [("original", case)]
    if not reworded:
        return out
    if set_name == "kit":
        table = REWORDS.get(case["id"])
        if not table:
            return out
        n = min(len(t["rewordings"]) for t in table)
        words = [[t["rewordings"][k] for t in table] for k in range(n)]
        originals = [t["say"] for t in table]
    else:
        table = _ext_rewords()
        rows = [table.get((case["id"], i)) for i in range(1, len(case["turns"]) + 1)]
        if any(r is None for r in rows):
            print(f"  (no rewordings for {case['id']})")
            return out
        originals = [r[0] for r in rows]
        words = [[r[k + 1] for r in rows] for k in range(min(len(r) for r in rows) - 1)]
    if originals != [t["say"] for t in case["turns"]]:
        print(f"  (rewordings of {case['id']} are out of date, skipped)")
        return out
    for k, says in enumerate(words):
        v = copy.deepcopy(case)
        for turn, say in zip(v["turns"], says):
            turn["say"] = say
        out.append((f"reword {k + 1}", v))
    return out


def _coverage_kinds() -> dict[str, list[str]]:
    """case id -> rule kinds, from the 'Rule kinds' table of eval/extended/COVERAGE.md."""
    kinds: dict[str, list[str]] = {}
    if not COVERAGE.exists():
        return kinds
    section = False
    for line in COVERAGE.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            section = line.startswith("## Rule kinds")
            continue
        m = re.match(r"\|\s*([^|]+?)\s*\|\s*\d+:\s*([^|]+?)\s*\|", line) if section else None
        if m:
            for cid in re.findall(r"x-\w+", m.group(2)):
                kinds.setdefault(cid, []).append(m.group(1))
    return kinds


def _stats(times: list[float]) -> str:
    if not times:
        return "no parse calls"
    p95 = sorted(times)[max(0, int(len(times) * 0.95) - 1)]
    return f"median {statistics.median(times):.1f} s, p95 {p95:.1f} s, max {max(times):.1f} s per parse call"


def _breakdown(title: str, rows: list[dict], key) -> list[str]:
    groups: dict[str, list[bool]] = {}
    for r in rows:
        for k in key(r):
            groups.setdefault(str(k), []).append(r["right"])
    lines = [f"by {title}:"]
    for k in sorted(groups, key=lambda s: (len(s), s)):
        g = groups[k]
        lines.append(f"  {k}: {sum(g)}/{len(g)}")
    return lines


def run_conversations(set_name: str, case_ids: list[str] | None, reworded: bool, max_turns: int | None = None,
                      parse_fn=None, cases_dir: Path | None = None, out=print) -> int:
    """Play whole conversations (or only first turns with max_turns=1) and print one row per turn + a summary."""
    if parse_fn is None:
        if not llm.has_key():
            out("OPENAI_API_KEY is not set in this shell: export it first (never write it into a file).")
            return 2
        parse_fn = parse
    cases_dir = cases_dir or SETS[set_name]
    docs = cases_dir.parent / "documents"
    cases = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(cases_dir.glob("*.json"))]
    if case_ids:
        unknown = sorted(set(case_ids) - {c["id"] for c in cases})
        if unknown:
            out(f"unknown case ids for --set {set_name}: {', '.join(unknown)}")
            return 2
        cases = [c for c in cases if c["id"] in case_ids]
    base = rules.load_data(DB)
    kit = _kit_runner()
    kinds = _coverage_kinds() if set_name == "extended" else {}
    rows, times = [], []
    out("case | turn | variant | expected | ours | right | seconds | planner | our text (when wrong)")
    for case in cases:
        for label, variant in variants(set_name, case, reworded):
            for rec in play_case(variant, docs, parse_fn, base, kit, max_turns):
                rec.update(case=case["id"], variant=label, level=case.get("level"),
                           files=[Path(n).suffix for n in (variant["turns"][rec["number"] - 1].get("files") or [])])
                rows.append(rec)
                times += rec["calls"]
                wrong = "" if rec["right"] else f"{rec['why']} :: {rec['text'][:160]}"
                out(" | ".join([case["id"], str(rec["number"]), label, rec["expect"], rec["ours"],
                                "yes" if rec["right"] else "NO", f"{rec['seconds']:.1f}", rec["say"][:70], wrong]))
    right = sum(r["right"] for r in rows)
    out("")
    out(f"{set_name}: {right}/{len(rows)} turns right, {_stats(times)}")
    if reworded:
        out("\n".join(_breakdown("variant", rows, lambda r: [r["variant"]])))
    out("\n".join(_breakdown("level", rows, lambda r: [r["level"]])))
    out("\n".join(_breakdown("expected answer", rows,
                             lambda r: ["proposal" if "proposal" in r["expect"].split("/") else r["expect"]])))
    out("\n".join(_breakdown("attachment", rows, lambda r: r["files"] or ["none"])))
    if set_name == "extended" and kinds:
        out("\n".join(_breakdown("rule kind (COVERAGE.md)", rows, lambda r: kinds.get(r["case"], ["(question only)"]))))
    return 0


SHOW = False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=None, help="comma-separated case ids (default: kit first turns ex-01..10,17; "
                                                  "else every case of the set)")
    ap.add_argument("--reworded", action="store_true")
    ap.add_argument("--turns", choices=["first", "all"], default="first")
    ap.add_argument("--set", choices=sorted(SETS), default="kit")
    ap.add_argument("--show", action="store_true", help="print every planner message and our full answer")
    a = ap.parse_args()
    global SHOW
    SHOW = a.show
    ids = [c.strip() for c in a.cases.split(",") if c.strip()] if a.cases else None
    if a.set == "kit" and a.turns == "first":  # the slice-1 check, unchanged
        return run(ids or SLICE1 + SLICE2, a.reworded)
    return run_conversations(a.set, ids, a.reworded, None if a.turns == "all" else 1)


if __name__ == "__main__":
    sys.exit(main())
