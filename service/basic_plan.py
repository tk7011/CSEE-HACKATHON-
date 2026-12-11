"""The basic plan (no rules), stored on disk so that the service is ready in seconds.

The kit's planner is deterministic (fixed seed, fixed workers, deterministic time limit), so the
basic plan only depends on the data. It takes ~4 minutes on 4 CPUs, against a 5-minute limit for
`/health`. So we store it in `service/cache/basic_plan_<hash of db.sqlite>.json` (committed for the kit's
data) and only solve at startup when the data differs from every stored file.

    python service/basic_plan.py [--db data/db.sqlite]     # (re)compute and store it
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CACHE_DIR = Path(__file__).resolve().parent / "cache"


def db_hash(db_path: str) -> str:
    digest = hashlib.sha256()
    with open(db_path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()[:16]


def cache_file(db_path: str) -> Path:
    return CACHE_DIR / f"basic_plan_{db_hash(db_path)}.json"


def valid_solution(solution) -> bool:
    return (isinstance(solution, dict) and solution.get("status") == "ok"
            and isinstance(solution.get("orders"), list) and len(solution["orders"]) > 0)


def load(db_path: str) -> dict | None:
    """The stored basic plan for this data, or None."""
    try:
        solution = json.loads(cache_file(db_path).read_text())
    except Exception:
        return None
    return solution if valid_solution(solution) else None


def store(db_path: str, solution: dict) -> None:
    """Best effort: the folder may be read-only in some setups."""
    try:
        CACHE_DIR.mkdir(exist_ok=True)
        path = cache_file(db_path)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(solution, indent=0))
        os.replace(tmp, path)
    except Exception as error:
        print(f"Could not store the basic plan: {error}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(REPO / "data" / "db.sqlite"))
    arguments = parser.parse_args()
    sys.path.insert(0, str(REPO))
    from solver import solve
    solution = solve([], arguments.db)
    if not valid_solution(solution):
        raise SystemExit(f"no basic plan: {solution.get('reason')}")
    store(arguments.db, solution)
    print(f"Stored {cache_file(arguments.db)}: cost {solution['cost']:,.0f}, {len(solution['orders'])} lines.")


if __name__ == "__main__":
    main()
