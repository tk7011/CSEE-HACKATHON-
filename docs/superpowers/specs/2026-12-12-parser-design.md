# Parser design (Taha, 2026-12-12)

Status: **approved by Taha, 2026-12-12 04:28.** Owner: Parser role (`parsing/**`). Contract: `CONTRACT.md` v0.6 §2–3.

## 1. Intent

The parser turns one planner message (plus attached files) into exactly one answer: `proposal` (rules as data),
`question`, `data_gap` or `decline`. It is scored on ~35 unseen, reworded cases: a clear rule applied right is up to
+1, a needed question/gap/decline naming the cause is +1, an **unneeded question is 0**, a **wrong plan is −0.5**.
So the parser must be confident when the rule is clear, careful when it is not, and always show why.

The story for the jury: **the LLM only reads; code decides, and every answer shows its evidence.**

## 2. Goals, non-goals, anti-goals

Goals
- G1. Every answer is backed by evidence from the input or the data (a quote, a database value, an active rule).
- G2. No invented rules, numbers or names: they are found in the input or the answer is a question.
- G3. Ask only when two readings give different plans; never ask about a clear rule.
- G4. Never crash and never exceed the 110 s parse budget; a failure becomes a valid answer.
- G5. Work on reworded rules, not only the 17 example wordings.

Non-goals (other roles): solving, the service and its state, the chat UI, bonus tracks A/B, priced options and shortage
warnings (later, with Iram).

Anti-goals (a failure even if the tests pass)
- The example sentences copied into the prompt (overfits the wording; the final test rewords everything).
- A free agent loop that calls tools until it feels sure (slow, nondeterministic: OptiMUS-0.3 went back to a pipeline).
- The LLM choosing ids, week numbers from dates, or the answer type on its own.

## 3. Constraints

- OpenAI only, through `service/llm.py` (`chat_json`, models `gpt-6.2-astra` main, `gpt-6.2-sol` fallback, key from
  `OPENAI_API_KEY`). Parse budget 110 s per message; `/message` 270 s in total, solves included.
- Output is a `ParseResult` (CONTRACT §3); every `add` rule passes `rules.validate_rule()`; ids are never chosen by us.
- No code changes during the test; same input → same answer as far as possible (temperature 0 for the main reading).
- New dependencies need a DECISIONS.md line; `pypdf` (pure Python, small) is the one we expect to add. The image's
  requirements are Iram's (Dockerfile): request it in `status/parser.md`. Contract additions go to Iram as PRs he
  reviews (DECISIONS 2026-12-11).

## 4. Approaches considered

| Approach | Trade-off | Verdict |
|---|---|---|
| A. One big LLM call returns the final `ParseResult` with ids | Fastest to build; the LLM decides everything, errors are silent and untestable | Rejected |
| **B. Fixed pipeline: the LLM fills one table with names and quotes; code resolves, checks and decides** | More code; testable without API calls, traceable, robust to contract changes | **Chosen (Taha)** |
| C. Tool-using agent that queries the data in a loop | Flexible for odd rules; slow, nondeterministic, hard to test | Rejected |

## 5. The pipeline

```
message + files + active rules + pending
  1. READ      files → text (.txt, .eml, .csv, .pdf)                              files.py
  2. EXTRACT   LLM fills the extraction table (names, numbers, quotes, doubts)    extract.py
  3. GROUND    every quote found in the input; every number found in its quote    ground.py
  4. RESOLVE   names → ids, dates → weeks, selector kept                          resolve.py
  5. CHECK     validate, data gaps, impossibility, conflicts, ambiguity           checks.py
  6. DECIDE    fixed rules pick the answer type                                   decide.py
  7. REPLY     text for the planner + cause + evidence + pending                  reply.py
```
`parse.py` runs the steps, enforces the time budget and catches every error (G4). When the model can't be used, it
answers `llm.fallback_answer()` (a question that keeps the message in `pending`, DECISIONS 2026-12-11). `followup.py` handles a message that
answers our own question (`pending` set).

### 5.1 Read (files.py)
- `.txt`: as is. `.eml`: stdlib `email`: subject, from, date, then the text parts in order (HTML stripped to text).
- `.csv`: header + rows as text lines (`row 3: Lotavana; Coconut Water; 1200`), so quotes can point to a row.
- `.pdf`: `pypdf` text per page, page marker kept (`[page 2]`).
- Each file becomes `{"name", "text"}`; an unreadable file → `question` naming the file (never a crash).

### 5.2 Extract (extract.py): the extraction table
One strict structured-output call (`chat_json` with our own schema). The LLM writes **names as said, never ids**.

```
intent:  new_rules | remove | replace | undo | answer | withdraw | not_a_rule
rows: one per rule
  kind            stock_min | stock_max_on_arrival | line_max | sum_limit | multiple_of | order_size_min |
                  lost_sales_max | stock_value_max | surcharge | cost_max | data_change | unsupported
  who             products, categories, suppliers, supplier_countries, warehouses, product_name_contains  (names or null)
  when            weeks (list) or from_week/to_week, or from_date/to_date, or every_n_weeks  (null = all weeks)
  numbers         days, units, cover_weeks, max_units, unless_days_below, measure, op, value, per, multiple,
                  min_units, max_share, max_value, amount, above, max_cost   (null when not stated)
  changes         for data_change: entity name, field, new value, weeks          (null otherwise)
  targets         the active rule meant by "the old rule", "the closure rule"    (null otherwise)
  quote           the exact words from the message or file that state this rule
  source          "message" or the file name
  unclear         list of {what, reading_a, reading_b}                          (empty when clear)
answer_to_pending: picked option / value given / "as written"                  (only when pending is set)
```
- Prompt: the rule types in plain words (from `docs/RULE_MANUAL.md`), the list of valid names (products,
  categories, suppliers, countries, warehouses) so typos map to real names, and **invented** few-shot examples
  (not the 17 example sentences). Dates stay dates: code converts them.
- Main reading: astra, temperature 0.
- **Self-consistency (open, decided after measuring in slice 5):** compare several readings after resolving (§5.4).
  Facts (OpenAI pricing, Nov 2026): `gpt-6.2-astra` is the flagship for complex work at $8/$40 per 1M tokens;
  `gpt-6.2-sol` is the everyday model at $2/$10, a quarter of the price. Options:
  - A. One astra reading (no doubt signal). Cost 1×.
  - B. Three astra readings that must agree. Cost 3×.
  - **C. Cascade (Taha's idea): three sol readings in parallel; all agree → use it; they disagree → one astra reading
    as the upgrade; astra agrees with a sol reading → use it; still split → `question` with the readings as options.**
    Cost 0.75× when sol agrees, 1.75× when it doesn't; a second round only on disagreement.
  Measure on the 17 cases + reworded + extended: how often sol agrees with itself, how often a unanimous sol reading is
  wrong, the time per round. C only if unanimous-but-wrong sol readings are rare. The parser picks the model per call
  (`chat_json(model=...)`), so Iram's MODELS (astra main, sol as outage fallback) stay as they are; tell Iram.
- The schema follows Iram's strict-mode rule: every key present, unused ones `null` (DECISIONS 2026-12-11). It is our
  own extraction schema (names, quotes, doubts), not `shared/schema/openai/parse_result.openai.json` (ids): code turns
  the table into the contract's `ParseResult`.

### 5.3 Ground (ground.py): evidence for every rule
- The quote must appear in the message or the named file: exact after normalising case and spaces, else the best
  window with a similarity ≥ 0.90 (`difflib`). The match gives `{source, start, end}` for highlighting.
- Every number in the row (days, units, euros, weeks, dates) must appear in its quote, written as digits or words
  ("thirty", "4 weeks" = 28 days allowed by a small unit table).
- Not grounded → retry the extraction once with the reason ("your quote is not in the text"); still not → `question`:
  "I couldn't find where you said …", naming what we read.

### 5.4 Resolve (resolve.py)
- Names → ids with `rules.resolve_name` and `rules.resolve_selector` (handles "TH" = Thailand); the selector is kept in
  `scope.selector` (contract v0.6).
- No match → `question` with the closest real names ("Did you mean Brenkhof Produktion?"). Exception: a supplier the
  planner introduces as new ("we start buying from NewCo") with no close match → `data_gap` (order cost, prices, lead
  times missing). "Only from X" where X doesn't sell the product → `question`. A stock total across both warehouses →
  ask, then decline (DECISIONS 2026-12-11).
- Dates → weeks: explicit dates use `rules.weeks_overlapping(..., "any_day")` (D3: a closure blocks every week it
  touches); a month name uses the README month rule `rules.month_of_week` (April = no plan week). "Every second week"
  → explicit week list. For `>=` totals write the planner's weeks; `rule_to_checks` trims the weeks that can't arrive.
- Stock-type rules (`stock_min`, `stock_max_on_arrival`, `lost_sales_max`, `stock_value_max`) never get
  `scope.suppliers`: a supplier or country selector resolves to the products it supplies (DECISIONS 2026-12-11).
- `targets` → active rule id by `label`, `description` and scope; two candidates → `question` naming both.
- Output: draft rules in the contract format (no ids), plus the quote and its span in `source`.

### 5.5 Check (checks.py)
In this order, each result kept as evidence:
1. Required number missing (null) → question naming it. **Never filled in.**
2. `rules.validate_rule()` errors → **repair once** (send the errors back to the LLM), then re-check; still failing →
   `decline` (unsupported) or `question`.
3. Document vs data: a file states a value that differs from `db.sqlite` (price, lead time, minimum). The planner
   said to use the document → propose the `data_change` naming the old value; only mentioned in passing → `question`
   with `cause.kind: "document_vs_data"` naming both values (DECISIONS 2026-12-11).
4. Data gaps: the rule's ids against `rules.suspect_values(data)` and the fields the rule needs (country for a country
   selector, lead time for the lanes in scope, price for spend) → `data_gap` citing the database value
   ("Supplier.Country is empty for Mekoralis Trading").
5. Ambiguity: for each `unclear` item, build both readings, compare `rules.rule_to_checks()`. Same checks → not a real
   ambiguity, use the literal reading. Different → `question` with both readings as options.
6. `rules.impossible_reason()` → `decline` with the reason. Exception D5: a lost-sales limit below the unavoidable
   lost sales (`rules.min_lost_sales`) → `question` offering the first possible week.
7. `rules.find_conflicts()` against the active rules → `question` naming the active rule and its value.
(The service's trial solve, CONTRACT §5, can still turn a proposal into `decline` or `question`.)

### 5.6 Decide (decide.py): fixed rules, first match wins
| Signal | Answer |
|---|---|
| `intent = not_a_rule`, or kind `unsupported`, or the rule only acts after week 13 (proposal that changes nothing, said so) | `decline` / no-op proposal |
| unreadable file, ungrounded quote, unknown name, two rules match "the old rule" | `question` |
| required number missing | `question` |
| needed data value missing or suspect | `data_gap` |
| a file's value differs from the data, not told to use it | `question` (document_vs_data) |
| new supplier not in the data | `data_gap` |
| two readings with different checks (or self-consistency split) | `question` |
| impossible (lost-sales limit below the unavoidable: `question`, D5) | `decline` |
| conflict with an active rule (also: no plan with the active rules, a plan without them) | `question` |
| none of these | `proposal` |
- Only "cannot both hold" is a conflict (D7): a stricter or looser rule of the same type is a proposal, both stay
  active, the text says which one binds. Only "replace", "instead", "change … to", "no longer" remove a rule.
- `pending.questions_asked >= 2` → propose the best (literal) reading instead of asking a third time.
- In a batch (several rules), clear rules wait in `pending.draft_ops`; only the unclear part is asked (CONTRACT §3).

### 5.7 Reply (reply.py): text, cause, evidence
- Proposal: "I understood: …" using `rules.describe()` per rule, the quote for each, and the reading we chose when a
  detail was unstated ("in both warehouses").
- Question / data_gap / decline: the cause with the **exact names from the data** in `cause.mention` (the grader looks
  for them), the evidence (quote, database value or active rule), and for questions the options.
- `pending` filled as the contract says: `original_text`, `files`, `options`, `literal_ops`, `missing`,
  `draft_ops`, `questions_asked`.

### 5.8 Follow-up (followup.py), when `pending` is set
Contract order: (1) "as written" → `literal_ops`; (2) picks an option → its ops; (3) gives a missing value →
`data_change` + the original rule, scopes re-resolved; (4) changes the rule → parse `original_text` + answer;
(5) unrelated → drop `pending`, parse as new.

### 5.9 Every decision shows its reason and where it came from
Not only rules: every answer type carries evidence (`cause.evidence`, proposed to Iram), shown in the text:
| Answer | Evidence |
|---|---|
| proposal | the quote and where it sits (message, or file + position, for highlighting) |
| question: conflict | the active rule, its value and its quote |
| question: ambiguity | the readings, and for each the products/suppliers it covers |
| data_gap | the table, the record and the field with its value ("Supplier.Country is empty for Mekoralis Trading") |
| decline: impossible | the reason and the numbers behind it (capacity vs needed stock) |
| question: lost-sales limit too strict (D5) | a small map: per product, the first week an order can arrive, from which supplier, with which lead time (`rules.first_arrival_week`); e.g. "Coconut Water: earliest week 3 (Lotavana, 2 weeks)" |

## 6. Data cache
`rules.load_data(db_path)` and `rules.load_names()` once per process; reloaded after `/reset` (new `db_path` or an
empty `active_rules` after a non-empty one) and when the active `data_change` rules differ from the last call
(`rules.apply_rule_changes`). Active rules are never looked up: the service passes them.

## 7. Time budget (110 s)
- `llm.chat_json` has its own hard deadline (90 s across retries); the parser passes the time left so retry, repair and
  self-consistency never push `parse()` past 110 s.
- One astra extraction: measure first (target ≤ 20 s). Retry, repair and the sol fallback each cost one more call.
- Self-consistency is switched on only if 3 parallel readings stay under 40 s at the 95th percentile on the 17 cases;
  a deadline check before each extra call skips it when time is short (main reading wins).

## 8. Testing
- Unit tests without the API: recorded extraction tables → expected `ParseResult` for the 17 cases (ground, resolve,
  checks, decide, reply, follow-up).
- Score with `eval/run_eval.py` (logs to `eval/score_log.jsonl`): `tests/run_tests.py` on the 17 examples, `eval/reworded`, and `eval/extended` (52 cases). Before/after numbers
  in `status/parser.md` for every slice; a change that only helps the original wording doesn't count.

## 9. Build order (slices)
1. Skeleton + clear rules (level 1–2): read text, extract, ground, resolve, validate, proposal. ex-01…07.
2. Documents: files.py, quotes in files, batches, valid/invalid rows. ex-08, 09, 10, 17.
3. Gaps, ambiguity, impossible, conflicts, follow-ups. ex-11, 12, 13.
4. Replace / remove / undo / long case. ex-07, ex-16.
5. New concepts and rewordings: ex-14, 15, `eval/reworded`, `eval/extended`; then self-consistency if timing fits.

## 10. Left to the builder (my calls, can be changed)
- Exact prompt wording and the invented examples.
- Similarity threshold 0.90 and the small number-words/unit table for the number check.
- `.eml` HTML stripping and how much of quoted older mails to keep (keep all, the quote search needs it).
- Contract additions to propose to Iram: `source.span` `{file, start, end}` on rules, and `cause.evidence` (a short
  string) on question/data_gap/decline, both optional and additive.

## 11. Creative features: where each idea lives

| Idea (from our talks) | What it becomes | Where | When |
|---|---|---|---|
| Measuring doubt | Self-consistency, option C cascade (sol ×3 → astra) | §5.2 | slice 5, after measuring |
| Showing the planner the choice | Ambiguity questions list the readings with the products each covers | §5.5, §5.9 | slice 3 |
| | Priced options in conflict questions ("A: +€1,240, B: −€3,870") | service (Iram) | later |
| Proving where a rule came from | Grounding check + quote position → highlighted sentence in the PDF/email/message | §5.3, `source.span` | slice 1–2; UI with Iram |
| Every decision with its reason | Evidence for every answer type, incl. the lead-time map for lost-sales limits | §5.9, `cause.evidence` | slice 3 |
| Forecasting problems early | Data health check at startup (`suspect_values` over all data → known gaps ready before the first message) | §5.5 | slice 3 |
| | Shortage warnings after a solve ("this rule causes 120 units short of Coconut Water in week 6") | service/solver | later |
| Planner language | Proposal text from `rules.describe()`, with the reading chosen for unstated details | §5.7 | slice 1; UI later |
| Understanding meaning, not words | Invented few-shot examples, scores on reworded + extended sets | §5.2, §8 | every slice |
| Showing how each decision was reached | A drawn trace per answer: which step fired (ground → resolve → checks → decide) and the evidence behind it, for the chat UI and the demo | parse trace + UI (Iram) | later |
| Reading the news for supply risks | Read news items (`bonus/b_external_signal/news/`: e.g. a poor Thai coconut harvest, a Spanish olive-oil problem), decide which ones touch our suppliers, products or countries (war cutting a shipping route, a fire in the fields of one country), warn the planner with the reason and the affected products, draft supplier inquiries, then turn the prepared supplier replies into proposed rules. This is bonus track B; it reuses the parser (extract → ground → resolve) on news and replies | parser + service | after the core works |
| Bonus tracks A/B | Reuse the parser for log patterns (A) and supplier replies (B) | — | after the core works |
