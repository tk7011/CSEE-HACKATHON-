"""The time agent: a second, independent reading of the weeks; agreement is the check (no word patterns).
Invented sentences only. The fake model answers the extraction call and the time call by their schema names."""

import json
from dataclasses import dataclass

import pytest

from conftest import DB
from parsing.deps import llm, rules
from parsing.parse import parse
from parsing.prompt import _change, _row, _table
from parsing.timeagent import calendar_text, judge_weeks, phrase, stated_weeks

pytestmark = pytest.mark.time_agent


@dataclass
class Result:
    data: object


def fake(tables, weeks_answers, seen=None):
    """tables: extraction/repair answers in order; weeks_answers: the time agent's answers in order."""
    tables = [json.loads(json.dumps(t)) for t in tables]
    weeks_answers = list(weeks_answers)

    def call(messages, schema=None, model=None, deadline_s=None, max_output_tokens=None):
        if seen is not None:
            seen.append((schema or {}).get("name"))
        if (schema or {}).get("name") == "rule_weeks":
            answer = weeks_answers.pop(0) if len(weeks_answers) > 1 else weeks_answers[0]
            if isinstance(answer, Exception):
                raise answer
            return Result(answer)
        return Result(tables.pop(0) if len(tables) > 1 else tables[0])
    return call


def weeks(*items):
    return {"rows": [{"row": i, "weeks": w, "why": "because"} for i, w in items]}


def adds(out):
    return [op["rule"] for op in out["ops"] if op["op"] == "add"]


BAN = dict(selector={"supplier_names": ["Lotavana Foods"]}, params={"max_units": 0})


def test_calendar_is_written_by_code_from_the_handbook():
    cal = calendar_text()
    assert "week 1: Monday 04 January 2027" in cal and "week 13: Monday 29 March 2027" in cal
    assert "week 5: Monday 01 February 2027" in cal and "(counts as February)" in cal


def test_agreement_is_accepted():
    msg = "From mid-February until the shelves are done in week 10, no orders to Lotavana."
    row = _row("line_max", "From mid-February until the shelves are done in week 10, no orders to Lotavana",
               when={"mode": "during", "from_week": 7, "to_week": 10}, **BAN)
    out = parse(msg, [], [], DB, _call=fake([_table([row])], [weeks((0, [7, 8, 9, 10]))]))
    assert out["type"] == "proposal" and adds(out)[0]["scope"]["weeks"] == [7, 8, 9, 10]


def test_disagreement_is_repaired_with_both_readings():
    msg = "No orders to Lotavana in the even weeks."
    wrong = _row("line_max", "No orders to Lotavana in the even weeks", when={"mode": "during", "weeks": [2, 4, 6]}, **BAN)
    right = _row("line_max", "No orders to Lotavana in the even weeks",
                 when={"mode": "during", "weeks": [2, 4, 6, 8, 10, 12]}, **BAN)
    seen = []
    out = parse(msg, [], [], DB, _call=fake([_table([wrong]), _table([right])],
                                            [weeks((0, [2, 4, 6, 8, 10, 12]))], seen))
    assert seen.count("extraction_table") + seen.count(None) >= 2 or len(seen) >= 3
    assert out["type"] == "proposal" and adds(out)[0]["scope"]["weeks"] == [2, 4, 6, 8, 10, 12]


def test_persistent_disagreement_asks_with_both_week_lists():
    msg = "No orders to Lotavana around carnival."
    row = _row("line_max", "No orders to Lotavana around carnival", when={"mode": "during", "weeks": [6]}, **BAN)
    out = parse(msg, [], [], DB, _call=fake([_table([row])], [weeks((0, [6, 7]))]))
    assert out["type"] == "question"
    assert "week 6" in out["text"] and "weeks 6 to 7" in out["text"]


def test_month_by_the_handbook_rule():
    msg = "Spend at most 20,000 euros on drinks in March."
    row = _row("sum_limit", "Spend at most 20,000 euros on drinks in March", selector={"category": ["Drinks"]},
               when={"mode": "during", "months": ["March"]},
               params={"measure": "spend", "op": "<=", "value": 20000})
    out = parse(msg, [], [], DB, _call=fake([_table([row])], [weeks((0, [9, 10, 11, 12, 13]))]))
    assert out["type"] == "proposal" and adds(out)[0]["scope"]["weeks"] == rules.MONTH_WEEKS[3]


def test_only_in_compares_the_allowed_weeks():
    msg = "Order from Lotavana only in odd weeks."
    row = _row("line_max", "Order from Lotavana only in odd weeks",
               when={"mode": "only_in", "every_n_weeks": 2, "start_week": 1}, **BAN)
    out = parse(msg, [], [], DB, _call=fake([_table([row])], [weeks((0, [1, 3, 5, 7, 9, 11, 13]))]))
    assert out["type"] == "proposal" and adds(out)[0]["scope"]["weeks"] == [2, 4, 6, 8, 10, 12]


def test_data_change_given_as_dates_is_checked_too():
    msg = "From 8 to 21 March, Munich can only use 70% of its space."
    row = _row("data_change", "From 8 to 21 March, Munich can only use 70% of its space",
               when={"mode": "during", "from_date": "2027-03-08", "to_date": "2027-03-21"},
               changes=[_change("capacity_pct", warehouse="Munich", value=70, change="remaining")])
    out = parse(msg, [], [], DB, _call=fake([_table([row])], [weeks((0, [10, 11]))]))
    assert out["type"] == "proposal"
    assert adds(out)[0]["params"]["changes"]["capacity_pct"][0]["weeks"] == [10, 11]


def test_no_time_words_agree_on_all_weeks():
    msg = "Keep 12 days of stock for snacks."
    row = _row("stock_min", "Keep 12 days of stock for snacks", selector={"category": ["Snacks"]}, params={"days": 12})
    out = parse(msg, [], [], DB, _call=fake([_table([row])], [weeks((0, None))]))
    assert out["type"] == "proposal" and adds(out)[0]["scope"]["weeks"] is None


def test_time_agent_failure_keeps_the_main_reading():
    msg = "No orders to Lotavana in week 3."
    row = _row("line_max", "No orders to Lotavana in week 3", when={"mode": "during", "weeks": [3]}, **BAN)
    out = parse(msg, [], [], DB, _call=fake([_table([row])], [llm.LLMError("network", "down")]))
    assert out["type"] == "proposal" and adds(out)[0]["scope"]["weeks"] == [3]


def test_judge_weeks_cleans_its_answer_and_names_no_model():
    calls = []

    def call(messages, schema=None, model=None, deadline_s=None, max_output_tokens=None):
        calls.append((schema["name"], model, deadline_s, messages[1]["content"]))
        return Result({"rows": [{"row": 0, "weeks": [3, 3, 14, 2], "why": "x"}, {"row": 9, "weeks": [1], "why": ""},
                                {"row": 1, "weeks": list(range(1, 14)), "why": "all"}]})
    out = judge_weeks([(0, {"quote": "a"}, ""), (1, {"quote": "b"}, "")], 30, call=call)
    assert out == {0: {"weeks": [2, 3], "why": "x"}, 1: {"weeks": None, "why": "all"}}
    assert calls[0][0] == "rule_weeks" and calls[0][1] == (llm.MODELS.get("fallbacks") or [None])[0]
    assert calls[0][2] == 30 and 'Rule 0 (rule): "a"' in calls[0][3]


def test_phrases_and_stated_weeks():
    assert phrase([7, 8, 9, 10]) == "weeks 7 to 10" and phrase([4]) == "week 4" and phrase(None) == "all weeks"
    assert stated_weeks({"mode": "only_in", "weeks": [1, 3]}) == [1, 3]
    assert stated_weeks({"mode": "all"}) is None


def test_time_question_saves_the_main_reading_as_written():
    msg = "No orders to Lotavana around carnival."
    row = _row("line_max", "No orders to Lotavana around carnival", when={"mode": "during", "weeks": [6]}, **BAN)
    out = parse(msg, [], [], DB, _call=fake([_table([row])], [weeks((0, [6, 7]))]))
    assert out["type"] == "question" and out["pending"]["literal_ops"][0]["rule"]["scope"]["weeks"] == [6]
