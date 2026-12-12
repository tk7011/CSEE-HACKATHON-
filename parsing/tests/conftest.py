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


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _no_time_agent(request, monkeypatch):
    """Tests written before the time agent give their fake model one answer per extraction/repair call. The time
    agent is a separate call: off by default here, on in tests marked @pytest.mark.time_agent (test_timeagent.py)."""
    if request.node.get_closest_marker("time_agent") is None:
        import importlib
        parse_module = importlib.import_module("parsing.parse")   # the module (parsing.parse is also the function)
        monkeypatch.setattr(parse_module, "judge_weeks", lambda *a, **k: {})
    if request.node.get_closest_marker("number_agent") is None:
        import importlib
        parse_module = importlib.import_module("parsing.parse")
        monkeypatch.setattr(parse_module, "stated_numbers", lambda *a, **k: [])


def pytest_configure(config):
    config.addinivalue_line("markers", "time_agent: the time agent's second reading is called (fake model)")
    config.addinivalue_line("markers", "number_agent: the number agent's second reading is called (fake model)")


@pytest.fixture
def relation_says(monkeypatch):
    """Set what the relation agent (replace / both / unclear) answers in a test: relation_says("replace")."""
    import importlib
    parse_module = importlib.import_module("parsing.parse")

    def set_answer(decision):
        # the reason is the planner's own words (the start of the message), as the real agent must give it
        monkeypatch.setattr(parse_module, "relation",
                            lambda message, *a, **k: {"decision": decision, "because": message[:25]})
    return set_answer
