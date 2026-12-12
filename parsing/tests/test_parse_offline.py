"""Task 5: the whole parse() with a fake model (no network): proposals for ex-01..07, and every failure path
returns a valid answer instead of raising."""

import json
from dataclasses import dataclass

import pytest

from conftest import DB, FIXTURES
from parsing.deps import llm, rules
from parsing.parse import ANSWER_TYPES, parse
from parsing.prompt import _row
from test_resolve import RECORDED, expected_rules, same_checks, say


@dataclass
class Result:
    data: object


def table(rows, intent="new_rules"):
    return {"intent": intent, "rows": rows, "targets": []}


def stand_in_judge(messages):
    """The row judge's answer as a model would give it, for tests that are not about the judge: a table row whose
    status cell says draft/cancelled is not in force unless the planner's message asks for drafts. (Test-side
    stand-in for the model; the parser itself has no word list.)"""
    import re
    text = messages[-1]["content"]
    wants_drafts = "draft" in text.split("Table", 1)[0].lower() if "Table" in text else False
    rows = []
    for n, line in re.findall(r"^row (\d+): (.*)$", text, re.M):
        cells = [c.strip() for c in line.split(",")]
        status = next((c for c in cells if c.lower() in ("draft", "cancelled")), None)
        if wants_drafts:    # "the draft ... as well": the planner means the draft row (the rest is in place)
            off = not (status or "").lower() == "draft"
            rows.append({"row": int(n), "in_force": "no" if off else "yes",
                         "because": "Apply the draft minimum from the list as well" if off else status,
                         "because_from": "message" if off else "row"})
            continue
        off = status is not None
        rows.append({"row": int(n), "in_force": "no" if off else "yes",
                     "because": status if off else cells[0], "because_from": "row"})
    return {"rows": rows}


def fake_returning(t):
    def call(messages, schema=None, model=None, deadline_s=None, max_output_tokens=None):
        if (schema or {}).get("name") == "row_status":
            return Result(stand_in_judge(messages))
        return Result(json.loads(json.dumps(t)))
    return call


def fake_sequence(tables):
    seq = list(tables)
    calls = []

    def call(messages, schema=None, model=None, deadline_s=None, max_output_tokens=None):
        if (schema or {}).get("name") == "row_status":
            return Result(stand_in_judge(messages))
        calls.append(deadline_s)
        return Result(json.loads(json.dumps(seq.pop(0))))
    call.calls = calls
    return call


@pytest.mark.parametrize("case", sorted(RECORDED))
def test_recorded_table_gives_fixture_proposal(case):
    out = parse(say(case), [], [], DB, _call=fake_returning(table(RECORDED[case])))
    assert out["type"] == "proposal", out
    adds = [op["rule"] for op in out["ops"] if op["op"] == "add"]
    assert len(adds) == len(expected_rules(case))
    assert all("id" not in r for r in adds)
    assert all(same_checks(r, e) for r, e in zip(adds, expected_rules(case)))
    assert all(r["source"]["quote"] in say(case) for r in adds)
    assert all(r["description"] in out["text"] for r in adds)


MSG = "Keep 30 days of safety stock for all drinks."
GOOD = table(RECORDED["ex-01"])
BAD_QUOTE = table([_row("stock_min", "keep 45 days of stock for every snack", selector={"category": ["Drinks"]},
                        params={"days": 30})])
BAD_NUMBER = table([_row("stock_min", "Keep 30 days of safety stock for all drinks", selector={"category": ["Drinks"]},
                         params={"days": 45})])


def test_invented_quote_repaired_once_then_asks():
    call = fake_sequence([BAD_QUOTE, BAD_QUOTE])
    out = parse(MSG, [], [], DB, _call=call)
    assert out["type"] == "question" and out["pending"]["original_text"] == MSG
    assert len(call.calls) == 2                                   # one extraction + one repair, no more


def test_repair_fixes_an_invented_number():
    out = parse(MSG, [], [], DB, _call=fake_sequence([BAD_NUMBER, GOOD]))
    assert out["type"] == "proposal"


def test_no_rule_found_asks():
    out = parse("thanks!", [], [], DB, _call=fake_returning(table([], intent="not_a_rule")))
    assert out["type"] == "question" and out["pending"]["original_text"] == "thanks!"


def test_unsupported_row_declines():
    out = parse("make the trucks greener", [], [], DB,
                _call=fake_returning(table([_row("unsupported", "make the trucks greener")])))
    assert out["type"] == "decline" and out["cause"]["kind"] == "unsupported"


def test_llm_error_gives_fallback():
    def boom(*a, **k):
        raise llm.LLMError("timeout", "no answer")
    out = parse(MSG, [], [], DB, _call=boom)
    assert out["type"] == "question" and out["pending"]["original_text"] == MSG


def test_unknown_crash_never_raises():
    def weird(*a, **k):
        return Result({"intent": "new_rules", "rows": [{"type": "stock_min"}], "targets": []})
    out = parse(MSG, [], [], DB, _call=weird)
    assert out["type"] in ANSWER_TYPES and isinstance(out["text"], str)


def test_question_names_the_cause():
    t = table([_row("stock_min", "Keep 30 days of safety stock for all drinks",
                    selector={"product_names": ["Zebra Juice"]}, params={"days": 30})])
    msg = "Keep 30 days of safety stock for all drinks"
    out = parse(msg, [], [], DB, _call=fake_returning(t))
    assert out["type"] == "question"
    assert out["cause"]["mention"] and all(m.lower() in out["text"].lower() for m in out["cause"]["mention"])


def test_missing_number_asks_and_names_it():
    msg = "We need more safety stock for drinks."
    t = table([_row("stock_min", "We need more safety stock for drinks", selector={"category": ["Drinks"]})])
    out = parse(msg, [], [], DB, _call=fake_returning(t))
    assert out["type"] == "question" and "days" in out["text"].lower()


def test_typo_is_said_in_the_proposal():
    msg = "Do not order from Castorela in weeks 2 to 4."
    t = table([_row("line_max", "Do not order from Castorela in weeks 2 to 4",
                    selector={"supplier_names": ["Castorela"]}, when={"mode": "during", "from_week": 2, "to_week": 4},
                    params={"max_units": 0})])
    out = parse(msg, [], [], DB, _call=fake_returning(t))
    assert out["type"] == "proposal" and "Castorella Alimentos" in out["text"]


def test_model_gets_the_time_left():
    call = fake_sequence([GOOD])
    parse(MSG, [], [], DB, _call=call)
    assert 0 < call.calls[0] <= 90
