"""Fixes from the first live run with the real model (Iram, 2026-12-12 10:28, --reworded: 42/44).

1. ex-04 reword 1, "only in odd weeks (1, 3, 5, ...)": the model listed weeks 1, 3, 5 and the rule blocked 7-13.
   Code now reads a list that goes on ("...", "etc.") and "odd / even weeks" as a rhythm up to week 13.
2. ex-05 reword 2, "München": not a parser bug. live_check.py read the JSON files with Windows' default encoding
   (cp1252), so the parser got "MÃ¼nchen". The tool now reads UTF-8; the service gets UTF-8 JSON anyway."""

import pytest

from conftest import DB
from parsing.parse import parse
from parsing.prompt import _row
from parsing.resolve import continue_rhythm, weeks_of
from test_parse_offline import fake_returning, table
from test_resolve import expected_rules, same_checks

ODD = "Brenkhof gets orders only in odd weeks (1, 3, 5, ...), unless a product is down to less than 10 days of stock."


@pytest.mark.parametrize("when", [
    {"mode": "only_in", "weeks": [1, 3, 5]},                          # what the model answered live
    {"mode": "only_in", "every_n_weeks": 2, "start_week": 1},         # what the prompt now asks for
])
def test_odd_weeks_with_a_list_that_goes_on_is_every_second_week(when):
    row = _row("line_max", ODD.rstrip("."), selector={"supplier_names": ["Brenkhof Produktion"]}, when=when,
               params={"max_units": 0, "unless_days_below": 10})
    out = parse(ODD, [], [], DB, _call=fake_returning(table([row])))
    assert out["type"] == "proposal", out["text"]
    assert same_checks(out["ops"][0]["rule"], expected_rules("ex-04")[0])


@pytest.mark.parametrize("quote,weeks,expected", [
    ("weeks 2, 5, 8, ...", [2, 5, 8], [2, 5, 8, 11]),
    ("in weeks 2, 4, 6 etc.", [2, 4, 6], [2, 4, 6, 8, 10, 12]),
    ("only in even weeks", None, [2, 4, 6, 8, 10, 12]),
    ("only in odd-numbered weeks", None, [1, 3, 5, 7, 9, 11, 13]),
    ("in weeks 1, 3 and 5", [1, 3, 5], [1, 3, 5]),                     # a closed list stays as said
    ("weeks 1, 2, 7, ...", [1, 2, 7], [1, 2, 7]),                     # no single step: keep as said
])
def test_rhythm_is_counted_by_code(quote, weeks, expected):
    """`expected` = the weeks where ordering is allowed; weeks_of returns the blocked ones for "only_in"."""
    when = {"mode": "only_in", "weeks": weeks}
    blocked = weeks_of(continue_rhythm(when, quote))[0]
    assert sorted(set(range(1, 14)) - set(blocked)) == expected
