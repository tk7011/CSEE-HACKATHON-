# Parser Slice 1 (clear one-sentence rules) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `parsing.parse()` turns a clear one-sentence rule (ex-01 to ex-06, ex-07 turn 0) into a grounded, validated
`proposal`, and every failure into a valid `question` instead of a crash.

**Architecture:** Fixed pipeline: the LLM fills one extraction table (names, numbers, quotes); code grounds every quote
and number, turns the row into a contract rule through `rules.resolve_selector`, validates it (one repair round), and
writes the reply. Every step is a pure function tested offline with hand-written tables; only `extract.py` calls OpenAI.

**Tech Stack:** Python 3.10+, stdlib (`difflib`, `re`, `datetime`), `shared/rules.py`, `service/llm.py` (`chat_json`),
pytest for tests.

**Spec:** `docs/superpowers/specs/2026-12-12-parser-design.md` (approved 2026-12-12 04:28), `CONTRACT.md` v0.6 §2–3.

## Global Constraints

- Signature stays: `parse(text, files, active_rules, db_path, pending=None, history=None) -> dict` (CONTRACT §3).
- OpenAI only through `service/llm.chat_json(messages, schema, model, deadline_s)`; key only from `OPENAI_API_KEY`.
- `parse()` must return within 110 s; the parser's own budget is **100 s**, every model call gets `deadline_s` = time left − 5 s, capped at 90.
- On `llm.LLMError` return `llm.fallback_answer(text, reason)`; on any other exception return a valid `question` (never raise).
- The LLM never writes ids, week numbers from dates, or the answer type.
- Quotes: exact after normalising case/spaces/quote marks, else best window with `difflib` ratio **≥ 0.90**.
- Prompt few-shot examples are **invented**; none of the 17 kit sentences may appear in `parsing/prompt.py` (a test enforces it).
- Never edit `shared/**`, `service/**`, kit files. Tests live in `parsing/tests/`.
- Rules in `ops` have no `id`; each has `description` = `rules.describe(rule)`, `label` = `rules.label_of(rule)`, `source` = `{"kind": "planner", "text": <message>, "file": null, "quote": <quote>}`.

## Review Focus

1. A quote copied with small slips (curly quotes, "500ml" vs "500 ml", a dropped comma): grounding must still accept it (Task 2 test `test_near_match_accepts_small_slips`).
2. Numbers written as words or other units ("thirty days", "four weeks"): the number check must accept them, not reject a correct rule (Task 2 test `test_number_words_and_weeks_count`).
3. A one-letter typo in a supplier name ("Castorela Alimentos"): resolves to the one close match and the proposal text says which name was understood; two close matches → question (Task 3 tests `test_single_typo_is_understood`, `test_two_close_names_ask`).
4. The model returns zero rows or `intent = not_a_rule` ("thanks!", or a real rule misread as small talk): a `question` "I didn't find a rule in your message. What should change in the plan?" with `pending.literal_ops = []`, so the planner's "Apply the rule exactly as I wrote it." gets a second reading; no crash (Task 5 test `test_no_rule_found_asks`).
5. No key / model timeout: `fallback_answer` question within the budget (Task 5 test `test_llm_error_gives_fallback`).

---

### Task 1: Extraction table schema and prompt

**Files:**
- Create: `parsing/schema.py`, `parsing/prompt.py`
- Test: `parsing/tests/test_schema_prompt.py`

**Interfaces:**
- Produces: `EXTRACTION_SCHEMA: dict` (the `{"name", "strict": True, "schema"}` object `chat_json` takes);
  `build_messages(text: str, sources: dict[str, str], names: dict, active_rules: list[dict]) -> list[dict]`.
- Table shape (every key present, unused = `null`, OpenAI strict mode):
  ```
  {"intent": "new_rules|remove|replace|undo|answer|withdraw|not_a_rule",
   "rows": [{
     "type": <one of rules.RULE_TYPES, or "unsupported">,
     "selector": {<every key of rules.SELECTOR_KEYS>: [names] | null, "exclude": {<SELECTOR_PRODUCT_KEYS>: [names]|null} | null},
     "when": {"mode": "during|only_in|all",          # only_in = ordering allowed only in these weeks
              "weeks": [int] | null, "from_week": int|null, "to_week": int|null,
              "every_n_weeks": int|null, "start_week": int|null,
              "from_date": "YYYY-MM-DD"|null, "to_date": "YYYY-MM-DD"|null},
     "params": {<union of rules.PARAM_KEYS except data_change's "changes">: value | null},
     "quote": str, "source": "message" | <file name>,
     "unclear": [{"what": str, "reading_a": str, "reading_b": str}]}],
   "targets": [str]}                                 # active rules meant by "the old rule"; slice 4 uses it
  ```
- `sources` = `{"message": text}` in slice 1 (files come in slice 2).

- [ ] **Step 1: Write the failing tests**

```python
def test_schema_is_strict_and_complete():
    s = EXTRACTION_SCHEMA["schema"]
    assert EXTRACTION_SCHEMA["strict"] is True
    row = s["properties"]["rows"]["items"]
    assert set(row["required"]) == set(row["properties"])          # strict: every key required
    sel = row["properties"]["selector"]["properties"]
    assert set(sel) == set(rules.SELECTOR_KEYS)
    params = row["properties"]["params"]["properties"]
    assert set(params) == {k for t, ks in rules.PARAM_KEYS.items() if t != "data_change" for k in ks}

def test_prompt_has_names_and_no_kit_sentences():
    msgs = build_messages("Keep 3 weeks of stock for pantry items in Munich.", {"message": "..."}, rules.load_names(), [])
    joined = " ".join(m["content"] for m in msgs)
    assert "Brenkhof Produktion" in joined and "Drinks" in joined and "Hamburg" in joined
    kit = [t["say"] for c in json.load(open("shared/rules_fixtures.json"))["cases"].values() for t in c["turns"]]
    assert not any(k.strip()[:40] in joined for k in kit)
```

- [ ] **Step 2: Run** `python -m pytest parsing/tests/test_schema_prompt.py -v` → FAIL (module missing).
- [ ] **Step 3: Implement** `EXTRACTION_SCHEMA` (built from `rules.SELECTOR_KEYS` / `PARAM_KEYS` so it follows the contract) and `build_messages`: a system message with the rule types in plain words (from `docs/RULE_MANUAL.md` §1–5, shortened), the instruction "write names exactly as listed; numbers and dates as stated; null when not stated; `quote` = the exact words; never ids", the valid names (products with categories, suppliers with countries, warehouses), 4 invented examples as user/assistant pairs, then the user message.
- [ ] **Step 4: Run** the tests → PASS.
- [ ] **Step 5: Commit** `git commit -m "parser: extraction table schema and prompt"`

### Task 2: Grounding (quotes and numbers)

**Files:**
- Create: `parsing/ground.py`
- Test: `parsing/tests/test_ground.py`

**Interfaces:**
- Produces: `find_quote(quote: str, sources: dict[str, str]) -> dict | None` returning `{"source": name, "start": int, "end": int, "score": float}`;
  `missing_numbers(row: dict, quote: str) -> list[str]` (the stated values of the row not found in its quote; `[]` = grounded).

- [ ] **Step 1: Write the failing tests**

```python
SRC = {"message": "We always want at least 500 units of Olive Oil 500 ml in each warehouse at the end of the week."}

def test_exact_quote_found_with_span():
    m = find_quote("at least 500 units of Olive Oil 500 ml", SRC)
    assert m["source"] == "message" and SRC["message"][m["start"]:m["end"]] == "at least 500 units of Olive Oil 500 ml"

def test_near_match_accepts_small_slips():
    assert find_quote("at least 500 units of Olive Oil 500ml", SRC)["score"] >= 0.90
    assert find_quote("“at least 500 units”", SRC) is not None

def test_invented_quote_rejected():
    assert find_quote("keep 45 days of safety stock for snacks", SRC) is None

def test_numbers_must_be_in_quote():
    row = {"params": {"units": 500}, "when": {"weeks": None, "from_week": None, "to_week": None}}
    assert missing_numbers(row, "at least 500 units") == []
    assert missing_numbers({"params": {"units": 700}, "when": {}}, "at least 500 units") == ["700"]

def test_number_words_and_weeks_count():
    assert missing_numbers({"params": {"days": 30}, "when": {}}, "keep thirty days of stock") == []
    assert missing_numbers({"params": {"days": 28}, "when": {}}, "keep four weeks of stock") == []
    assert missing_numbers({"params": {"max_units": 0}, "when": {"from_week": 4, "to_week": 6}}, "nothing in weeks 4, 5 and 6") == []
```

- [ ] **Step 2: Run** `python -m pytest parsing/tests/test_ground.py -v` → FAIL.
- [ ] **Step 3: Implement.** Normalise (lower case, straight quotes, collapse spaces, drop the space in "500 ml"-style unit joins) and search exactly; else slide a window of the quote's length (±20 %) over each source and keep the best `difflib.SequenceMatcher` ratio ≥ 0.90, mapping back to original offsets. `missing_numbers` checks params and week numbers; `0` for `max_units` and `null` never need grounding; a number counts as present as digits ("90,000" = "90000"), as words (one–hundred table), or as weeks×7 for `days`.
- [ ] **Step 4: Run** the tests → PASS.
- [ ] **Step 5: Commit** `git commit -m "parser: grounding of quotes and numbers"`

### Task 3: Row → contract rule (resolve)

**Files:**
- Create: `parsing/resolve.py`
- Test: `parsing/tests/test_resolve.py`

**Interfaces:**
- Consumes: Task 1 table rows.
- Produces: `weeks_of(when: dict) -> tuple[list[int] | None, list[str]]` (weeks the rule applies in; `None` = all;
  problems); `row_to_rule(row: dict, data: dict, message: str) -> tuple[dict | None, list[dict], list[tuple[str, str]]]` returning the rule
  (stored form, no id) and a list of issues `{"kind": "unknown_name"|"ambiguous_name"|"missing_number"|"invalid", "detail": str, "names": [str]}`;
  and, third, the typo → real name pairs for the proposal text (built during the same pass; no separate function).
- `when.mode == "only_in"` with `every_n_weeks=n, start_week=s` → the rule's weeks are the **complement** in 1–13
  (ex-04: allowed 1,3,5… → ban weeks 2,4,…,12). Dates → `rules.weeks_overlapping(from, to, "any_day")`.
- Names go through `rules.resolve_name` before `resolve_selector`: exact → keep; one inexact hit → replace with the real
  name and record it; none or several → issue.
- Required numbers per type: `stock_min` one of days/units/cover_weeks; `line_max` max_units; `sum_limit` measure, op,
  value; `multiple_of` multiple; others per `rules.PARAM_KEYS` — missing → `missing_number` issue.

- [ ] **Step 1: Write the failing tests** (data = `rules.load_data("data/db.sqlite")`; expected checks from `shared/rules_fixtures.json`)

```python
def same_checks(ours, expected, data):
    key = lambda cs: sorted(json.dumps(c, sort_keys=True) for c in cs)
    return key(rules.rule_to_checks(ours, data)) == key(rules.rule_to_checks(expected, data))

@pytest.mark.parametrize("case,row", RECORDED_ROWS)       # hand-written tables for ex-01..06, ex-07 turn 0
def test_recorded_rows_give_the_fixture_rules(case, row):
    rule, issues = row_to_rule(row, DATA, MESSAGES[case])
    assert issues == [] and rules.validate_rule(rule, DATA) == []
    assert same_checks(rule, FIXTURE_RULE[case], DATA)
    assert rule["scope"]["selector"]                       # the planner's grouping is kept (v0.6)

def test_every_second_week_bans_the_complement():
    assert weeks_of({"mode": "only_in", "every_n_weeks": 2, "start_week": 1})[0] == [2, 4, 6, 8, 10, 12]

def test_dates_block_every_touched_week():
    assert weeks_of({"mode": "during", "from_date": "2027-01-27", "to_date": "2027-02-03"})[0] == [4, 5]

def test_single_typo_is_understood():
    rule, issues = row_to_rule(row_with(supplier_names=["Castorela Alimentos"]), DATA, "…")
    assert issues == [] and rule["scope"]["suppliers"] == [6]

def test_two_close_names_ask():
    _, issues = row_to_rule(row_with(product_names=["Coconut"]), DATA, "…")
    assert issues and issues[0]["kind"] in ("ambiguous_name", "unknown_name")

def test_missing_number_is_never_filled():
    _, issues = row_to_rule(row_with(type="stock_min", params={}), DATA, "…")
    assert [i["kind"] for i in issues] == ["missing_number"]
```

- [ ] **Step 2: Run** `python -m pytest parsing/tests/test_resolve.py -v` → FAIL.
- [ ] **Step 3: Implement** `weeks_of`, `row_to_rule` (selector → `rules.resolve_selector(sel, data)` for the id lists; params copied for the type's `PARAM_KEYS` only; `description = rules.describe(rule)`, `label = rules.label_of(rule)`, `source` per Global Constraints), `understood_names`.
- [ ] **Step 4: Run** the tests → PASS.
- [ ] **Step 5: Commit** `git commit -m "parser: extraction rows to contract rules"`

### Task 4: Extraction call with one repair round

**Files:**
- Create: `parsing/extract.py`
- Test: `parsing/tests/test_extract.py`

**Interfaces:**
- Consumes: Task 1 `EXTRACTION_SCHEMA`, `build_messages`.
- Produces: `extract(text: str, sources: dict[str, str], active_rules: list[dict], deadline_s: float, call=llm.chat_json) -> dict` (the table);
  `repair(previous: dict, problems: list[str], text, sources, active_rules, deadline_s, call=llm.chat_json) -> dict`
  (sends the previous table + the problem list back once, returns the new table).
- `call` is injectable so tests use a fake; it raises `llm.LLMError` unchanged.

- [ ] **Step 1: Write the failing tests**

```python
def test_extract_passes_schema_and_deadline():
    seen = {}
    def fake(messages, schema=None, model=None, deadline_s=None, max_output_tokens=None):
        seen.update(schema=schema, deadline=deadline_s); return Result(data=TABLE)
    assert extract("Keep …", {"message": "Keep …"}, [], 42.0, call=fake) == TABLE
    assert seen["schema"] is EXTRACTION_SCHEMA and seen["deadline"] == 42.0

def test_repair_sends_problems_back():
    msgs = []
    def fake(messages, **kw): msgs.extend(messages); return Result(data=TABLE)
    repair(TABLE, ["quote not found in the message"], "Keep …", {"message": "Keep …"}, [], 30.0, call=fake)
    assert "quote not found in the message" in msgs[-1]["content"]
```

- [ ] **Step 2: Run** `python -m pytest parsing/tests/test_extract.py -v` → FAIL.
- [ ] **Step 3: Implement** both functions (model left to `llm` defaults: astra, sol as outage fallback).
- [ ] **Step 4: Run** the tests → PASS.
- [ ] **Step 5: Commit** `git commit -m "parser: extraction call and repair round"`

### Task 5: parse() orchestration, decision and reply

**Files:**
- Modify: `parsing/parse.py` (replace the stub body; keep signature, docstring and `ANSWER_TYPES`)
- Create: `parsing/reply.py`
- Test: `parsing/tests/test_parse_offline.py`

**Interfaces:**
- Consumes: Tasks 2–4.
- Produces: `parse(...)` per CONTRACT §3; `reply.proposal(rules: list[dict], understood: list[tuple[str, str]]) -> str`;
  `reply.question(issues: list[dict]) -> tuple[str, dict]` (text and `cause` with `kind` and `mention` = the exact names/values).
- Flow: budget 100 s → `extract` → per row: `find_quote` + `missing_numbers` + `row_to_rule` + `validate_rule` →
  any grounding or validation problem → one `repair` round → re-check → still failing → `question`
  (ungrounded: "I couldn't find where you said …"; name issues: "Did you mean …?" with the closest names;
  missing number: names the missing value). All rows clean → `proposal` with `ops = [{"op": "add", "rule": r}]`.
  `intent == "not_a_rule"` or no rows → `question` ("I didn't find a rule in your message. What should change in the plan?", `cause.kind = "ambiguous"`), never `decline`: a misread rule then gets a second reading. `decline` only for `type == "unsupported"` rows.
  `pending` on a question: `{"original_text", "question", "literal_ops": [], "draft_ops": [], "questions_asked": 1}`.
  Data cache: module-level `rules.load_data(db_path)` keyed by `(db_path, mtime)`.
- `parse()` takes an optional keyword `_call=llm.chat_json` (tests inject a fake); the service never passes it.

- [ ] **Step 1: Write the failing tests** (fake `_call` returning recorded tables; no network)

```python
@pytest.mark.parametrize("case", ["ex-01","ex-02","ex-03","ex-04","ex-05","ex-06","ex-07"])
def test_recorded_table_gives_fixture_proposal(case):
    out = parse(MESSAGES[case], [], [], DB, _call=fake_returning(TABLE[case]))
    assert out["type"] == "proposal" and all("id" not in op["rule"] for op in out["ops"])
    assert all(same_checks(o["rule"], e, DATA) for o, e in zip(out["ops"], FIXTURE_RULES[case]))
    assert all(op["rule"]["source"]["quote"] in MESSAGES[case] for op in out["ops"])

def test_invented_quote_repaired_once_then_asks():
    out = parse(MSG, [], [], DB, _call=fake_sequence([BAD_QUOTE_TABLE, BAD_QUOTE_TABLE]))
    assert out["type"] == "question" and out["pending"]["original_text"] == MSG

def test_repair_fixes_it():
    out = parse(MSG, [], [], DB, _call=fake_sequence([BAD_QUOTE_TABLE, TABLE["ex-01"]]))
    assert out["type"] == "proposal"

def test_no_rule_found_asks():
    out = parse("thanks!", [], [], DB, _call=fake_returning({"intent": "not_a_rule", "rows": [], "targets": []}))
    assert out["type"] == "question" and out["pending"]["original_text"] == "thanks!"

def test_unsupported_row_declines():
    out = parse(MSG, [], [], DB, _call=fake_returning(table_with(type="unsupported")))
    assert out["type"] == "decline"

def test_llm_error_gives_fallback():
    def boom(*a, **k): raise llm.LLMError("timeout", "no answer")
    assert parse(MSG, [], [], DB, _call=boom)["type"] == "question"

def test_unknown_crash_never_raises():
    def weird(*a, **k): return Result(data={"rows": "not a list"})
    assert parse(MSG, [], [], DB, _call=weird)["type"] in ANSWER_TYPES

def test_question_names_the_cause():
    out = parse(MSG, [], [], DB, _call=fake_returning(table_with(product_names=["Coconut"])))
    assert out["type"] == "question" and all(m.lower() in out["text"].lower() for m in out["cause"]["mention"])
```

- [ ] **Step 2: Run** `python -m pytest parsing/tests/test_parse_offline.py -v` → FAIL.
- [ ] **Step 3: Implement** `parse.py` flow and `reply.py` (proposal: "I understood: " + each `describe()` sentence + "(from: “quote”)", plus "I read 'X' as Y." for typos; question texts as above).
- [ ] **Step 4: Run** the whole suite `python -m pytest parsing/tests -v` → PASS.
- [ ] **Step 5: Commit** `git commit -m "parser: slice 1 pipeline (extract, ground, resolve, validate, repair, reply)"`

### Task 6: Live check against the real model and the score

**Files:**
- Create: `parsing/tools/live_check.py`
- Modify: `status/parser.md` (score + timings)

**Interfaces:**
- Consumes: `parse()`.
- Produces: CLI `python parsing/tools/live_check.py [--cases ex-01,…] [--reworded]` printing per turn: expected type, our
  type, same checks (yes/no), seconds; and a summary line `slice1: N/M same checks, p95 X s`.

- [ ] **Step 1: Run** offline suite again → PASS (guard).
- [ ] **Step 2: With `OPENAI_API_KEY` set in the shell** (never in a file), run `python parsing/tools/live_check.py --cases ex-01,ex-02,ex-03,ex-04,ex-05,ex-06,ex-07` → expected: 7/7 first turns with the same checks as the fixtures, p95 ≤ 20 s.
- [ ] **Step 3: Run** with `--reworded` on the rewordings of the same turns → record N/M (no target yet; it's the baseline).
- [ ] **Step 4: Run** the full test `python tests/run_tests.py --url http://localhost:8000 --only ex-01,ex-02,ex-03,ex-04,ex-05,ex-06` against the service (depends on the solver handling these rule types) → record the score before/after in `status/parser.md`.
- [ ] **Step 5: Commit** `git commit -m "status: parser slice 1 scores"`

---

**Out of slice 1** (later slices): files and batches with invalid rows (2); data gaps, ambiguity, conflicts, impossible,
follow-ups with `pending` (3); remove/replace/undo, ex-07 turns 1–2, ex-16 (4); self-consistency, ex-14/15, extended set (5).
