"""Our evaluation run: score the example cases and the 51 reworded cases, log every run, show what changed.

    python eval/run_eval.py --start                        # start service/server.py here, run examples, log
    python eval/run_eval.py --url http://localhost:8000     # against a running service (e.g. the Docker container)
    python eval/run_eval.py --start --set both --note "parser v1"   # examples + reworded
    python eval/run_eval.py --start --set reworded --only ex-05     # the 3 rewordings of ex-05 only
    python eval/run_eval.py --start --set extended          # our 52 extra cases (eval/extended/README.md)
    python eval/run_eval.py --start --set extended-reworded # the extended cases in 2 other wordings each (104)
    python eval/run_eval.py --start --set all               # examples + reworded + extended + extended-reworded
    python eval/run_eval.py --last                          # print the last logged runs, no new run

Sets:
  examples  the kit's 17 cases (examples/cases), as the organisers wrote them
  reworded  51 cases = each example case 3 times, every `say` swapped for a rewording from shared/reword_fixtures.json
            (99 rewordings of 33 turns). Same meaning, so the checks and reference cost stay valid (KIT_README.md,
            "Tests and Scoring"). The final test rewords everything, so THIS is the number that predicts the score.
  extended  52 new cases with new rules, documents, data gaps, conflicts and two long cases (eval/extended/cases),
            reference costs from really solving; the final test has other rules, so this checks generalisation.
  extended-reworded  104 cases = each extended case twice, every `say` swapped for a rewording from
            eval/extended/tools/rewords.py (terse/typos/HH, formal/numbers in words/München/German dates).

Every run appends one JSON line per set to eval/score_log.jsonl (date, commit, score, per-case points, failed calls,
minutes) and one row to eval/scores.md, and prints the cases whose points changed since the last run of that set.
For the reworded set it also prints each failing wording next to the original, so the parser owner sees which
phrasing breaks. AGENTS.md: "Score or it didn't happen" — paste the printed summary into your status file.
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LOG = REPO / "eval" / "score_log.jsonl"
SCORES_MD = REPO / "eval" / "scores.md"
CASES = REPO / "examples" / "cases"
DOCUMENTS = REPO / "examples" / "documents"
EXTENDED = REPO / "eval" / "extended" / "cases"
EXTENDED_DOCUMENTS = REPO / "eval" / "extended" / "documents"
REWORDS = REPO / "shared" / "reword_fixtures.json"
DB = REPO / "data" / "db.sqlite"


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True).stdout.strip()


def write_reworded(folder: Path, only: set[str]) -> int:
    """The 51 reworded cases. run_tests looks for attachments in <cases>/../documents, so link that too."""
    cases_dir = folder / "cases"
    cases_dir.mkdir(parents=True)
    (folder / "documents").symlink_to(DOCUMENTS, target_is_directory=True)
    rewords = json.loads(REWORDS.read_text())["cases"]
    count = 0
    for path in sorted(CASES.glob("*.json")):
        case = json.loads(path.read_text())
        if only and case["id"] not in only:
            continue
        turns = rewords[case["id"]]
        for k in range(3):
            variant = copy.deepcopy(case)
            variant["id"] = f"{case['id']}-rw{k + 1}"
            for turn, words in zip(variant["turns"], turns):
                assert turn["say"] == words["say"], f"{case['id']}: reword_fixtures.json is out of date"
                turn["say"] = words["rewordings"][k]
            (cases_dir / f"{variant['id']}.json").write_text(json.dumps(variant, indent=1, ensure_ascii=False))
            count += 1
    return count


def write_extended_reworded(folder: Path, only: set[str]) -> int:
    """The extended cases twice more, every `say` swapped for a rewording from eval/extended/tools/rewords.py."""
    sys.path.insert(0, str(REPO / "eval" / "extended" / "tools"))
    from rewords import REWORDS
    cases_dir = folder / "cases"
    cases_dir.mkdir(parents=True)
    (folder / "documents").symlink_to(EXTENDED_DOCUMENTS, target_is_directory=True)
    count = 0
    for path in sorted(EXTENDED.glob("*.json")):
        case = json.loads(path.read_text())
        if only and case["id"] not in only:
            continue
        for k in range(2):
            variant = copy.deepcopy(case)
            variant["id"] = f"{case['id']}-rw{k + 1}"
            for number, turn in enumerate(variant["turns"], 1):
                original, *words = REWORDS[case["id"], number]
                assert turn["say"] == original, f"{case['id']} turn {number}: rewords.py is out of date"
                turn["say"] = words[k]
            (cases_dir / f"{variant['id']}.json").write_text(json.dumps(variant, indent=1, ensure_ascii=False))
            count += 1
    return count


def start_service(port: int, work: Path) -> subprocess.Popen:
    db = work / "db.sqlite"
    shutil.copy2(DB, db)
    env = dict(os.environ, DB_PATH=str(db), PORT=str(port))
    log = open(work / "server.log", "w")
    process = subprocess.Popen([sys.executable, str(REPO / "service" / "server.py")], env=env, stdout=log,
                               stderr=subprocess.STDOUT)
    started = time.monotonic()
    while time.monotonic() - started < 300:
        if process.poll() is not None:
            raise SystemExit(f"the service stopped at startup, see {work / 'server.log'}")
        try:
            with urllib.request.urlopen(f"http://localhost:{port}/health", timeout=5) as response:
                if response.status == 200:
                    print(f"service ready after {time.monotonic() - started:.1f} s (log: {work / 'server.log'})")
                    return process
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1)
    process.terminate()
    raise SystemExit("the service was not ready within 300 s")


def run_set(name: str, cases_dir: Path, url: str, only: str, work: Path, max_minutes: float | None) -> dict:
    report_path = work / f"report-{name}.json"
    command = [sys.executable, str(REPO / "tests" / "run_tests.py"), "--url", url, "--cases", str(cases_dir),
               "--db", str(DB), "--report", str(report_path)]
    if only and name in ("examples", "extended"):
        command += ["--only", only]
    if max_minutes:
        command += ["--max-minutes", str(max_minutes)]
    print(f"\n=== {name} ===\n$ {' '.join(command)}", flush=True)
    started = time.monotonic()
    subprocess.run(command)
    minutes = round((time.monotonic() - started) / 60, 1)
    report = json.loads(report_path.read_text())
    shutil.copy2(report_path, REPO / "eval" / f"last_report_{name}.json")   # git-ignored, for digging in
    cases = {c["id"]: round(sum(t["points"] for t in c["turns"]), 2) for c in report["cases"]}
    return {
        "date": dt.datetime.now().isoformat(timespec="minutes"),
        "commit": git("rev-parse", "--short", "HEAD"),
        "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
        "dirty": bool(git("status", "--porcelain", "--untracked-files=no")),
        "set": name,
        "score": report["summary"]["score"],
        "turns": sum(len(c["turns"]) for c in report["cases"]),
        "failed_calls": [c["id"] for c in report["cases"] if c.get("error")],
        "turns_not_run": report["summary"].get("turns_not_run", 0),
        "minutes": minutes,
        "cases": cases,
        "_report": report,
    }


def previous(name: str) -> dict | None:
    if not LOG.exists():
        return None
    runs = [json.loads(line) for line in LOG.read_text().splitlines() if line.strip()]
    runs = [r for r in runs if r["set"] == name]
    return runs[-1] if runs else None


def show_changes(entry: dict, before: dict | None) -> list[str]:
    if before is None:
        return ["first logged run of this set"]
    changed = []
    for case, points in sorted(entry["cases"].items()):
        old = before["cases"].get(case)
        if old is not None and abs(old - points) > 1e-9:
            changed.append(f"{case}: {old:+.2f} -> {points:+.2f}")
    head = f"score {100 * before['score']:.1f}% -> {100 * entry['score']:.1f}% (vs {before['commit']} on {before['date']})"
    return [head] + (changed or ["no case changed"])


def failing_wordings(entry: dict) -> list[str]:
    """For reworded runs: each turn that lost points, its wording and the original wording."""
    originals = {json.loads(p.read_text())["id"]: json.loads(p.read_text())
                 for p in [*CASES.glob("*.json"), *EXTENDED.glob("*.json")]}
    lines = []
    for case in entry["_report"]["cases"]:
        base = case["id"].rsplit("-rw", 1)[0]
        for number, turn in enumerate(case["turns"]):
            if turn["points"] < 1.0 and base in originals and number < len(originals[base]["turns"]):
                lines.append(f"{case['id']} turn {number + 1} ({turn['points']:+.2f}, {turn['outcome'][:70]})\n"
                             f"      reworded: {turn['say'][:140]}\n"
                             f"      original: {originals[base]['turns'][number]['say'][:140]}")
    return lines


def log(entry: dict, note: str, docker: bool) -> None:
    saved = {k: v for k, v in entry.items() if not k.startswith("_")}
    saved.update(note=note, docker=docker)
    with LOG.open("a") as f:
        f.write(json.dumps(saved) + "\n")
    if entry["set"] in ("extended", "extended-reworded"):
        note = f"{entry['set']} set: {100 * entry['score']:.1f}% over {entry['turns']} turns. {note}"
    examples = f"{100 * entry['score']:.1f}%" if entry["set"] == "examples" else "–"
    reworded = f"{100 * entry['score']:.1f}%" if entry["set"] == "reworded" else "–"
    failed = f"{len(entry['failed_calls'])} failed calls" if entry["failed_calls"] else "0 failed calls"
    row = (f"| {entry['date'][:10]} | {entry['commit']}{' (dirty)' if entry['dirty'] else ''} | {examples} | "
           f"{reworded} | {'yes' if docker else 'no'} | {failed}, {entry['minutes']} min. {note} |\n")
    with SCORES_MD.open("a") as f:
        f.write(row)


def print_last(n: int = 10) -> None:
    if not LOG.exists():
        print("no runs logged yet")
        return
    for line in LOG.read_text().splitlines()[-n:]:
        r = json.loads(line)
        print(f"{r['date']}  {r['set']:9} {100 * r['score']:5.1f}%  {r['commit']}  failed={len(r['failed_calls'])}  "
              f"{r['minutes']} min  {r.get('note', '')}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default=None, help="a running service (default: --start one)")
    parser.add_argument("--start", action="store_true", help="start service/server.py here on --port")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--set", choices=["examples", "reworded", "both", "extended", "extended-reworded", "all"], default="examples")
    parser.add_argument("--only", default="", help="case ids, e.g. ex-01,ex-05 (reworded: their variants)")
    parser.add_argument("--note", default="", help="what changed, for the log")
    parser.add_argument("--docker", action="store_true", help="say in the log that --url is the Docker container")
    parser.add_argument("--max-minutes", type=float, default=None)
    parser.add_argument("--no-log", action="store_true", help="run and print, but don't write the logs")
    parser.add_argument("--last", action="store_true", help="print the last logged runs and stop")
    args = parser.parse_args()
    if args.last:
        print_last()
        return 0
    if not args.url and not args.start:
        parser.error("give --url of a running service, or --start")

    work = Path(tempfile.mkdtemp(prefix="eval-"))
    server = start_service(args.port, work) if args.start else None
    url = args.url or f"http://localhost:{args.port}"
    only = set(filter(None, args.only.split(",")))
    entries = []
    try:
        if args.set in ("examples", "both", "all"):
            entries.append(run_set("examples", CASES, url, args.only, work, args.max_minutes))
        if args.set in ("reworded", "both", "all"):
            count = write_reworded(work / "reworded", only)
            print(f"wrote {count} reworded cases to {work / 'reworded' / 'cases'}")
            entries.append(run_set("reworded", work / "reworded" / "cases", url, "", work, args.max_minutes))
        if args.set in ("extended", "all"):
            entries.append(run_set("extended", EXTENDED, url, args.only, work, args.max_minutes))
        if args.set in ("extended-reworded", "all"):
            count = write_extended_reworded(work / "extended-reworded", only)
            print(f"wrote {count} reworded extended cases to {work / 'extended-reworded' / 'cases'}")
            entries.append(run_set("extended-reworded", work / "extended-reworded" / "cases", url, "", work,
                                   args.max_minutes))
    finally:
        if server is not None:
            server.terminate()
    print("\n=== summary ===")
    for entry in entries:
        partial = " (partial: --only)" if only else ""
        print(f"{entry['set']}: {100 * entry['score']:.1f}% over {entry['turns']} turns, "
              f"{len(entry['failed_calls'])} failed calls {entry['failed_calls'] or ''}, {entry['minutes']} min{partial}")
        for line in show_changes(entry, previous(entry["set"])):
            print(f"   {line}")
        if entry["set"] in ("reworded", "extended-reworded"):
            fails = failing_wordings(entry)
            print(f"   {len(fails)} reworded turns below full points" + (":" if fails else ""))
            for line in fails[:40]:
                print(f"   - {line}")
        if not args.no_log and not only:
            log(entry, args.note, args.docker)
    if only and not args.no_log:
        print("(not logged: --only runs are partial and would break the comparison)")
    return 1 if any(e["failed_calls"] for e in entries) else 0


if __name__ == "__main__":
    sys.exit(main())
