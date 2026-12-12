"""Task 4: the extraction call passes the schema and the time left; the repair round sends the problems back."""

from dataclasses import dataclass

import pytest

from parsing.deps import llm
from parsing.extract import extract, repair
from parsing.schema import EXTRACTION_SCHEMA

TABLE = {"intent": "new_rules", "rows": [], "targets": []}
MSG = "Keep 3 weeks of stock for pantry items in Munich."


@dataclass
class Result:
    data: object


def test_extract_passes_schema_and_deadline():
    seen = {}

    def fake(messages, schema=None, model=None, deadline_s=None, max_output_tokens=None):
        seen.update(schema=schema, deadline=deadline_s, last=messages[-1]["content"])
        return Result(TABLE)

    assert extract(MSG, {"message": MSG}, [], 42.0, call=fake) == TABLE
    assert seen["schema"] is EXTRACTION_SCHEMA and seen["deadline"] == 42.0 and MSG in seen["last"]


def test_repair_sends_previous_table_and_problems():
    seen = []

    def fake(messages, schema=None, model=None, deadline_s=None, max_output_tokens=None):
        seen.extend(messages)
        return Result(TABLE)

    repair(TABLE, ["the quote 'keep 9 weeks' is not in the message"], MSG, {"message": MSG}, [], 30.0, call=fake)
    assert seen[-2]["role"] == "assistant"                       # our previous answer
    assert "keep 9 weeks" in seen[-1]["content"] and "not in the message" in seen[-1]["content"]


def test_llm_errors_pass_through():
    def boom(*a, **k):
        raise llm.LLMError("timeout", "no answer")

    with pytest.raises(llm.LLMError):
        extract(MSG, {"message": MSG}, [], 10.0, call=boom)


def test_non_object_answer_is_an_error():
    def odd(*a, **k):
        return Result(["not", "a", "table"])

    with pytest.raises(llm.LLMError):
        extract(MSG, {"message": MSG}, [], 10.0, call=odd)
