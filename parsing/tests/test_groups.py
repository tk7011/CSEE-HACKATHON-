"""The group agent: groups the data has no name for, decided per supplier/product by a model, checked by code.
Invented sentences only (no region tables, no word lists)."""

import json
from dataclasses import dataclass

import pytest

from conftest import DB
from parsing.deps import llm, rules
from parsing.groups import judge_group
from parsing.parse import parse
from parsing.prompt import _change, _row, _table

DATA = rules.load_data(DB)
SUPPLIERS = {s["name"]: i for i, s in DATA["suppliers"].items()}


@dataclass
class Result:
    data: object


def members(**decisions):
    """decisions: supplier name with spaces as _ -> in/out/cant_tell; every other supplier 'out'."""
    named = {k.replace("_", " "): v for k, v in decisions.items()}
    return {"members": [{"name": n, "member": named.get(n, "out"), "because": "x"} for n in SUPPLIERS]}


def fake(tables, groups, seen=None):
    tables = [json.loads(json.dumps(t)) for t in tables]
    groups = list(groups)

    def call(messages, schema=None, model=None, deadline_s=None, max_output_tokens=None):
        name = (schema or {}).get("name")
        if seen is not None:
            seen.append((name, messages))
        if name == "group_members":
            g = groups.pop(0) if len(groups) > 1 else groups[0]
            if isinstance(g, Exception):
                raise g
            return Result(g)
        return Result(tables.pop(0) if len(tables) > 1 else tables[0])
    return call


def adds(out):
    return [op["rule"] for op in out["ops"] if op["op"] == "add"]


MSG = "No more orders to suppliers outside the EU."
Q = "No more orders to suppliers outside the EU"
ROW = _row("line_max", Q, params={"max_units": 0}, group={"of": "suppliers", "said": "outside the EU"})


def test_a_supplier_without_a_country_is_a_data_gap_then_included_after_the_fix():
    first = parse(MSG, [], [], DB, _call=fake([_table([ROW])], [members(Lotavana_Foods="in", Siamelle_Naturals="in",
                                                                        Mekoralis_Trading="cant_tell")]))
    assert first["type"] == "data_gap", first["text"]
    assert "Mekoralis Trading" in first["text"] and "country" in first["text"]
    assert first["pending"]["rows"]
    t2 = _table([_row("data_change", "Mekoralis Trading is based in Vietnam", changes=[
        _change("attribute", supplier="Mekoralis Trading", field="country", value="Vietnam")])], reply="value")
    out = parse("Mekoralis Trading is based in Vietnam.", [], [], DB, pending=first["pending"],
                _call=fake([t2], [members(Lotavana_Foods="in", Siamelle_Naturals="in", Mekoralis_Trading="in")]))
    assert out["type"] == "proposal", out["text"]
    ban = [r for r in adds(out) if r["type"] == "line_max"][0]
    assert sorted(ban["scope"]["suppliers"]) == sorted(SUPPLIERS[n] for n in
                                                       ("Lotavana Foods", "Siamelle Naturals", "Mekoralis Trading"))


def test_members_become_the_rule_and_need_not_be_in_the_message():
    msg = "Keep 20 days of stock for everything we buy from Asian suppliers."
    row = _row("stock_min", "Keep 20 days of stock for everything we buy from Asian suppliers", params={"days": 20},
               group={"of": "suppliers", "said": "Asian suppliers"})
    data = rules.apply_rule_changes(DATA, [])
    out = parse(msg, [], [], DB, _call=fake([_table([row])], [members(Lotavana_Foods="in", Siamelle_Naturals="in",
                                                                      Mekoralis_Trading="out")]))
    assert out["type"] == "proposal", out["text"]
    products = {p for (s, p) in data["lanes"] if s in (SUPPLIERS["Lotavana Foods"], SUPPLIERS["Siamelle Naturals"])}
    assert set(adds(out)[0]["scope"]["products"]) == products


def test_nobody_in_the_group_is_a_question():
    row = _row("line_max", "No orders to African suppliers", params={"max_units": 0},
               group={"of": "suppliers", "said": "African suppliers"})
    out = parse("No orders to African suppliers.", [], [], DB, _call=fake([_table([row])], [members()]))
    assert out["type"] == "question" and "African suppliers" in out["text"]


def test_borderline_member_with_the_data_present_is_proposed_without_it_and_named():
    # live x-508 (invented here): the data is all there, only the meaning is borderline -> propose, say so
    row = _row("line_max", "No orders to our overseas partners", params={"max_units": 0},
               group={"of": "suppliers", "said": "overseas partners"})
    out = parse("No orders to our overseas partners.", [], [], DB,
                _call=fake([_table([row])], [members(Lotavana_Foods="in", Castorella_Alimentos="cant_tell")]))
    assert out["type"] == "proposal" and "Castorella Alimentos" in out["text"]
    assert adds(out)[0]["scope"]["suppliers"] == [SUPPLIERS["Lotavana Foods"]]


def test_only_borderline_members_is_a_question():
    row = _row("line_max", "No orders to our overseas partners", params={"max_units": 0},
               group={"of": "suppliers", "said": "overseas partners"})
    out = parse("No orders to our overseas partners.", [], [], DB,
                _call=fake([_table([row])], [members(Castorella_Alimentos="cant_tell")]))
    assert out["type"] == "question" and "Castorella Alimentos" in out["text"]


def test_group_agent_failure_asks_instead_of_guessing():
    out = parse(MSG, [], [], DB, _call=fake([_table([ROW])], [llm.LLMError("network", "down")]))
    assert out["type"] == "question" and "outside the EU" in out["text"]


def test_an_answer_that_skips_a_supplier_is_not_used():
    partial = {"members": [{"name": "Lotavana Foods", "member": "in", "because": "x"}]}
    call = fake([], [partial])
    with pytest.raises(llm.LLMError):
        judge_group("outside the EU", "suppliers", DATA, 30, call=call)


def test_products_group():
    msg = "Toiletries need 25 days of stock."
    row = _row("stock_min", "Toiletries need 25 days of stock", params={"days": 25},
               group={"of": "products", "said": "toiletries"})
    picked = {"Shampoo 300 ml", "Toothpaste 75 ml", "Hand Soap 300 ml"}
    answer = {"members": [{"name": p["name"], "member": "in" if p["name"] in picked else "out", "because": ""}
                          for p in DATA["products"].values()]}
    out = parse(msg, [], [], DB, _call=fake([_table([row])], [answer]))
    assert out["type"] == "proposal"
    assert {DATA["products"][p]["name"] for p in adds(out)[0]["scope"]["products"]} == picked
