# Status: Taha (parser)

**Updated:** 2026-12-12 10:30 by Claude (for Taha, slice 2 head start)

## Now
- **Slice 1** (clear one-sentence rules, ex-01..07; add / replace / remove / undo) built by Taha on `parser/slice-1`.
- **Slice 2** (documents, ex-08, 09, 10, 17) built on branch `claude/project-thread-yroqu4` as a head start for Taha
  (PR into `parser/slice-1`, not merged). Waiting for a **live run with a real key** for both slices.

## Handoff from Claude (2026-12-12 morning): slice 2, what is done and what is left for Taha
Done (offline, mocked model answers; `python -m pytest parsing/tests -q` → **101 passed**, was 76):
- `parsing/files.py`: `.txt`, `.eml` (headers + every text part, quoted-printable decoded, HTML stripped), `.csv`
  (`row N: <original line>` so quotes still match), `.pdf` (`pypdf`, page markers; stdlib fallback if pypdf is
  missing). Unknown extensions are sniffed. Never raises.
- `parse.py`: files go into `sources` next to the message; unreadable file → question naming it (no model call);
  `source.file` = where the quote was really found; CSV rows marked draft/cancelled/… are left out and the
  proposal says so; `pending.files` filled; "no rule found" names the files.
- `ground.py` (review 8d): near-match search on long texts only starts at the quote's own words (≈3× faster on
  25 kB, much more on normal text); after the parse deadline only exact quotes count.
- `prompt.py`: rules for files (only decided rules in force, skip ideas/drafts/admin noise, "we" = the sender,
  quote must hold the numbers/dates) + 2 invented document examples (an email and a CSV). A test checks that no
  sentence of the kit's documents is in the prompt.
- `reply.py`: proposal says which file each rule comes from; `unreadable_file` question.
- `tools/live_check.py`: now passes the case's files; default cases ex-01..10 + ex-17.
- `docs/parser/io.md`: updated to contract v0.6 (selector, `pending.files`, document source).
- Tests: `parsing/tests/test_documents.py` (25 tests: the four document cases end to end, draft rows, wrong source
  name, quote/date not in the file, unreadable files, speed).

Left for Taha (in order):
1. **Live run done for the originals (11/11, see Last score).** Still to run: `python parsing/tools/live_check.py` and `--reworded`. Watch for: the model
   quoting too little in documents (dates in another sentence → we ask), and the ops meeting "snacks idea" or
   policy noise being taken as rules. Fix by prompt wording, not by the kit's sentences.
2. Review my 3 DECISIONS lines (10:30) and the status word list in `parse._NOT_IN_FORCE`.
3. Slice 2 leftovers: a table row naming an unknown product turns the whole batch into a question (8a, needs
   `pending.draft_ops`: slice 3); "one and a half thousand" etc. (slice 5).
4. Slice 3 onwards as in `docs/parser/review-slice-1.md` ("Left for later slices").
5. Not done on purpose: 8e (see DECISIONS 10:30).

## Done (since last update)
- `docs/parser/scoring.md`: where the parser wins and loses points.
- `docs/parser/io.md`: parser inputs and outputs, updated to contract v0.6.
- DECISIONS.md: one LLM table per message; quoted source sentence kept for highlighting; code decides the answer type.

## Last score
`Offline: 101/101 parser tests pass (76 before slice 2). Live (Iram, 2026-12-12 10:22, real key, gpt-6.2-astra): 11/11 right on ex-01..10 + ex-17 first turns (same checks as expected), median 5.9 s, p95 12.7 s, max 14.0 s. Reworded (Iram, 10:28): 42/44, median 6.2 s, max 19.3 s. The 2 misses are fixed offline (see parsing/tests/test_live_fixes.py): "odd weeks (1, 3, 5, ...)" read as only 1, 3, 5; and live_check.py read the JSON as cp1252 on Windows ("MÃ¼nchen"). ex-04 fix confirmed live (4/4); München needs UTF-8 mode on Windows, live_check now re-runs itself with -X utf8.`

Add / replace / remove / undo are handled (pulled forward from slice 4). Review findings and everything left for later: `docs/parser/review-slice-1.md`.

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

- **Shared (small, for whoever owns `shared/`): `rules.load_names()` opens `names.json` without `encoding="utf-8"`.**
  On Windows that turns the alias "münchen" into mojibake, so local runs there can miss "München". No effect in
  Docker (Linux, UTF-8). One-word fix in `shared/rules.py` line ~892.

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
