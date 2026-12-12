"""Live check of the parser against the REAL model (needs OPENAI_API_KEY in the shell, never in a file).

    python parsing/tools/live_check.py                       # ex-01..ex-10 and ex-17, first turns
    python parsing/tools/live_check.py --cases ex-08,ex-09,ex-10,ex-17   # the document cases (slice 2)
    python parsing/tools/live_check.py --cases ex-01,ex-03   # some cases
    python parsing/tools/live_check.py --reworded            # also Iram's 3 rewordings per turn

For each message it prints the expected answer type, ours, whether our rules give the same checks as the
expected rules (rules.rule_to_checks, the checks tests/checker.py grades), and the seconds. Paste the output to
Taha's status file / the chat. Only first turns (no active rules, no pending) are checked in slice 1.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

# Windows opens files as cp1252 unless Python runs in UTF-8 mode; shared/rules.py reads names.json without an
# encoding, so "münchen" would be garbled there and "München" not recognised (live run 2026-12-12). The service
# runs on Linux in Docker, where this never happens. Re-run ourselves in UTF-8 mode on Windows.
if sys.platform == "win32" and not sys.flags.utf8_mode:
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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=",".join(SLICE1 + SLICE2))
    ap.add_argument("--reworded", action="store_true")
    a = ap.parse_args()
    return run([c.strip() for c in a.cases.split(",") if c.strip()], a.reworded)


if __name__ == "__main__":
    sys.exit(main())
