"""Code-freeze check: does the newest commit of the default branch start and run exactly like the final test?

    python eval/freeze_check.py                       # clone origin's default branch, build, run, test (~5 min + tests)
    python eval/freeze_check.py --only ex-01,ex-13    # quick: only some cases
    python eval/freeze_check.py --skip-tests          # clone + static checks + build + /health only
    python eval/freeze_check.py --no-docker           # no Docker here: start service/server.py from the clone instead
    python eval/freeze_check.py --source . --ref my-branch   # check a branch before merging it

What it does, in the order of INTERFACE.md section 1 ("We clone your repository at the code freeze and build the
newest commit of its default branch"):
  1. git clone into a fresh temp folder (nothing from this working copy leaks in: no .env, no caches you forgot to commit)
  2. static checks on the clone: Dockerfile at the root, no secrets in any commit of the history, no tracked .env,
     the hand-in files exist (README, DECISIONS, EVALUATION, chat UI), a reminder if the organisers' kit is still there
  3. docker build -t team .
  4. docker run with the final test's exact flags (--cpus=4 --memory=6g, DB_PATH=/data/db.sqlite, PORT=8000, -v folder:/data)
  5. GET /health must be 200 within 300 s
  6. tests/run_tests.py --max-minutes 120 against it; any failed call or timeout is a FAIL
  7. if OPENAI_API_KEY is set: one tiny real model call with the configured model names (service/llm.py)

Exit code 0 only if nothing FAILed. WARN lines don't fail the check but must be read.
Cloud containers need a proxy CA for pip during the build: pass --dockerfile and --build-args (see docs/FREEZE_CHECKLIST.md).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
# OpenAI keys look like sk-... or sk-proj-...; 20+ key characters after the prefix, so placeholders in the docs
# ("OPENAI_API_KEY=sk-...") and test strings don't count, but any real key does, wherever it is written.
SECRET_PATTERNS = [re.compile(r"sk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_\-]{20,}")]
HAND_IN = ["Dockerfile", "README.md", "DECISIONS.md", "EVALUATION.md", "ui/index.html"]
KIT_FILES = ["KIT_README.md", "INTERFACE.md", "challenge.pdf", "data", "examples", "tests", "bonus",
             "service_skeleton", "planner"]

results: list[tuple[str, str, str]] = []   # (OK|WARN|FAIL, check, detail)


def report(level: str, name: str, detail: str = "") -> None:
    results.append((level, name, detail))
    print(f"[{level:4}] {name}" + (f": {detail}" if detail else ""), flush=True)


def sh(command: list[str], cwd: Path | None = None, timeout: float | None = None, check=True) -> subprocess.CompletedProcess:
    return subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=check)


def default_branch(source: str) -> str:
    try:
        out = sh(["git", "ls-remote", "--symref", source, "HEAD"], timeout=60).stdout
        match = re.search(r"ref: refs/heads/(\S+)\s+HEAD", out)
        if match:
            return match.group(1)
    except Exception:  # noqa: BLE001
        pass
    return "main"


def clone(source: str, ref: str | None, into: Path) -> tuple[Path, str]:
    branch = ref or default_branch(source)
    target = into / "repo"
    sh(["git", "clone", "--quiet", "--branch", branch, source, str(target)], timeout=300)
    commit = sh(["git", "log", "-1", "--format=%h %s"], cwd=target).stdout.strip()
    report("OK", "clone", f"{source} @ {branch}: {commit}")
    return target, branch


def static_checks(repo: Path) -> None:
    for name in HAND_IN:
        if (repo / name).exists():
            report("OK", f"file {name}")
        else:
            report("FAIL" if name == "Dockerfile" else "WARN", f"file {name}", "missing")
    tracked = sh(["git", "ls-files"], cwd=repo).stdout.split()
    envs = [path for path in tracked if Path(path).name == ".env" or Path(path).name.startswith(".env.")]
    report("FAIL" if envs else "OK", "no .env tracked", ", ".join(envs))
    # every commit, every branch the clone has: a key deleted later is still in the history
    history = subprocess.run(["git", "log", "--all", "-p", "--no-color"], cwd=repo, capture_output=True).stdout.decode(
        "utf-8", "replace")
    hits = sorted({m.group(0)[:12] + "…" for pattern in SECRET_PATTERNS for m in pattern.finditer(history)})
    report("FAIL" if hits else "OK", "no API keys in git history", f"found {hits}" if hits else "")
    ignore = (repo / ".dockerignore").read_text() if (repo / ".dockerignore").exists() else ""
    report("OK" if ".env" in ignore else "WARN", ".env in .dockerignore")
    kit = [name for name in KIT_FILES if (repo / name).exists()]
    if kit:
        report("WARN", "organisers' kit still in the repo",
               f"{', '.join(kit)}; fine while the repo is private, never make it public with the kit (AGENTS.md)")
    else:
        report("OK", "organisers' kit removed")


def wait_health(url: str, limit_s: float, started: float, process=None) -> float | None:
    while time.monotonic() - started < limit_s:
        if process is not None and process.poll() is not None:
            return None
        try:
            with urllib.request.urlopen(f"{url}/health", timeout=5) as response:
                if response.status == 200:
                    return time.monotonic() - started
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1)
    return None


def run_tests(repo: Path, url: str, db: Path, only: str, report_path: Path) -> None:
    command = [sys.executable, str(repo / "tests" / "run_tests.py"), "--url", url, "--db", str(db),
               "--max-minutes", "120", "--report", str(report_path)]
    if only:
        command += ["--only", only]
    print("$ " + " ".join(shlex.quote(c) for c in command), flush=True)
    started = time.monotonic()
    process = subprocess.run(command, text=True, capture_output=True)
    minutes = (time.monotonic() - started) / 60
    tail = "\n".join(process.stdout.strip().splitlines()[-8:])
    print(tail, flush=True)
    if not report_path.exists():
        report("FAIL", "run_tests", f"no report (exit {process.returncode}): {process.stderr[-300:]}")
        return
    data = json.loads(report_path.read_text())
    summary = data["summary"]
    errors = [(case["id"], case["error"]) for case in data.get("cases", []) if case.get("error")]
    report("FAIL" if errors else "OK", "no failed calls", "; ".join(f"{c}: {e[:120]}" for c, e in errors))
    report("FAIL" if summary.get("time_limit_reached") else "OK", "inside 120 minutes", f"{minutes:.1f} min")
    report("OK", "score", f"{100 * summary['score']:.1f}% ({summary.get('turns_not_run', 0)} turns not run)")


def model_check(repo: Path) -> None:
    if not os.environ.get("OPENAI_API_KEY"):
        report("WARN", "real model call", "OPENAI_API_KEY not set here, skipped")
        return
    process = subprocess.run([sys.executable, str(repo / "service" / "llm.py")], capture_output=True, text=True,
                             timeout=90)
    report("OK" if process.returncode == 0 else "FAIL", "real model call", process.stdout.strip()[-200:])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    origin = subprocess.run(["git", "config", "remote.origin.url"], cwd=REPO, capture_output=True, text=True).stdout.strip()
    parser.add_argument("--source", default=origin or str(REPO), help="what to clone (default: origin)")
    parser.add_argument("--ref", default=None, help="branch to check (default: the remote's default branch)")
    parser.add_argument("--only", default="", help="cases for run_tests, e.g. ex-01,ex-13 (default: all)")
    parser.add_argument("--skip-tests", action="store_true")
    parser.add_argument("--no-docker", action="store_true", help="run service/server.py from the clone instead")
    parser.add_argument("--dockerfile", default=None, help="other Dockerfile for the build (cloud proxy CA)")
    parser.add_argument("--build-args", default="", help="extra docker build arguments, one string")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--keep", action="store_true", help="keep the temp folder and the container")
    args = parser.parse_args()

    work = Path(tempfile.mkdtemp(prefix="freeze-"))
    url = f"http://localhost:{args.port}"
    container = f"freeze-check-{os.getpid()}"
    server = None
    try:
        repo, _ = clone(args.source, args.ref, work)
        static_checks(repo)
        data_dir = work / "data"            # the test mounts its own folder with a fresh db.sqlite
        data_dir.mkdir()
        original = repo / "data" / "db.sqlite"
        if not original.exists():
            original = REPO / "data" / "db.sqlite"   # kit data removed from the repo: use this working copy's
        shutil.copy2(original, data_dir / "db.sqlite")
        pristine = work / "db.original.sqlite"       # what run_tests compares against
        shutil.copy2(original, pristine)

        if args.no_docker:
            env = dict(os.environ, DB_PATH=str(data_dir / "db.sqlite"), PORT=str(args.port))
            started = time.monotonic()
            server = subprocess.Popen([sys.executable, str(repo / "service" / "server.py")], env=env,
                                      stdout=open(work / "server.log", "w"), stderr=subprocess.STDOUT)
            report("WARN", "docker", "skipped (--no-docker): CPU and memory limits not applied")
        else:
            build = ["docker", "build", "-t", "team-freeze", "."] + shlex.split(args.build_args)
            if args.dockerfile:
                build += ["-f", args.dockerfile]
            print("$ " + " ".join(build), flush=True)
            t0 = time.monotonic()
            process = subprocess.run(build, cwd=repo, capture_output=True, text=True)
            if process.returncode != 0:
                report("FAIL", "docker build", process.stderr[-600:])
                return finish(work, args.keep)
            report("OK", "docker build", f"{time.monotonic() - t0:.0f} s")
            # INTERFACE.md section 1, word for word except the port and the image name
            run = ["docker", "run", "-d", "--name", container, "-p", f"{args.port}:8000", "--cpus=4", "--memory=6g",
                   "-e", "OPENAI_API_KEY", "-e", "DB_PATH=/data/db.sqlite", "-e", "PORT=8000",
                   "-v", f"{data_dir}:/data", "team-freeze"]
            print("$ " + " ".join(run), flush=True)
            started = time.monotonic()
            sh(run)
        took = wait_health(url, 300, started, server)
        if took is None:
            report("FAIL", "/health 200 within 300 s", "never ready")
            return finish(work, args.keep, container if not args.no_docker else None, server)
        report("OK", "/health 200 within 300 s", f"{took:.1f} s")
        if not args.skip_tests:
            run_tests(repo, url, pristine, args.only, work / "report.json")
        model_check(repo)
        if not args.no_docker:
            stats = sh(["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", container], check=False).stdout
            report("OK", "memory after the run", stats.strip())
        return finish(work, args.keep, container if not args.no_docker else None, server)
    except subprocess.CalledProcessError as error:
        report("FAIL", "command", f"{' '.join(error.cmd)}: {(error.stderr or '')[-400:]}")
        return finish(work, args.keep, container if not args.no_docker else None, server)


def finish(work: Path, keep: bool, container: str | None = None, server=None) -> int:
    if server is not None:
        server.terminate()
    if container and not keep:
        subprocess.run(["docker", "rm", "-f", container], capture_output=True)
    if not keep:
        shutil.rmtree(work, ignore_errors=True)
    else:
        print(f"kept: {work}" + (f", container {container}" if container else ""))
    fails = [r for r in results if r[0] == "FAIL"]
    warns = [r for r in results if r[0] == "WARN"]
    print(f"\nFREEZE CHECK: {'FAIL' if fails else 'PASS'}  ({len(fails)} failed, {len(warns)} warnings)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
