"""Ambiguity (slice 3 T3): ask only when the two readings give different checks. Invented scenarios, offline:
a fake model returns prepared rows."""

import json
from dataclasses import dataclass

import pytest

from conftest import DB
from parsing.deps import llm, rules
from parsing.prompt import _row
from parsing.readings import (READINGS_SCHEMA, ambiguity_answer, describe_option, same_plan, two_readings)
from parsing.resolve import row_to_rule

DATA = rules.load_data(DB)


@dataclass
class Result:
    data: object


def fake(answer, seen=None):
    def call(messages, schema=None, model=None, deadline_s=None, max_output_tokens=None):
        if seen is not None:
            seen.append({"messages": messages, "schema": schema, "model": model, "deadline_s": deadline_s})
        return Result(json.loads(json.dumps(answer)))
    return call


def rule_of(row, message):
    rule, issues, _ = row_to_rule(row, DATA, message)
    assert not issues, issues
    return rule


def only_in_country(country):
    """Products whose suppliers are ALL in `country` (computed from the lanes, as reading B means it)."""
    sups = {}
    for (s, p) in DATA["lanes"]:
        sups.setdefault(p, set()).add(rules.COUNTRY_CODES.get(DATA["suppliers"][s]["country"],
                                                               DATA["suppliers"][s]["country"]))
    return sorted(DATA["products"][p]["name"] for p, cs in sups.items() if cs == {country})


# ---- "Keep 30 days for products from Spain." In the data Coconut Water, Tomato Passata and Surface Cleaner have a
# Spanish AND a non-Spanish supplier, so "any supplier in Spain" (5 products) and "only Spanish suppliers" (2) differ.
SPAIN_MSG = "Keep 30 days for products from Spain."
SPAIN_QUOTE = "Keep 30 days for products from Spain"
SPAIN_UNCLEAR = [{"what": "which products count as from Spain", "reading_a": "any supplier in Spain",
                  "reading_b": "only suppliers in Spain"}]


def spain_rows():
    a = _row("stock_min", SPAIN_QUOTE, selector={"product_supplier_country": ["Spain"]}, params={"days": 30})
    b = _row("stock_min", SPAIN_QUOTE, selector={"product_names": only_in_country("Spain")}, params={"days": 30})
    return a, b


def test_spain_readings_differ_and_the_question_lists_both_product_sets():
    row_a, row_b = spain_rows()
    assert only_in_country("Spain") == ["Lime Soda 330 ml", "Olive Oil 500 ml"]
    a, b = rule_of(row_a, SPAIN_MSG), rule_of(row_b, SPAIN_MSG)
    assert not same_plan(a, b, DATA)

    text, cause, pending = ambiguity_answer(SPAIN_MSG, a, b, DATA)
    assert cause["kind"] == "ambiguous"
    assert set(cause["products"]) == {7, 18, 27}            # the products only reading A covers
    assert set(cause["mention"]) == {"Coconut Water 500 ml", "Tomato Passata 700 g", "Surface Cleaner 750 ml"}
    for name in cause["mention"] + ["Lime Soda 330 ml", "Olive Oil 500 ml"]:
        assert name in text
    assert "A)" in text and "B)" in text and "(as written)" in text.split("\n")[1]
    assert [o["label"] for o in pending["options"]] == ["A", "B"]
    assert pending["options"][1]["ops"] == [{"op": "add", "rule": b}]
    assert pending["literal_ops"] == [{"op": "add", "rule": a}]
    _, _, p2 = ambiguity_answer(SPAIN_MSG, a, b, DATA, literal=1)
    assert p2["literal_ops"] == [{"op": "add", "rule": b}]


def test_drinks_in_both_warehouses_is_the_same_plan():
    msg = "Keep 30 days of stock for drinks."
    quote = "Keep 30 days of stock for drinks"
    a = rule_of(_row("stock_min", quote, selector={"category": ["Drinks"]}, params={"days": 30}), msg)
    b = rule_of(_row("stock_min", quote, selector={"category": ["Drinks"], "warehouse_names": ["Hamburg", "Munich"]},
                     params={"days": 30}), msg)
    assert same_plan(a, b, DATA)


def test_two_readings_returns_two_rows_and_passes_model_and_deadline():
    row_a, row_b = spain_rows()
    original = _row("stock_min", SPAIN_QUOTE, selector={"product_supplier_country": ["Spain"]}, params={"days": 30},
                    unclear=SPAIN_UNCLEAR)
    seen = []
    got_a, got_b = two_readings(SPAIN_MSG, original, [], 42.0, call=fake({"readings": [row_a, row_b]}, seen))
    assert got_a["selector"] == row_a["selector"] and got_b["selector"] == row_b["selector"]
    assert got_a["quote"] == SPAIN_QUOTE and got_a["unclear"] == [] and got_b["unclear"] == []

    assert len(seen) == 1
    call = seen[0]
    assert call["deadline_s"] == 42.0
    assert call["model"] == (llm.MODELS.get("fallbacks") or [None])[0]
    assert call["schema"] is READINGS_SCHEMA
    prompt = "\n".join(m["content"] for m in call["messages"])
    assert SPAIN_MSG in prompt
    assert "which products count as from Spain" in prompt and "only suppliers in Spain" in prompt
    assert "Castorella Alimentos" in prompt and "Olive Oil 500 ml" in prompt   # the data names block


@pytest.mark.parametrize("answer", [
    {"readings": [spain_rows()[0]]},                        # one row
    {"readings": "two readings"},                           # garbage
    {"readings": [{"type": "stock_min"}, {"type": "stock_min"}]},   # rows without fields
    {"readings": [dict(spain_rows()[0], type="nonsense"), spain_rows()[1]]},
    None,
])
def test_two_readings_rejects_unusable_answers(answer):
    original = _row("stock_min", SPAIN_QUOTE, unclear=SPAIN_UNCLEAR, params={"days": 30})
    with pytest.raises(llm.LLMError):
        two_readings(SPAIN_MSG, original, [], 10.0, call=fake(answer))


def test_readings_schema_reuses_the_extraction_row():
    from parsing.schema import EXTRACTION_SCHEMA
    items = READINGS_SCHEMA["schema"]["properties"]["readings"]["items"]
    assert items == EXTRACTION_SCHEMA["schema"]["properties"]["rows"]["items"]
    assert READINGS_SCHEMA["strict"] and READINGS_SCHEMA["schema"]["required"] == ["readings"]


def test_describe_option_names_products_and_truncates_long_lists():
    msg = "Keep 20 days of stock for everything in Munich."
    everything = rule_of(_row("stock_min", "Keep 20 days of stock for everything in Munich",
                              selector={"warehouse_names": ["Munich"]}, params={"days": 20}), msg)
    text = describe_option(everything, DATA)
    assert "and 22 more" in text and "Coconut Chips 100 g" in text and len(text) <= 300

    drinks = rule_of(_row("stock_min", "drinks", selector={"category": ["Drinks"]}, params={"days": 30}), "drinks")
    text = describe_option(drinks, DATA)
    assert "Coconut Water 500 ml" in text and "Cold Brew Coffee 250 ml" in text and "more" not in text

    snacks_pantry = rule_of(_row("stock_min", "x", selector={"category": ["Snacks", "Pantry"]}, params={"days": 9}),
                            "x")
    text = describe_option(snacks_pantry, DATA)
    assert "and 4 more" in text and len(text) <= 300


def test_readings_that_differ_in_weeks_say_each_rhythm_in_plain_words():
    # exam x-406 (invented wording here): "every other week" starting in week 1 or week 2
    from parsing.readings import ambiguity_answer
    base = {"type": "line_max", "description": "x", "params": {"max_units": 0},
            "source": {"quote": "Order from Siamelle only every other week"}}
    a = {**base, "scope": {"suppliers": [4], "products": None, "warehouses": None, "weeks": [2, 4, 6, 8, 10, 12]}}
    b = {**base, "scope": {"suppliers": [4], "products": None, "warehouses": None, "weeks": [1, 3, 5, 7, 9, 11, 13]}}
    text, cause, _ = ambiguity_answer("Order from Siamelle only every other week.", a, b, DATA)
    assert "every second week starting in week 2" in text and "every second week starting in week 1" in text
    assert "week 1" in cause["mention"] and "week 2" in cause["mention"]
