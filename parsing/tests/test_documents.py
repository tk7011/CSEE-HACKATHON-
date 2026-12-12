"""Slice 2: documents. Files are read to text (files.py), quotes are found in them, rows of a table that are not
in force are left out, an unreadable file is asked about by name. Recorded tables stand in for the model (no
network): they are what a correct reading of ex-08, ex-09, ex-10 and ex-17 looks like, so these tests check
everything AFTER the model (read, ground, resolve, decide). Whether the real model gives such tables needs a key:
python parsing/tools/live_check.py --cases ex-08,ex-09,ex-10,ex-17."""

import time

import pytest

from conftest import DB, FIXTURES, ROOT
from parsing.files import _pdf_text_stdlib, read_file, read_files
from parsing.ground import find_quote
from parsing.parse import parse
from parsing.prompt import _row, build_messages
from parsing.deps import rules
from test_parse_offline import fake_returning, fake_sequence, table
from test_resolve import expected_rules, same_checks, say

DOCS = ROOT / "examples" / "documents"


def doc(name):
    return {"name": name, "content": (DOCS / name).read_bytes()}


# What a correct model answer looks like for the four document cases (quotes copied from the files).
RECORDED_DOCS = {
    "ex-08": ("brenkhof_thread.eml", [
        _row("line_max", "our plant in Kassel is closed for maintenance from Monday 25 January to Sunday 7 February "
             "2027. We replace the main filling line. In these two weeks we cannot accept or process any orders",
             selector={"supplier_names": ["Brenkhof Produktion"]},
             when={"mode": "during", "from_date": "2027-01-25", "to_date": "2027-02-07"},
             params={"max_units": 0}, source="brenkhof_thread.eml")]),
    "ex-09": ("purchasing_policy_2027.pdf", [
        _row("stock_min", "For all products of the category Pantry, the safety stock is four weeks of demand",
             selector={"category": ["Pantry"]}, params={"days": 28}, source="purchasing_policy_2027.pdf")]),
    "ex-10": ("operations_meeting_notes.txt", [
        _row("multiple_of", "from now on we order from Siamelle Naturals in full pallets only. One pallet has 600 "
             "units", selector={"supplier_names": ["Siamelle Naturals"]}, params={"multiple": 600},
             source="operations_meeting_notes.txt")]),
    "ex-17": ("minimum_stock_list.csv", [
        _row("stock_min", "Oat Drink 1 l,Hamburg,600,approved", selector={"product_names": ["Oat Drink 1 l"],
             "warehouse_names": ["Hamburg"]}, params={"units": 600}, source="minimum_stock_list.csv"),
        _row("stock_min", "Oat Drink 1 l,Munich,400,approved", selector={"product_names": ["Oat Drink 1 l"],
             "warehouse_names": ["Munich"]}, params={"units": 400}, source="minimum_stock_list.csv"),
        _row("stock_min", "Toothpaste 75 ml,Munich,250,approved", selector={"product_names": ["Toothpaste 75 ml"],
             "warehouse_names": ["Munich"]}, params={"units": 250}, source="minimum_stock_list.csv")]),
}


# ---------------------------------------------------------------- reading files

def test_every_kit_document_reads_to_text():
    for name, needle in [("brenkhof_thread.eml", "closed for maintenance from Monday 25 January"),
                         ("purchasing_policy_2027.pdf", "the safety stock is four weeks of demand"),
                         ("operations_meeting_notes.txt", "One pallet has 600 units"),
                         ("minimum_stock_list.csv", "row 3: Shampoo 300 ml,Hamburg,350,draft")]:
        text = read_file(name, (DOCS / name).read_bytes())
        assert needle in " ".join(text.split()), name


def test_eml_soft_line_breaks_are_joined():
    text = read_file("t.eml", (DOCS / "brenkhof_thread.eml").read_bytes())
    assert "accounting" in text and "=\n" not in text
    assert text.startswith("From: Henrik Voss")


def test_pdf_reads_without_pypdf_too():
    text = _pdf_text_stdlib((DOCS / "purchasing_policy_2027.pdf").read_bytes())
    assert "For all products of the category Pantry, the safety stock is four weeks of demand." in text


def test_html_mail_is_stripped_to_text():
    raw = (b"From: a@b.example\nSubject: x\nMIME-Version: 1.0\nContent-Type: text/html; charset=utf-8\n\n"
           b"<html><body><p>We are <b>closed</b> in week 7.</p></body></html>")
    assert "We are closed in week 7." in " ".join(read_file("m.eml", raw).split())


def test_semicolon_csv_and_unknown_extension():
    assert "row 1: Oat Drink 1 l;Munich;400" in read_file("x.csv", b"Product;Site;Units\nOat Drink 1 l;Munich;400\n")
    assert "closed in week 7" in read_file("notes", b"We are closed in week 7.")


@pytest.mark.parametrize("name,content", [("scan.pdf", b"%PDF-1.4\n%%EOF"), ("x.txt", b""), ("p.png", b"\x89PNG\x00\x00\x01"),
                                          ("bad.pdf", b"not a pdf at all"), ("none.txt", None)])
def test_unreadable_files_are_reported_not_raised(name, content):
    texts, bad = read_files([{"name": name, "content": content}])
    assert texts == {} and bad and bad[0]["name"] == name and bad[0]["reason"]


# ---------------------------------------------------------------- the four document cases

@pytest.mark.parametrize("case", sorted(RECORDED_DOCS))
def test_recorded_document_table_gives_fixture_proposal(case):
    fname, rows = RECORDED_DOCS[case]
    out = parse(say(case), [doc(fname)], [], DB, _call=fake_returning(table(rows)))
    assert out["type"] == "proposal", out
    adds = [op["rule"] for op in out["ops"] if op["op"] == "add"]
    exp = expected_rules(case)
    assert len(adds) == len(exp)
    assert all(same_checks(r, e) for r, e in zip(adds, exp))
    assert all(r["source"]["file"] == fname and r["source"]["kind"] == "document" for r in adds)
    assert fname in out["text"]


def test_draft_and_cancelled_rows_are_left_out_even_if_the_model_takes_them():
    fname, rows = RECORDED_DOCS["ex-17"]
    greedy = rows + [
        _row("stock_min", "Shampoo 300 ml,Hamburg,350,draft", selector={"product_names": ["Shampoo 300 ml"],
             "warehouse_names": ["Hamburg"]}, params={"units": 350}, source="minimum_stock_list.csv"),
        _row("stock_min", "Laundry Detergent 1 l,Munich,300,cancelled", selector={"product_names": [
             "Laundry Detergent 1 l"], "warehouse_names": ["Munich"]}, params={"units": 300},
             source="minimum_stock_list.csv")]
    out = parse(say("ex-17"), [doc(fname)], [], DB, _call=fake_returning(table(greedy)))
    assert out["type"] == "proposal"
    adds = [op["rule"] for op in out["ops"] if op["op"] == "add"]
    assert all(same_checks(r, e) for r, e in zip(adds, expected_rules("ex-17"))) and len(adds) == 3
    assert "row 3" in out["text"] and "draft" in out["text"] and "row 5" in out["text"]


def test_planner_who_asks_for_drafts_gets_them():
    fname, _ = RECORDED_DOCS["ex-17"]
    row = _row("stock_min", "Shampoo 300 ml,Hamburg,350,draft", selector={"product_names": ["Shampoo 300 ml"],
               "warehouse_names": ["Hamburg"]}, params={"units": 350}, source="minimum_stock_list.csv")
    out = parse("Apply the draft minimum from the list as well.", [doc(fname)], [], DB,
                _call=fake_returning(table([row])))
    assert out["type"] == "proposal" and len(out["ops"]) == 1


def test_wrong_source_name_from_the_model_is_corrected():
    fname, rows = RECORDED_DOCS["ex-10"]
    rows = [dict(rows[0], source="meeting.txt")]
    out = parse(say("ex-10"), [doc(fname)], [], DB, _call=fake_returning(table(rows)))
    assert out["type"] == "proposal" and out["ops"][0]["rule"]["source"]["file"] == fname


def test_quote_not_in_the_file_is_repaired_then_asked():
    fname, rows = RECORDED_DOCS["ex-09"]
    bad = [dict(rows[0], quote="Pantry products keep 28 days of safety stock")]
    call = fake_sequence([table(bad), table(bad)])
    out = parse(say("ex-09"), [doc(fname)], [], DB, _call=call)
    assert out["type"] == "question" and len(call.calls) == 2
    assert out["pending"]["files"] == [fname]


def test_date_outside_the_quote_is_not_accepted():
    """The closure dates must be in the quote, not only somewhere in the mail."""
    fname, rows = RECORDED_DOCS["ex-08"]
    short = [dict(rows[0], quote="In these two weeks we cannot accept or process any orders")]
    out = parse(say("ex-08"), [doc(fname)], [], DB, _call=fake_sequence([table(short), table(short)]))
    assert out["type"] == "question"


def test_no_rule_in_the_file_asks_and_names_the_file():
    out = parse("Anything for the plan in here?", [doc("operations_meeting_notes.txt")], [], DB,
                _call=fake_returning(table([], intent="not_a_rule")))
    assert out["type"] == "question" and "operations_meeting_notes.txt" in out["text"]


def test_unreadable_file_asks_by_name_without_calling_the_model():
    def never(*a, **k):
        raise AssertionError("the model must not be called for an unreadable file")
    out = parse("Apply the rules in the attached policy.", [{"name": "policy.pdf", "content": b"%PDF-1.4\n%%EOF"}],
                [], DB, _call=never)
    assert out["type"] == "question" and "policy.pdf" in out["text"]
    assert out["cause"]["mention"] == ["policy.pdf"] and out["pending"]["files"] == ["policy.pdf"]


def test_files_as_text_and_missing_files_are_fine():
    fname, rows = RECORDED_DOCS["ex-10"]
    text_file = {"name": fname, "content": (DOCS / fname).read_text()}
    out = parse(say("ex-10"), [text_file], [], DB, _call=fake_returning(table(rows)))
    assert out["type"] == "proposal"


# ---------------------------------------------------------------- prompt and search speed

def test_prompt_carries_the_file_and_no_kit_document_sentences():
    texts, _ = read_files([doc("operations_meeting_notes.txt")])
    msgs = build_messages("Put the Siamelle decision in.", {"message": "x", **texts}, rules.load_names(), [])
    assert "Attached file operations_meeting_notes.txt:" in msgs[-1]["content"]
    examples = " ".join(m["content"] for m in msgs[:-1]).lower()
    for f in DOCS.iterdir():
        for line in read_file(f.name, f.read_bytes()).splitlines():
            line = " ".join(line.split()).lower()
            if len(line) > 30 and not line.startswith(("header:", "(columns")):
                assert line not in examples, (f.name, line)


def test_near_match_in_a_long_file_is_fast():
    """Review 8d: a slipped quote in a 25 kB file used to cost seconds; the search now starts at the quote's words."""
    long = (DOCS / "operations_meeting_notes.txt").read_text() * 12
    t = time.monotonic()
    hit = find_quote("we order from Siamelle Naturals in full pallets only, One pallet has 600 units", {"f": long})
    miss = find_quote("keep 45 days of stock on every snack product in both warehouses", {"f": long})
    assert hit and hit["score"] >= 0.9 and miss is None
    assert time.monotonic() - t < 2.5


def test_after_the_deadline_only_exact_quotes_count():
    src = {"f": (DOCS / "operations_meeting_notes.txt").read_text()}
    assert find_quote("One pallet has 600 units", src, deadline=0) is not None
    assert find_quote("One palet has 600 units", src, deadline=0) is None


def test_drafts_named_to_exclude_stay_out():
    """Review of PR #15: naming the drafts to leave them out must not switch the filter off."""
    from parsing.parse import _asks_to_include
    for msg in ("Apply only the approved entries, ignore the drafts.", "Skip the drafts and the cancelled ones.",
                "Use the list, but not the draft rows.", "Only approved minimums, please. Drafts are not final.",
                "Apply the list without the pending entries."):
        assert not _asks_to_include("draft", msg) and not _asks_to_include("pending", msg), msg
    for msg in ("Apply the drafts too.", "Please include the pending entries as well.", "Use all rows, drafts included too."):
        word = "pending" if "pending" in msg else "draft"
        assert _asks_to_include(word, msg), msg
