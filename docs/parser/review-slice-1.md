# Parser slice 1: independent review and what we did about it

Review date: 2026-12-12, by a fresh reviewer agent that had not seen the build (read-only). Branch `parser/slice-1`.
Everything below is either **fixed** (with the test that pins it) or **left for a later slice** (with the slice).
Tests live in `parsing/tests/`; run `python -m pytest parsing/tests -q`.

## Findings that could produce a wrong plan (−0.5)

| # | Finding | Example | Status | Pinned by |
|---|---|---|---|---|
| 1 | "Replace / remove / change" was read as a new rule: the old rule stayed active and still bound. | R1 snacks 30 days Hamburg; "Change the Hamburg snack stock to 20 days instead" → add-only | **Fixed, then improved:** every table row now has an `action` (add / replace / remove) and a `target` (the active rule's id). Replace → `remove` + `add`; remove → `remove`; undo → `rules.invert_ops(history[-1])`; unknown target → question listing the active rules. If the model says "add" but the planner talks about changing and an active rule of the same type covers the same products → question "replace R1 or in addition?" | `test_actions_time.py`: `test_ex07_replace_gives_remove_plus_add`, `test_ex07_remove_gives_remove_only`, `test_unknown_target_asks_which_rule`, `test_add_that_talks_about_change_and_overlaps_asks`, `test_undo_inverts_the_last_approval`; `test_review_fixes.py::test_replace_is_never_an_add_only_proposal` |
| 2a | Week lists were "grounded" by any week between the smallest and largest number in the quote. | "weeks 3 and 9" read as 3–9 | **Fixed:** a range counts only if the quote says it ("3 to 9", "3-9", through, until). | `test_week_list_needs_a_range_word` |
| 2b | Dates and months were never checked against the quote. | "Lotavana is closed for the holiday" + invented 8–12 March | **Fixed:** the day and the month must be in the quote; month names too. | `test_dates_and_months_must_be_in_the_quote` |
| 2c | Names in the rule were never checked against the message. | "Keep 20 days on snacks" + invented Munich | **Fixed:** every selector name must be in the message (aliases and small typos allowed). | `test_selector_names_must_be_in_the_message`, `test_invented_warehouse_becomes_a_question_not_a_plan` |
| 2d | "In week 5" read as "from week 5" (5–13) was accepted. | "no orders in week 5" | **Fixed:** an open range needs from/after/onwards/starting in the quote. | `test_open_range_needs_a_from_word` |
| 3 | One close name was accepted even when it was another product. | "coconut oil" → Coconut Milk; "olive oil 1 l" → 500 ml; "Mekoralis Ltd" → Mekoralis Trading | **Fixed:** a close spelling counts only if each written word is a slip of the real word in the same place, and a size, if written, is the same. | `test_small_slips_are_understood`, `test_different_names_are_asked` |
| 4 | "Before week 5" pushed the model to an off-by-one. | before week 5 = 1–4, but 4 isn't in the quote | **Fixed twice:** the grounding understands before/until/last/first/final, **and** the table now has `before_week`, `until_week`, `after_week`, `first_n_weeks`, `last_n_weeks`: the model writes the planner's number, code counts the weeks. | `test_relative_weeks`, `test_time_words_are_counted_by_code`, `test_time_word_numbers_are_grounded` |

## Findings that turned clear rules into questions (0 instead of +1)

| # | Finding | Status | Pinned by |
|---|---|---|---|
| 5 | Numbers written differently weren't recognised: fortnight, half, per cent, 90k, €90 000, 1 200, 1.2 million, a dozen, fortnightly, cents. | **Fixed** (all of these). Still open: "one and a half thousand", "biweekly" meaning twice a week. | `test_more_number_forms` |
| 6 | Stock rules "for products from supplier X / country Y" always failed validation (stock has no supplier). | **Fixed:** code lists the supplier's products (from the lanes) or uses `product_supplier_country`. Note: "from Lotavana" for a product that ALSO has another supplier is an ambiguity (ex-11 style) → slice 3. | `test_stock_rule_by_supplier_lists_its_products`, `test_stock_rule_by_supplier_country` |

## Minor findings

| # | Finding | Status | Pinned by |
|---|---|---|---|
| 7 | An empty week list (e.g. "only every week") crashed inside the parser (caught as "internal error"). | **Fixed:** a clear issue, and validation runs before the description is written. | `test_every_week_allowed_is_an_issue_not_a_crash` |
| 8a | One unsupported row in a batch dropped the clear rows too. | **Left → slice 3** (`pending.draft_ops`: ask about the unclear part only, keep the clear rules). | — |
| 8b | Whole numbers sent as decimals (12.0) failed validation and cost a repair round. | **Fixed:** cast to int except for fractional params. | `test_integral_floats_become_ints` |
| 8c | A category written as a product ("Snacks") → question. | **Fixed:** moved to the right key. | `test_category_written_as_product_is_moved` |
| 8d | Near-match search takes ~2 s per quote it can't find in 20 kB of text, outside the parse budget. | **Left → slice 2** (documents): cap the text searched per quote and count the time against the budget. | — |
| 8e | A fragment quote ("21 days", "no orders") is accepted: weak evidence. | **Skipped (Taha, 13:15), open:** as a plain check it turns correct document rules into questions ("our plant is closed…", the name only in the signature). Idea for later: a name-linking step that links the sentence to its entity ("our plant" → Brenkhof via the sender) as evidence. | — |
| 8f | An OpenAI error during the repair round discarded the first reading. | **Fixed:** keep the first reading's question. | `test_error_during_repair_still_answers_from_the_first_table` |
| 8g | `pending` / `questions_asked` unused, so "Apply the rule exactly as I wrote it." isn't handled. | **Left → slice 3** (follow-ups). | — |
| 8h | `data_change` isn't a row type, so price / lead-time changes become declines. | **Left → slice 5** (new concepts, ex-15). | — |

## Also changed after Taha's review of the fixes (2026-12-12)

- **Repair messages point at one cell.** Every problem names the row, its action and type, its quote, and the field
  with its value: `row 2 (add stock_min, quote 'In Munich, 15 days are enough'): params.days = 25: this number is
  not in the quote`. So the model fixes that cell, not another 25 elsewhere. Pinned by
  `test_repair_message_points_at_row_and_field`.

## Left for later slices (one list)

| Slice | Item |
|---|---|
| 2 (documents) | files → text (pdf/eml/csv/txt, `pypdf` from Iram); cap and time the near-match search on long texts (8d); stronger quotes (8e); batches with rows marked draft/not approved |
| 3 (careful answers) | batches with one unclear row keep the clear rows in `draft_ops` (8a); follow-ups with `pending` incl. "Apply the rule exactly as I wrote it." (8g); data gaps (Mekoralis has no country, Siamelle "TH", Wiszelka→Body Lotion lead time); ambiguity by comparing checks; impossible / D5 lead-time map; conflicts citing the active rule; evidence for every answer; "products from X" when X is one of several suppliers |
| 4 (rules over time) | the long case ex-16 (partial changes: "30 days in Hamburg, none in Munich"); several targets in one message; undo of several steps |
| 5 (new concepts) | `data_change` rows (8h, ex-15); new concepts like a harvest cap (ex-14); "one and a half thousand", "biweekly" = twice a week; self-consistency (sol ×3 → astra) after measuring; extended and reworded sets |
| later | name-linking step for 8e ("our plant" → the sender's supplier); priced options in conflict questions; shortage warnings; the drawn decision trace; news reading (bonus B) |
