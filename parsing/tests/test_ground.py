"""Task 2: every quote must be found in the input, every stated number must be in its quote (design §5.3)."""

from parsing.ground import find_quote, missing_numbers

MSG = "We always want at least 500 units of Olive Oil 500 ml in each warehouse at the end of the week."
SRC = {"message": MSG}


def test_exact_quote_found_with_span():
    m = find_quote("at least 500 units of Olive Oil 500 ml", SRC)
    assert m["source"] == "message" and m["score"] == 1.0
    assert MSG[m["start"]:m["end"]] == "at least 500 units of Olive Oil 500 ml"


def test_case_and_spaces_do_not_matter():
    m = find_quote("AT LEAST 500   units of olive oil 500 ml", SRC)
    assert m is not None and MSG[m["start"]:m["end"]].lower() == "at least 500 units of olive oil 500 ml"


def test_near_match_accepts_small_slips():
    m = find_quote("at least 500 units of Olive Oil 500ml", SRC)
    assert m is not None and m["score"] >= 0.90
    assert find_quote("“at least 500 units”", SRC) is not None


def test_invented_quote_rejected():
    assert find_quote("keep 45 days of safety stock for snacks", SRC) is None
    assert find_quote("", SRC) is None


def test_quote_found_in_a_file():
    src = {"message": "Please follow the attached note.", "note.txt": "Brenkhof is closed from 25 January to 7 February."}
    m = find_quote("closed from 25 January to 7 February", src)
    assert m["source"] == "note.txt"


def _row(params=None, when=None):
    return {"params": params or {}, "when": when or {}}


def test_numbers_must_be_in_quote():
    assert missing_numbers(_row({"units": 500}), "at least 500 units") == []
    assert missing_numbers(_row({"units": 700}), "at least 500 units") == ["700"]


def test_number_words_and_weeks_count():
    assert missing_numbers(_row({"days": 30}), "keep thirty days of stock") == []
    assert missing_numbers(_row({"days": 28}), "keep four weeks of stock") == []
    assert missing_numbers(_row({"days": 21}), "three weeks of cover") == []
    assert missing_numbers(_row({"max_units": 0}, {"from_week": 4, "to_week": 6}), "nothing in weeks 4, 5 and 6") == []


def test_thousands_separators_and_decimals():
    assert missing_numbers(_row({"value": 90000}), "at most 90,000 euros") == []
    assert missing_numbers(_row({"value": 90000}), "at most 90.000 euros") == []
    assert missing_numbers(_row({"value": 0.1}), "each euro over costs us 0.10 euros") == []


def test_zero_and_null_need_no_grounding():
    assert missing_numbers(_row({"max_units": 0, "unless_days_below": None}), "do not order") == []


# (removed 2026-12-12 17:30: time is checked by the time agent's second reading, not by words;
#  see test_timeagent.py)


def test_table_row_numbers_are_read_cell_by_cell():
    # live x-310: "6,900" in a CSV row is week 6 and 900 units, not six thousand nine hundred
    from parsing.ground import _numbers_of
    row = "row 2: Mango Chips 80 g,Hamburg,4,750,school holidays"
    assert {4.0, 750.0, 80.0} <= _numbers_of(row) and 4750.0 not in _numbers_of(row)
    assert 6900.0 in _numbers_of('row 1: Olive Oil 500 ml,"6,900",approved')       # a quoted cell keeps its comma
    assert 6900.0 in _numbers_of("keep 6,900 units of olive oil")                    # sentences unchanged


def test_table_text_without_the_row_prefix_is_read_cell_by_cell():
    # live x-310 (invented row here): the model copied the CSV line without "row 2:"
    from parsing.ground import _numbers_of
    line = "Mango Chips 80 g,Hamburg,4,750,school holidays"
    assert 750.0 in _numbers_of(line, table=True) and 4750.0 not in _numbers_of(line, table=True)
    two = "Mango Chips 80 g,Hamburg,4,750,x\nrow 3: Mango Chips 80 g,Hamburg,5,750,x"
    assert {4.0, 5.0, 750.0} <= _numbers_of(two, table=True)
