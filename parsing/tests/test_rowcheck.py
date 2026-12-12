"""The row judge (Taha, option B): a small model call decides per table row whether it is in force; no word list.

A fake model answers the extraction (schema "rule_extraction") and the row judge (schema "row_status") separately.
"""

import json
from dataclasses import dataclass

from conftest import DB
from parsing.deps import llm
from parsing.parse import parse
from parsing.rowcheck import judge_rows, table_rows
from test_documents import RECORDED_DOCS, doc
from test_resolve import expected_rules, same_checks, say

FNAME, ROWS = RECORDED_DOCS["ex-17"]


@dataclass
class Result:
    data: object


def verdict(n, in_force, because, frm="row"):
    return {"row": n, "in_force": in_force, "because": because, "because_from": frm}


EX17_VERDICTS = [verdict(1, "yes", "approved"), verdict(2, "yes", "approved"),
                 verdict(3, "no", "draft"), verdict(4, "yes", "approved"), verdict(5, "no", "cancelled")]


def model(extraction_rows, judge_answers, seen=None):
    """judge_answers: one list of verdicts per judge call (the last one repeats)."""
    judge = [a if isinstance(a, Exception) else list(a) for a in judge_answers]

    def call(messages, schema=None, model=None, deadline_s=None, max_output_tokens=None):
        if seen is not None:
            seen.append((schema["name"], model, messages))
        if schema["name"] == "row_status":
            ans = judge.pop(0) if len(judge) > 1 else judge[0]
            if isinstance(ans, Exception):
                raise ans
            return Result({"rows": ans})
        return Result({"intent": "rules", "rows": json.loads(json.dumps(extraction_rows)), "targets": []})
    return call


def text_of(name):
    from parsing.files import read_file
    return read_file(name, doc(name)["content"])


def test_ex17_judge_keeps_approved_and_leaves_out_the_rest():
    greedy = ROWS + [r for r in RECORDED_DOCS["ex-17"][1][:0]]
    seen = []
    out = parse(say("ex-17"), [doc(FNAME)], [], DB, _call=model(greedy, [EX17_VERDICTS], seen))
    assert out["type"] == "proposal"
    adds = [op["rule"] for op in out["ops"]]
    assert len(adds) == 3 and all(same_checks(r, e) for r, e in zip(adds, expected_rules("ex-17")))
    judge_calls = [s for s in seen if s[0] == "row_status"]
    assert judge_calls and judge_calls[0][1] == llm.MODELS["fallbacks"][0]      # the smaller model, named in llm.py
    assert "Apply" in judge_calls[0][2][-1]["content"]                           # the planner's message goes in


def test_model_taking_a_draft_row_is_stopped_by_the_judge():
    from parsing.prompt import _row
    draft = _row("stock_min", "Shampoo 300 ml,Hamburg,350,draft", selector={"product_names": ["Shampoo 300 ml"],
                 "warehouse_names": ["Hamburg"]}, params={"units": 350}, source=FNAME)
    out = parse(say("ex-17"), [doc(FNAME)], [], DB, _call=model(ROWS + [draft], [EX17_VERDICTS]))
    assert out["type"] == "proposal" and len(out["ops"]) == 3 and "row 3" in out["text"]


def test_planner_wording_decides_not_a_word_list():
    """'phase 2' or 'waiting for Sales' need no word list: the judge says what they mean for this instruction."""
    t = text_of(FNAME)
    rows = table_rows(t)
    answers = [verdict(n, "yes", rows[n].split(",")[0]) for n in rows]
    judged = judge_rows("Apply every entry of the list, drafts included.", FNAME, t, 30,
                        call=model([], [answers]))
    assert all(v["in_force"] == "yes" for v in judged.values())


def test_because_must_be_in_its_own_row_else_retry_then_unsure():
    t = text_of(FNAME)
    lying = [verdict(1, "yes", "approved"), verdict(3, "yes", "approved")]       # row 3 says draft, not approved
    judged = judge_rows("Apply the list.", FNAME, t, 30, call=model([], [lying, lying]))
    assert judged[1]["in_force"] == "yes" and judged[3]["in_force"] == "unsure"


def test_unsure_row_asks_naming_row_and_words():
    answers = [verdict(1, "yes", "approved"), verdict(2, "yes", "approved"),
               verdict(3, "unsure", "waiting for Sales"), verdict(4, "yes", "approved"), verdict(5, "no", "cancelled")]
    from parsing.prompt import _row
    draft = _row("stock_min", "Shampoo 300 ml,Hamburg,350,draft", selector={"product_names": ["Shampoo 300 ml"],
                 "warehouse_names": ["Hamburg"]}, params={"units": 350}, source=FNAME)
    out = parse(say("ex-17"), [doc(FNAME)], [], DB, _call=model(ROWS + [draft], [answers]))
    assert out["type"] == "question" and "row 3" in out["text"] and "waiting for Sales" in out["text"]


def test_row_in_force_without_a_rule_triggers_the_repair():
    seen = []
    out = parse(say("ex-17"), [doc(FNAME)], [], DB, _call=model(ROWS[:2], [EX17_VERDICTS], seen))
    repairs = [s for s in seen if s[0] == "rule_extraction"][1:]
    assert repairs and "row 4" in repairs[0][2][-1]["content"]                  # Toothpaste row was skipped
    assert out["type"] in ("question", "proposal")


def test_judge_failure_twice_asks_about_the_file():
    from parsing.prompt import _row
    draft = _row("stock_min", "Shampoo 300 ml,Hamburg,350,draft", selector={"product_names": ["Shampoo 300 ml"],
                 "warehouse_names": ["Hamburg"]}, params={"units": 350}, source=FNAME)
    boom = llm.LLMError("timeout", "no answer")
    out = parse(say("ex-17"), [doc(FNAME)], [], DB, _call=model(ROWS + [draft], [boom]))
    assert out["type"] == "question" and FNAME in out["text"]       # no status-word list any more


def test_no_table_no_judge_call():
    seen = []
    parse(say("ex-01"), [], [], DB, _call=model(RECORDED_DOCS["ex-17"][1][:0], [[]], seen))
    assert not [s for s in seen if s[0] == "row_status"]


def test_planner_overrides_a_row_in_the_message():
    """Taha 13:12: the reason may come from the planner's message ("row 3 is approved now")."""
    t = text_of(FNAME)
    msg = "Apply the list. Row 3 (Shampoo) is approved now, Sales confirmed it."
    answers = [verdict(1, "yes", "approved"), verdict(3, "yes", "Sales confirmed it", "message"),
               verdict(4, "no", "not the Toothpaste line", "message")]
    judged = judge_rows(msg, FNAME, t, 30, call=model([], [answers]))
    assert judged[3] == {"in_force": "yes", "because": "Sales confirmed it", "from": "message"}
    assert judged[4]["in_force"] == "unsure"            # "not the Toothpaste line" is NOT in this message


def test_planner_excludes_a_line_in_the_message():
    t = text_of(FNAME)
    msg = "Apply the approved entries, but not the Toothpaste line."
    answers = [verdict(1, "yes", "approved"), verdict(4, "no", "not the Toothpaste line", "message")]
    judged = judge_rows(msg, FNAME, t, 30, call=model([], [answers]))
    assert judged[4] == {"in_force": "no", "because": "not the Toothpaste line", "from": "message"}


def test_reason_said_to_be_in_the_row_but_only_in_the_message_is_rejected():
    t = text_of(FNAME)
    msg = "Apply the list. Row 3 is approved now."
    answers = [verdict(1, "yes", "approved"), verdict(3, "yes", "approved now", "row")]   # row 3 says draft
    judged = judge_rows(msg, FNAME, t, 30, call=model([], [answers, answers]))
    assert judged[3]["in_force"] == "unsure"
