# Parser Slice 3 (careful answers) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** the parser answers data gaps, real ambiguities, conflicts and impossible rules correctly, handles the
planner's replies to our own questions, and tries harder before asking (DECISIONS 13:15).

**Architecture:** same pipeline (extract → ground → resolve → check → decide → reply). New checks run after resolve;
follow-ups re-read the original message together with the reply; ambiguity uses one small focused model call (like
the row judge) that writes both readings as rows, and code compares their checker checks.

**Tech Stack:** Python, `shared/rules.py` (`suspect_values`, `find_conflicts`, `impossible_reason`, `min_lost_sales`,
`first_arrival_week`, `rule_to_checks`, `resolve_selector`), `service/llm.py`.

**Spec:** `docs/superpowers/specs/2026-12-12-parser-design.md` §5.5–5.9; `DECISIONS.md` 04:05–13:35;
`docs/parser/question-cases.md`; `CONTRACT.md` §3 (pending, the 5-step follow-up order, cause).

## Global Constraints

- Practice / exam (DECISIONS 13:35): every new mechanism is unit-tested with the **invented scenarios** below; the kit's
  ex-11, ex-12, ex-13 are only the final practice check; Iram's extended set is the exam at the end, failures read as
  categories only.
- The 1-in-3 principle (DECISIONS 13:15): ask only when the input lacks the answer or the test expects a question.
- Every question / data_gap / decline names its cause with exact data names (`cause.mention`) and states its evidence.
- Budget unchanged: parse ≤ 100 s, each model call ≤ min(90, time left − 5); new model calls run in parallel where they can.
- No kit sentence in any prompt (existing test). No model named outside `service/llm.py`.

## Review Focus

1. A rule that touches a gap only for some products (one of three suppliers has no lead time): ask only about that part, keep the rest (T7).
2. A reply that does two things ("Mekoralis is in Vietnam, and make it 30 days"): both the data fix and the changed rule (T2).
3. A conflict with a rule of a different warehouse only (no real overlap): not a conflict (T4).
4. A reading pair whose checks are identical ("in both warehouses" vs unstated): propose, no question (T3).
5. A third question in a row on the same message: propose the best literal reading instead (`questions_asked >= 2`, design §5.6).

---

### T1. Data health check and data gaps
**Files:** create `parsing/gaps.py`; test `parsing/tests/test_gaps.py`.
**Interfaces:** `known_gaps(data, db_path) -> list[dict]` (cached per data version; wraps `rules.suspect_values`);
`gaps_for(rule, selector, data, gaps) -> list[dict]` returning `{"entity", "id", "name", "field", "value", "why"}`.
**What a rule depends on:** a country selector → the country of every supplier of the products concerned; any rule
touching ordering (line_max, sum_limit spend, multiple_of, order_size_min) → the lanes' price / lead time /
minimum it uses; stock rules → the lanes that can supply the products (lead time). A name the planner introduces as a
new supplier (A3, "new") → data_gap listing what's missing.
**Invented scenarios (tests):**
- "Hold three weeks of stock for everything we source from Vietnam." → Mekoralis Trading has no country → `data_gap`
  naming Mekoralis Trading and `country`, evidence "Supplier.Country is empty for Mekoralis Trading".
- "Order Body Lotion 250 ml only from Wiszelka Partners from now on." → that lane has no lead time → `data_gap`.
- In-memory copy of the data with Castorella's order cost blanked + "Keep weekly orders to Castorella under 5,000 euros"
  → `data_gap` (proves it isn't a list of the kit's known gaps).
- "Hold 20 days of stock for all drinks." → no gap → proposal (a gap elsewhere in the data doesn't matter).
- "Siamelle Naturals products need 30 days" → "TH" is Thailand, not a gap.

### T2. Follow-ups: replies to our own question
**Files:** create `parsing/followup.py`; modify `parsing/parse.py` (pending path), `parsing/schema.py` (+ `data_change`
row type for attribute changes: `{"entity", "name", "field", "value"}`); test `parsing/tests/test_followup.py`.
**Interfaces:** `reply_kind(table, pending) -> "as_written" | "option" | "value" | "changed" | "unrelated"`;
the model reads `pending.original_text` + our question + the reply together and fills the same table (+ `intent:
"answer"`, the picked option, given values).
**Order (CONTRACT §3):** as written → `pending.literal_ops`; picks an option → that option's ops; gives the missing
value → `data_change` + the original rules re-resolved on the changed data; changes the rule → the new reading;
unrelated → drop `pending`, parse as new. Clear rules waiting in `pending.draft_ops` are added in every case except
"unrelated". `questions_asked >= 2` → propose the literal reading.
**Invented scenarios:**
- We asked about Mekoralis's country; reply "They're a Vietnamese company." → ops: data_change (Mekoralis country =
  Vietnam) + the original rule re-resolved.
- We offered two readings; reply "the second one, please" → option 2's ops.
- Reply "Apply the rule exactly as I wrote it." → literal ops.
- Reply "Make it two weeks instead." → the changed rule (14 days).
- Reply "Also, no orders from Lotavana in week 9." (ignores our question) → parsed as new, pending dropped.
- Reply "Vietnam. And make it 30 days for those." → data_change + the changed rule.

### T3. Ambiguity: ask only if the plans would differ
**Files:** create `parsing/readings.py`; modify `parse.py`; test `parsing/tests/test_readings.py`.
**Interfaces:** `two_readings(message, row, deadline_s, call) -> (row_a, row_b)` (one small focused call, smaller
model, runs only for rows with `unclear` items, in parallel per row); `same_plan(rule_a, rule_b, data) -> bool`
(compares `rules.rule_to_checks`).
**Decision:** same checks → propose the literal reading; different → question with both readings, each listing its
products/suppliers, saved as `pending.options` (T2 option replies use them).
**Invented scenarios:**
- "Keep 30 days for products from Spain." with products that have a Spanish and a non-Spanish supplier → two readings
  (any supplier in Spain vs only Spanish suppliers) with different products → question listing both product sets.
- "Keep 30 days of stock for drinks." marked unclear "which warehouses" → both readings give the same checks → proposal.
- The model marks nothing unclear → no extra call.

### T4. Conflicts
**Files:** modify `parse.py` (after resolve, before the answer); test `parsing/tests/test_conflicts.py`.
**Interfaces:** uses `rules.find_conflicts(new_rule, active_rules, data)`.
**Decision:** a conflict → `question` naming the active rule, its value and its quote, with the two choices (keep the
old rule and narrow the new one, or replace the old one) saved as options. Same-type stricter / looser → not a
conflict (D7), proposal says which binds.
**Invented scenarios:**
- Active "at least 40 days for pantry products"; new "never more than three weeks of stock of anything in Munich" →
  question naming the pantry rule.
- Active "at least 40 days for pantry products in Hamburg"; new "at most 21 days for pantry in Munich" → no overlap →
  proposal.
- Active "at least 20 days for snacks"; new "at least 35 days for snacks" → not a conflict → proposal saying 35 binds.

### T5. Impossible rules and the lead-time map (B4, B5)
**Files:** modify `parse.py`, `reply.py`; test `parsing/tests/test_impossible.py`.
**Interfaces:** `rules.impossible_reason([*active, new], data)`; for `lost_sales_max`: `rules.min_lost_sales` and
`rules.first_arrival_week(data, product)` per product.
**Decision:** impossible → `decline` with the reason and its numbers. A lost-sales limit below the unavoidable →
`question` with the map: per product, the earliest week an order can arrive, with supplier and lead time
(DECISIONS 13:15, B5), options "from those weeks" / "keep as written".
**Invented scenarios:**
- "Keep 120 days of stock for every household product." → decline with capacity vs needed numbers.
- "No lost sales at all on personal care products." → question with the per-product earliest weeks.
- "No lost sales on personal care from week 6." → possible → proposal.

### T6. Try harder before asking (A1, A3, A4, A6, A7)
**Files:** modify `parse.py`, `resolve.py`, `extract.py` (repair notes); test `parsing/tests/test_try_harder.py`.
- **A1** no rule found but the message has a number or a known name → one "look again" repair.
  Scenario: "It'd be great if HH never dropped under 20 days of snacks, thanks!" → proposal.
- **A3** unknown name → repair with the 3 closest real names; the model picks one or says "new" (→ T1 data_gap).
  Scenarios: "Brenkhoff Gmbh" → Brenkhof Produktion; "Kokoya Ltd, our new coconut supplier" → data_gap.
- **A4** several matches → code decides by context: plural / "all" / "products" / "range" → all matches; a size
  → the product of that size; else repair; ask only if two remain.
  Scenarios: "30 days for all coconut products" → the three coconut products; "the coconut water" → Coconut Water 500 ml.
- **A6** which active rule → code matches the message against active rules (supplier, product, category, weeks,
  label words); exactly one → use it. Scenario: active R1 Lotavana block + R2 snacks stock; "Drop the Lotavana block."
  → remove R1.
- **A7** add + change words + overlap → same type and same scope → replace; partial overlap → ask.
  Scenario: active Castorella block weeks 2–4; "Change of plan: Castorella is closed in weeks 6 and 7." → replace.

### T7. Batches keep their clear rules
**Files:** modify `parse.py`; test in `test_followup.py`.
**Decision:** a message with clear rules and one that needs a question / data gap → ask only about that one; the clear
rules go to `pending.draft_ops` and are proposed with the answer (T2).
**Scenario:** "25 days for drinks, 10 days for Zebra Snacks, and no orders from Siamelle in week 4." → question about
"Zebra Snacks" only; reply "I meant Cashew Mix" → proposal with all three rules.

### T8. Evidence in every careful answer
**Files:** modify `reply.py`; covered by T1–T7 tests (each asserts the evidence text and `cause.mention`).
Evidence kinds: quote (message/file + position), data value, active rule (id, description, quote), reason with
numbers. If Iram accepts `cause.evidence` (status proposal), it is filled too.

### T9. Multi-turn live check
**Files:** modify `parsing/tools/live_check.py` (`--turns all`, `--set kit|extended`).
Runs whole conversations through `parse()`: approves our proposals into `active_rules` / `history`, passes our
`pending` back, and compares each turn with the expected type and checks.

### End of slice
1. Offline suite green (all old + new tests).
2. Practice: `live_check.py --turns all --cases ex-11,ex-12,ex-13` (+ `--reworded`).
3. Exam: `live_check.py --set extended --turns all` → score by category into `status/parser.md`; no case-specific fixes.
4. Independent review (fresh reviewer agent) → `docs/parser/review-slice-3.md`.

**Out of slice 3:** document vs data values (B6) and price / lead-time data changes → slice 5; the name-linking step
(8e) → later.
