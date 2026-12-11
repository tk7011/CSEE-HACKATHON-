"""Robustness smoke test for the service: odd input must never break the interface.

    python eval/smoke_test.py --url http://localhost:8000 --db /path/to/the/db.sqlite/the/service/uses

Checks: every call answers valid JSON of the right shape; malformed bodies, unknown files and
bad base64 give a valid answer type; /approve without a proposal returns the plan; /reset restores
db.sqlite byte for byte (also after a table is added and a value changed); GET /rules is fast.
Exit code 1 if any check fails.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sqlite3
import sys
import time
import urllib.error
import urllib.request

ANSWER_TYPES = {"proposal", "question", "data_gap", "decline"}
FAILURES = []


def call(url: str, method: str, path: str, body=None, raw: bytes | None = None, timeout=300):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    request = urllib.request.Request(url + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, payload = response.status, response.read()
    except urllib.error.HTTPError as error:
        status, payload = error.code, error.read()
    seconds = time.monotonic() - started
    try:
        parsed = json.loads(payload)
    except Exception:
        parsed = None
    return status, parsed, seconds


def check(name: str, ok: bool, detail="") -> None:
    print(f"{'ok  ' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        FAILURES.append(name)


def is_answer(a) -> bool:
    return isinstance(a, dict) and a.get("type") in ANSWER_TYPES and isinstance(a.get("text"), str)


def is_plan(p) -> bool:
    return isinstance(p, dict) and isinstance(p.get("orders"), list)


def sha(path: str) -> str:
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--db", help="the db.sqlite the service uses (for the reset check)")
    a = parser.parse_args()
    url = a.url.rstrip("/")

    status, body, s = call(url, "GET", "/health")
    check("health 200", status == 200, f"({s:.2f} s)")
    status, body, s = call(url, "POST", "/reset", {})
    check("reset", status == 200 and isinstance(body, dict), f"({s:.2f} s)")
    _, basic, _ = call(url, "GET", "/plan")
    check("plan after reset", is_plan(basic) and len(basic["orders"]) > 0)

    odd_messages = {
        "empty body": dict(raw=b""),
        "not json": dict(raw=b"{this is not json"),
        "json list": dict(body=[1, 2, 3]),
        "text null": dict(body={"text": None, "files": []}),
        "text number": dict(body={"text": 42}),
        "files not a list": dict(body={"text": "Keep 30 days of stock of drinks.", "files": "x"}),
        "file not a dict": dict(body={"text": "See file.", "files": ["abc", 3]}),
        "bad base64": dict(body={"text": "See file.", "files": [{"name": "a.pdf", "content_base64": "%%%"}]}),
        "unknown file type": dict(body={"text": "See file.", "files": [
            {"name": "photo.png", "content_base64": base64.b64encode(b"\x89PNG\r\n\x1a\n" + bytes(200)).decode()}]}),
        "binary pdf junk": dict(body={"text": "Rules attached.", "files": [
            {"name": "policy.pdf", "content_base64": base64.b64encode(bytes(range(256)) * 50).decode()}]}),
        "huge text": dict(body={"text": "Keep stock. " * 20000, "files": []}),
        "unicode": dict(body={"text": "Bitte 30 Tage Sicherheitsbestand für Getränke — ✓ 😀", "files": []}),
    }
    for name, kwargs in odd_messages.items():
        status, answer, s = call(url, "POST", "/message", **kwargs)
        check(f"message: {name}", status == 200 and is_answer(answer), f"({s:.2f} s) {answer}"[:160])

    status, plan, _ = call(url, "POST", "/approve", {})
    check("approve without proposal returns the plan", status == 200 and is_plan(plan))
    check("plan unchanged without approval", plan == basic or plan["orders"] == basic["orders"])
    for path in ("/health/", "/plan?x=1", "/rules/"):
        status, body, _ = call(url, "GET", path)
        check(f"GET {path}", status == 200)
    status, body, s = call(url, "GET", "/rules")
    check("rules fast", status == 200 and isinstance(body, dict) and isinstance(body.get("rules"), list) and s < 5,
          f"({s:.2f} s)")

    if a.db:
        before = sha(a.db)
        con = sqlite3.connect(a.db)
        con.execute("CREATE TABLE IF NOT EXISTS smoke_extra (x INTEGER)")
        con.execute("INSERT INTO smoke_extra VALUES (1)")
        con.execute("UPDATE Supplier SET Name = Name || ' (changed)'")
        con.commit()
        con.close()
        check("db was changed for the test", sha(a.db) != before)
        status, body, s = call(url, "POST", "/reset", {})
        check("reset restores db byte for byte", status == 200 and sha(a.db) == before, f"({s:.2f} s)")
        con = sqlite3.connect(a.db)
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        con.close()
        check("added table removed by reset", "smoke_extra" not in tables)

    print(f"\n{len(FAILURES)} failed" + (f": {', '.join(FAILURES)}" if FAILURES else ""))
    sys.exit(1 if FAILURES else 0)


if __name__ == "__main__":
    main()
