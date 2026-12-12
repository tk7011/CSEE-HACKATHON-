"""Numbers written in words: a second reading; its words must be in the quote; values must agree. Invented."""

import json
from dataclasses import dataclass

import pytest

from conftest import DB
from parsing.deps import llm
from parsing.numagent import stated_numbers
from parsing.parse import parse
from parsing.prompt import _row, _table

pytestmark = pytest.mark.number_agent


@dataclass
class Result:
    data: object


def fake(tables, numbers):
    tables = [json.loads(json.dumps(t)) for t in tables]

    def call(messages, schema=None, model=None, deadline_s=None, max_output_tokens=None):
        if (schema or {}).get("name") == "stated_numbers":
            return Result({"numbers": numbers})
        return Result(tables.pop(0) if len(tables) > 1 else tables[0])
    return call


MSG = "Never order more than one and a half thousand units of Lime Soda from Brenkhof in a week."
Q = "Never order more than one and a half thousand units of Lime Soda from Brenkhof in a week"
ROW = _row("line_max", Q, selector={"product_names": ["Lime Soda 330 ml"], "supplier_names": ["Brenkhof Produktion"]},
           params={"max_units": 1500})


def test_number_in_words_is_accepted_when_the_second_reading_agrees():
    out = parse(MSG, [], [], DB, _call=fake([_table([ROW])], [{"words": "one and a half thousand", "value": 1500}]))
    assert out["type"] == "proposal", out["text"]
    assert [r for r in (op["rule"] for op in out["ops"])][0]["params"]["max_units"] == 1500


def test_a_different_value_is_not_accepted():
    bad = dict(ROW, params=dict(ROW["params"], max_units=15000))
    out = parse(MSG, [], [], DB, _call=fake([_table([bad]), _table([bad])],
                                            [{"words": "one and a half thousand", "value": 1500}]))
    assert out["type"] == "question"


def test_words_not_in_the_quote_are_ignored():
    vals = stated_numbers(Q, 10, call=lambda *a, **k: Result({"numbers": [
        {"words": "fifteen hundred", "value": 1500}, {"words": "one and a half thousand", "value": 1500.0}]}))
    assert vals == [1500.0]
    with pytest.raises(llm.LLMError):
        stated_numbers(Q, 10, call=lambda *a, **k: Result({"oops": 1}))
