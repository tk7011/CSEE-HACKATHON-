"""Shared test setup for the parser: repo root on sys.path, the real data, the kit's expected rules."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT, ROOT / "shared", ROOT / "service"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

DB = str(ROOT / "data" / "db.sqlite")
FIXTURES = json.loads((ROOT / "shared" / "rules_fixtures.json").read_text())["cases"]
