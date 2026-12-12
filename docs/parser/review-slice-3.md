# Review of parser slice 3 (independent reviewer, 2026-12-12 ~14:20)

Reviewed commit 94b1fd7. The reviewer also ran gaps / lost-sales / impossible / conflict checks over every expected
proposal turn in `shared/rules_fixtures.json`: none fired (no false alarms on the kit's proposals).
Fixes: commit after 94b1fd7, tests in `parsing/tests/test_review_slice3.py` (invented scenarios).

| # | Sev | Finding | Status |
|---|---|---|---|
| 1 | high | Lost-sales question dropped the other rules of the message ("as written" → only lost_sales) | fixed: others in `draft_ops`; 3rd-question path keeps them; no IndexError on empty options |
| 2 | high | A7 replaced an active rule on any change word anywhere ("Quick update … weeks 9 and 10 either" removed weeks 4–5) | fixed: words only in the row's own sentence; "also/too/either/…" → add; different weeks need "instead / change of plan / moved / no longer …" |
| 3 | med | Reply turn: draft rules added twice when the model re-reads the original message | fixed: drafts equal to a re-extracted rule (type, params, warehouses, weeks, selector) are dropped |
| 4 | med | Model failure in a reply turn wiped `pending` (literal/draft ops lost) | fixed: pending carried over, questions counted |
| 5 | med | Conflict "keep the old rule" option dropped the product in every warehouse | fixed: split per warehouse; option only if the parts no longer clash |
| 6 | med | "As I said, replace R1" matched "as written" | fixed: only short "apply/use … as (I) wrote/written/stated" replies; the rest goes to the model's `reply.kind` |
| 7 | low | impossible check counted rules the same message removes | fixed |
| 8 | low | A6 picked a rule on one shared common word | fixed: ≥2 distinctive words, or 1 that is a supplier/product name |
| 9 | low | Two-question cap not applied to data_gap and name questions | OPEN: a data_gap has no value to fall back on; name questions have no literal reading. Watch in the exam. |
| 10 | low | A1 pushes the model to invent a rule for "what does week 3 look like?" | softened: the repair note says a question/thanks stays not_a_rule |
| 11 | low | batch `keep` dropped removes; `_reresolved` label; `_pick` docstring | fixed. Open: provisional empty-scope rule isn't validated (only used for the gap answer); gaps cache unbounded (tiny) |
