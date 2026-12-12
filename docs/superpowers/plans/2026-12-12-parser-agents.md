# Parser: agents instead of word matching (plan for Taha's review, 2026-12-12 17:00)

**Why:** exam 70/86. Most misses were not the model misunderstanding but our form or our word patterns not letting it
say what it understood ("outside the EU", "only from X", "5% of shelf life", "odd weeks 1 to 11", "weeks 2").
Taha's principle (DECISIONS): no word matching, no table or rule type added per failing test. A focused model
step decides; code checks what can be checked (against the data, or a second independent reading).

**Order** (most points first; each step: offline tests on invented sentences → Taha's live run):

| # | Step | Exam turns it addresses | Effort |
|---|---|---|---|
| 0 | Merge `parser/slice-1` into `main` (waits for Taha's OK) | team can test Docker | 10 min |
| 1 | Time agent | all time misses so far; removes the time word patterns | 1 h |
| 2 | Translator agent | x-210, x-311 ×2, x-401 t1, x-402 ×2 | 1 h |
| 3 | Group agent | x-403 ×2 (+ "all coconut products", "toiletries") | 45 min |
| 4 | Small fixes 2, 3, 4, 7 | x-401 t2, x-407 t2, x-304, x-503 | 30 min |
| 5 | Questions name the choice in plain words | x-406 | 15 min |
| 6 | x-310 (after Taha's `--show` run) | x-310 | ? |
| 7 | Remaining word patterns → model decisions | none measured; risk on the final test | 45 min |

Stop building at ~21:30, whatever is done; then practice + exam, Docker with the team, hand-in.

---

## 1. Time agent (`parsing/timeagent.py`)

**Today:** the main reading fills many time fields (`before_week`, `until_week`, `every_n_weeks` …), and code checks
them with word patterns (range words, "odd", "…", every week number in the quote).

**New:**
- The main reading keeps only `when = {mode: all | during | only_in, weeks: [..] | null}` (only_in = the weeks named
  are the allowed ones; code takes the other weeks). The old fields stay readable for a while, not asked for.
- **Time agent, one call per message** (gpt-6.2-sol), after the extraction, for all rows at once. Input: each row's
  quote and its sentence; the **calendar written by code** from the README and `rules.py`: week 1 … 13 with their
  dates, which weeks belong to which month (the README month rule), what counts as a week of an order. Output per
  row: `weeks` (the weeks the planner names, or null = no time restriction) and one sentence why.
- **Check by agreement, not words:** main reading's weeks == time agent's weeks → accepted. Different → one repair
  round showing both lists and the agent's reason. Still different → question naming both week lists in plain words
  ("weeks 7–10 or weeks 7–11?").
- Data-change rows use the same weeks (no separate week field).
- **Removed:** the word patterns in `continue_rhythm`, the week checks in `ground.py` (`_week_missing`, range words,
  the week part of `change_problems`), date/month quote checks.
- **Fallback:** the agent call fails → the main reading alone (as today, minus the word checks).

Tests (fake model): agreement → proposal; disagreement → repair; persistent disagreement → question with both lists;
"from mid-February until week 10", "every other week starting in week 2", "January" (month rule), a date range in a
data change; agent failure → main reading.

## 2. Translator agent (`parsing/translator.py`)

**Today:** a rule that fits no type directly → "unsupported" → decline.

**New:** a row marked unsupported (or a type whose required values the model couldn't fill) goes to one focused call
(gpt-6.2-astra). Input: the sentence; the **building blocks** (the 11 rule types with what each can express, from
`docs/RULE_MANUAL.md`); the data facts it may need, written by code: each product with its category, shelf life and
suppliers (with price, lead time, min order), suppliers with country and order cost, retailers with their warehouse.
Output: either rows in the normal extraction form plus "how" (one sentence), or `cannot` + the reason.
- **Derived numbers** ("5% of shelf life" → 54 days) come with their source: `{field, factor, fact: shelf_life of
  Dish Soap}`. Code recomputes every derived number from the data; mismatch → repair; a fact that is 0 or missing
  (Kitchen Roll's shelf life) → **data_gap** naming it. Different facts per product → one rule per group, by code.
- Everything else is checked as today (quote, names, numbers in the quote, validation, gaps).
- `cannot` → decline with the agent's reason (x-409 "30% must come from Brenkhof" stays a decline).

Tests: "only from X" (ban on the product's other suppliers, found by the agent from the facts, checked by code);
a share of shelf life incl. a 0 shelf life → data_gap; a truly inexpressible rule → decline; a derived number that
doesn't match the data → repair.

## 3. Group agent (`parsing/groups.py`)

**Today:** a group the data doesn't name ("outside the EU") is rejected because its countries aren't in the message.

**New:** the form gets one selector key `group: {of: suppliers | products, said: "outside the EU"}`. One call
(gpt-6.2-sol) gets the phrase and every supplier (with country) or every product (with category); answers for each:
in / out / can't tell + reason. Code checks: every one answered; "can't tell" because a data value is missing or wrong
→ **data_gap** naming it (Mekoralis has no country). The result becomes `supplier_names` / `product_names` in the
selector; the phrase is kept in `source.evidence.note` so a later data fix re-runs the agent (no table, no stored
country list).

Tests: "suppliers outside the EU" with one country missing → data_gap; after the fix → the rule incl. that supplier;
"African suppliers" (none) → question "no supplier in the data is in Africa"; "all coconut products".

## 4. Small fixes (from the exam list)
- **2:** a value in a reply without supplier/product takes them from the gap we asked about (`pending.missing`), only
  when that names one item.
- **3:** the asked-about rule is kept only when the reply gives a missing value; a changed rule replaces it.
- **4:** a list of all warehouses / suppliers / products is stored as "all" (null).
- **7:** data changes get a `retailer` field; code knows each retailer's warehouse.

## 5. Questions name the choice in plain words
The two-readings question describes each reading's weeks as a phrase made by code from the week list ("every other
week starting in week 1 (weeks 1, 3, 5, …)"), and names products/suppliers/values concretely. No keyword stuffing.

## 6. x-310
Taha runs `python parsing/tools/live_check.py --set extended --turns all --cases x-310 --show`; I fix the cause.

## 7. Remaining word patterns → model decisions
| Pattern today | Replaced by |
|---|---|
| change / instead / also / either decide replace vs add | the main reading's `action` + a small check call when a new rule overlaps an active one: "replace R1, add next to it, or unclear?" |
| "as I wrote it" pattern | the model's `reply.kind` only |
| "all / every" picks all matching products | the group agent |
| status-word list when the row judge fails | retry the judge once, then ask (no word list) |
| "a number or a name" triggers a second look (A1) | the main reading's `intent`; a second look only if the row judge or translator finds a rule |

## Checks at the end
Offline suite green; practice (kit + rewordings) and exam (extended) live on Taha's laptop; a fresh reviewer agent;
`status/parser.md` and `DECISIONS.md` updated.
