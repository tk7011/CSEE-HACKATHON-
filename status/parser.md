# Status: Taha (parser)

**Updated:** 2026-12-12 06:30 by Claude (for Taha)

## Now
- Slice 1 (clear one-sentence rules, ex-01..07 turn 0) built on branch `parser/slice-1`: extract → ground → resolve →
  validate → one repair round → reply. Waiting for a **live run with a real key** (`python parsing/tools/live_check.py`).

## Done (since last update)
- `docs/parser/scoring.md`: where the parser wins and loses points.
- `docs/parser/io.md`: parser inputs and outputs, updated to contract v0.5.
- DECISIONS.md: one LLM table per message; quoted source sentence kept for highlighting; code decides the answer type.

## Last score
`Offline: 67/67 parser tests pass (recorded tables for ex-01..07 give exactly the fixtures' checks; 17 tests pin the review's findings). Live: not run yet (no key here).`

Known limits until slice 4: remove/replace/undo, and messages with change words ("instead", "replace", "change") while rules are active, get a question asking for the full new rule (never an add-only proposal).

## Blocked / Requests to the other roles
- **Anyone with the OpenAI key:** run `python parsing/tools/live_check.py` and `python parsing/tools/live_check.py --reworded`
  with `OPENAI_API_KEY` set in the shell, and paste the output to Taha. This is also the first real-key test of
  `service/llm.py` (gpt-6.2-astra structured output).
- **Service (Iram): add `pypdf` to the image** (`planner/requirements.txt` or the Dockerfile) for slice 2 (PDF attachments).
- **Service (Iram): solve before answering.** When `parse()` returns a `proposal`, the service tries a solve with all
  active rules + the new one, before it replies to `/message`:

  ```
  parse → "proposal" → the service tries a solve with all rules + the new one
     → no plan possible?  → change the answer to "decline" ("it doesn't fit because…")
     → no plan only together with an active rule → "question" naming that rule (contract §5)
     → plan found?        → send "proposal" and keep that plan ready for /approve
  ```

  It costs no extra time, because the solve has to happen anyway, just earlier: `/approve` then returns the kept plan
  instantly. The parser can't know that a rule is impossible (ex-13: 90 days for every product doesn't fit the
  warehouses) without the solver, so this catches the −0.5 cases. Contract §5 already describes the conflict part;
  please confirm the service does all of it at `/message` (or tell me what to change).

- **Service (Iram): rewordings that change more than words.** The final test rewords every rule, and the parser must
  understand meaning, not phrasing. `shared/reword_fixtures.json` has 3 rewordings per turn, mostly synonyms
  ("beverage", "cover"). For the parser eval, please add rewordings that also change the *structure*, for example:
  - other units: "4 weeks of stock" for 28 days; "a month" for weeks 1–4; dates instead of week numbers
    ("25 Jan to 7 Feb") and the other way round
  - scope said differently: "everything we buy from Lotavana" instead of naming products; "both sites" for warehouses;
    a product by SKU or a short name ("the olive oil")
  - other sentence shapes: the exception first ("Unless stock is below 10 days, …"), negations ("never more than"),
    two rules in one sentence, the rule split over two sentences, small talk around it
  - real-life noise: typos in names ("Brenkof", "Germay"), lower case, abbreviations ("HH" for Hamburg)
  Keep the expected output the same as the original turn, so scores stay comparable.

## Contract change proposal (v0.7 candidates, both optional and additive)

**1. `source.span`: where the quote sits, for highlighting.** On each rule's `source` (CONTRACT §2), add
`"span": {"file": "thread.eml" | null, "start": 812, "end": 850}` (character offsets into the message text, or into the
file's extracted text when `file` is set). The parser fills it from its grounding check (every quote must be found in
the input). The chat UI can then highlight the exact sentence in the message/PDF/email. Solver and checker ignore it.

**2. `cause.evidence`: the proof behind a question, data_gap or decline.** In `ParseResult.cause` (CONTRACT §3), add
`"evidence": [{"kind": "quote" | "data" | "rule" | "reason", "text": "...", "span": {...} | null}]`, e.g.
`{"kind": "data", "text": "Supplier.Country is empty for Mekoralis Trading"}` or
`{"kind": "rule", "text": "R1: snacks keep at least 45 days of stock"}`. Logs, `GET /rules` and the UI can show why we
asked or declined. The grader still reads only `text`; nothing else changes.

(Accepted in v0.6, thanks: `scope.selector`.)

## Earlier contract change proposal
**Optional `scope.selector`: remember how a scope was chosen, not only the ids.** (additive, for Iram to review)

- **What:** an optional key `selector` inside `scope`. It records the planner's own grouping, for display, audit and
  re-resolving. The solver and the checker ignore it; the ids in `scope` stay the only thing that is planned with.
  ```json
  "scope": { "suppliers": null, "products": [7,8,9,10,11,12], "warehouses": null, "weeks": null,
             "selector": { "category": ["Drinks"] } }
  ```
  Keys (all optional, combined with AND): `category` (list of category names), `supplier_country` (list of country names),
  `product_name_contains` (list of words, e.g. `["coconut"]`), `supplier_names`, `product_names`,
  `warehouse_names` (as the planner said them, after matching to the data).
- **Why:**
  1. **Data fixes:** when a later `attribute` change sets a value (e.g. Mekoralis's country), the rules whose selector
     uses that field can be re-resolved by code (`rules.resolve_selector`) instead of by a new LLM reading.
  2. **Readability:** `GET /rules`, explanations and the chat UI can say "all Drinks" or "suppliers in Thailand"
     instead of id lists. The jury looks at `GET /rules`.
  3. **Conflicts and references:** "the drinks rule" and overlaps between rules are easier to find by selector.
- **Shape change:** `rule.schema.json` (scope gets an optional `selector` object; in the OpenAI strict schema: all keys
  present, `null` when unused), `rules.normalize_rule` / `to_wire` pass it through, `validate_rule` checks that the
  selector resolves to exactly the ids in `scope` (catches LLM mistakes). Nothing else changes; every v0.5 rule stays valid.

## Next
1. Agree the parser design with Taha, then build in slices: level 1–2 rules → documents → gaps/conflicts → replace/remove.
2. Bonus tracks: later, after the core works.
