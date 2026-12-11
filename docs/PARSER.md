# PARSER.md: message + files → rule JSON or one of four answers

Owner: Parser. Code: `parsing/parse.py`.

## Goal
`parse(text, files, active_rules, db_path, pending)` returns a `ParseResult` (CONTRACT.md section 3): the right answer
type with a text that names the cause, and for a proposal `ops` whose rules pass `shared/rules.py` `validate_rule()`. Only OpenAI models, key only from `OPENAI_API_KEY`.

## Facts that matter
- Four types: `proposal` (clear and possible), `question` (unclear or conflicts with an active rule), `data_gap`
  (needs a missing or wrong value), `decline` (unsupported or impossible). Scoring: `INTERFACE.md` section 4.
- A question where the rule is clear scores 0; a proposal where a question was expected is approved and can score −0.5.
- `mention`: the test looks for words naming the cause (product, supplier, rule, value). Use the names from the data.
- The data has unlisted gaps and errors: check the values a rule needs in `db.sqlite` before proposing.
- Level 3 cases attach `.eml`, `.pdf`, `.txt`, `.csv` (`examples/documents/`). Some content is not applicable.
- The final test words rules differently: test on `eval/reworded/` too, never tune to one wording.

- Contract v0.4/v0.5 (2026-12-11) gives you ready-made pieces: the OpenAI strict structured-output schema
  (`shared/schema/parse_result.openai.json`, plus small per-type fallbacks in `shared/schema/openai/`),
  `rules.normalize_rule` (drops the null keys strict mode forces), the name table (`shared/names.json`,
  `rules.resolve_name`), fixed explanation sentences (`rules.describe`), `rules.suspect_values()` for data problems,
  and `docs/RULE_MANUAL.md`, written to go into the prompt.
- v0.5 answers: a clash with active rules is found by the service's re-solve and becomes a `question`; a new supplier
  not in the data → `data_gap`; an unknown name → `question`; "only from X" where X doesn't sell it → `question`.
  Full list: RULE_MANUAL.md.
- Time and inputs: `parse()` gets 110 s (a timeout becomes a question that keeps `original_text`) and now receives
  `history`. Test sets: `shared/rules_fixtures.json` (17 cases), `shared/conversation_fixtures.json` (22 scenarios),
  `shared/reword_fixtures.json` (3 rewordings of every turn).

## Plan
1. Prompt + structured output → `ops`; diff against `shared/rules_fixtures.json` for all 17 cases. The stub in
   `parsing/parse.py` already answers the 17 example messages from the fixtures; replace its body.
2. File reading per type (PDF text extraction needs a library: note it in `DECISIONS.md`).
3. Conflict check against `active_rules` (`rules.find_conflicts`); data-gap check against `db.sqlite` (known gaps:
   CONTRACT.md section 3); use `pending` to read the planner's answer to our question.

## Ladder (fill in)
| Step | Answer types right | Rules equal to fixtures | Notes |
|---|---|---|---|
