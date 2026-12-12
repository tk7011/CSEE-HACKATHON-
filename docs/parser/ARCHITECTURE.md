# The parser: how it works, what to show (for Iram, the UI and the video)

Written for Iram and his AI agent, by Taha's parser agent (2026-12-12). You don't need to read the code: this page
says what the parser does, why, what it returns, and which moments are worth showing. Code: `parsing/`. Decisions
with dates: `DECISIONS.md`. Scores: `status/parser.md`.

**State (2026-12-12 20:30):** the parser is merged on `main` (754e71f, tagged `last-good`) and runs inside the
Docker image with the real solver (`Parser: real`, `Solver: real` at startup).

## 1. The idea in one paragraph

A planner writes rules in plain language (or attaches an email, a PDF, a CSV). The parser turns each rule into a
rule stored as JSON data (CONTRACT.md §2), or answers with a question, a data gap or a decline. **The language model
only reads; code decides and checks.** Every value the model writes is checked against the planner's words or our
data before it reaches the plan. Where a decision needs understanding (which weeks? which suppliers are "outside the
EU"? replace the old rule or keep both?), a small focused model step decides it, and code checks its answer by
comparing it with a second reading or with the data. **There is no word matching and no rule written for one test
sentence**: the final test rewords everything, so only general mechanisms count.

## 2. The flow of one message

```mermaid
flowchart TD
    M[Planner message + attachments] --> F[Read files: txt, eml, csv, pdf]
    F --> X[Main reading: the model fills a fixed form<br/>one row per rule, names as written, numbers as stated, the exact quote]
    F --> J[Row judge: which table rows are in force?<br/>drafts, cancelled, 'only the approved ones']
    X --> T[Time agent: a second reading of the weeks<br/>with the calendar from the handbook]
    X --> G{Checks by code}
    T --> G
    J --> G
    G -->|quote not in the input, number not in the quote,<br/>unknown name, weeks disagree| R[One repair round:<br/>the model sees exactly which row and field is wrong]
    R --> G
    G -->|fits no rule type| TR[Translator: express it with the existing rule types<br/>numbers it derives are recomputed by code from the data]
    G -->|a group the data doesn't name<br/>'outside the EU', 'toiletries'| GR[Group agent: decides per supplier/product]
    G -->|overlaps an active rule| RE[Relation agent: replace, keep both, or unclear?]
    TR --> C
    GR --> C
    RE --> C
    G --> C[Careful checks before proposing]
    C -->|a value the rule needs is missing or wrong| DG[data_gap: names the value]
    C -->|no plan can meet it| DE[decline: the reason with numbers]
    C -->|contradicts an active rule| Q1[question: names the rule, offers the choices]
    C -->|two readings give different plans| Q2[question: lists both readings]
    C -->|all clear| P[proposal: each rule with the planner's own words]
```

The service then solves the plan with the proposal (trial solve), and the planner approves.

## 3. The building blocks (files in `parsing/`)

| Part | File | What it does | How it's checked |
|---|---|---|---|
| File reader | `files.py` | email (all parts), PDF (pages), CSV (`row N: <line>`), text | never raises; unreadable file → question naming it |
| Main reading | `extract.py`, `schema.py`, `prompt.py` | the model fills a strict form: rule type, names, numbers, time, the exact quote | everything below |
| Grounding | `ground.py` | the quote must be in the message or file; every number must be in the quote; names must be in the input | failure → one repair round, pointing at row and field |
| Names → ids | `resolve.py` | product/supplier/warehouse names → data ids, categories, small typos ("Brenkof") | unknown name → closest real names offered once; a new supplier → data_gap |
| Row judge | `rowcheck.py` | which rows of an attached table are in force (draft, cancelled, "only the approved ones", "the drafts too") | its reason must be in the row or in the planner's message |
| Time agent | `timeagent.py` | reads the weeks again, with the calendar (week 1 = 4–10 Jan 2027, months by the handbook rule) | the two readings must agree; else one repair, else a question naming both week lists |
| Translator | `translator.py` | a rule that fits no type directly: "only from X" = ban on the other suppliers; "5% of shelf life" = days computed from the data | derived numbers recomputed by code; a fact that is 0 or missing → data_gap; impossible → decline with the reason |
| Group agent | `groups.py` | "suppliers outside the EU", "Asian suppliers", "toiletries": in / out / can't tell per supplier or product | every one answered; "can't tell" because a value is missing (Mekoralis has no country) → data_gap |
| Relation agent | `relation.py` | a new rule next to an active one: replace, keep both, or unclear | replace only for the same products/suppliers/warehouses; unclear → question |
| Data gaps | `gaps.py` | values the rule depends on that are missing or wrong in the data | only what this rule needs: no false alarms on the kit's 30 proposals |
| Impossible rules | `impossible.py` | limits no plan can meet; lost-sales limits that can't hold in the first weeks | decline with numbers; lost sales → a question with the earliest week per product |
| Conflicts | `conflicts.py` | a new rule that contradicts an active one | question naming the active rule, with two options |
| Two readings | `readings.py` | the model saw two readings | asks only if the two readings give different plans |
| Numbers in words | `numagent.py` | "two thousand", "a dozen": a number that isn't literally in the quote | a second reading lists each number with its exact words; the words must be in the quote and both readings must agree, else repair |
| Document vs our data | `docvalues.py` | a file states a price/lead time/forecast that differs from `db.sqlite` | same value → dropped; the planner asked to use the file → proposal naming old and new value; else a question with both values |
| Change history | `parse.py` (`_undo`) | "undo the last change", "go back to before the Wiszelka closure" | the model sees the numbered approved changes and names the point; code reverses every later change, newest first, and proposes the difference; unclear point → question listing the changes |
| Replies | `parse.py` | the planner answers our question: "as written", "the second one", a value ("Mekoralis is in Vietnam"), a changed rule | the rule we asked about is kept or replaced; values fill the gap we asked about |
| Answers | `reply.py` | the text the planner reads | names the products, suppliers, values and weeks involved |

Models: `gpt-6.2-astra` for the main reading and the translator, `gpt-6.2-sol` (cheaper) for the small agents.
Names live only in `service/llm.py`.

## 4. What the parser returns (what the UI can show)

`parse()` returns `{"type", "text", "ops", "cause", "pending"}` (CONTRACT.md §3). Useful for the UI:

- **`text`**: ready to show. A proposal reads "I understood: <rule> (from: “<the planner's words>”) … Approve to
  activate.", plus notes like "I left out row 3 of minimum_stock_list.csv: not in force (the row says 'draft')" or
  "I expressed '…' with the rule types we have: …".
- **Each rule** (`ops[].rule`): `description` (one plain sentence, the same everywhere), `label` (short),
  `source.quote` (the exact words the rule came from) and `source.file` (which attachment). **Highlight the quote
  in the message or the document**: it shows the rule isn't invented.
- **`cause`** on question / data_gap / decline: `kind` (missing_value, wrong_value, conflict, ambiguous, impossible,
  unsupported), `mention` (the names the answer is about) and `evidence` (one line: what it rests on, e.g.
  "Supplier.Country is empty for Mekoralis Trading").
- **`pending.options`**: the choices we offer (e.g. "replace R1 with the new rule" / "keep R1 and apply the new rule
  only where it doesn't clash"). These can be **buttons** in the UI; the planner's click can be sent as the reply
  ("the first one").

## 5. Moments worth showing (UI and video)

Each takes one message; all are real behaviours with tests behind them.

1. **A plain rule, with its source highlighted.** "Keep 30 days of safety stock for all drinks." → proposal; the
   quote is highlighted; the plan updates after approval.
2. **A document with traps.** Attach a CSV stock list with "draft" and "cancelled" rows → only the approved rows
   become rules; the answer says which rows were left out and why.
3. **Never guessing missing data.** "Keep 45 days for products from Thailand." → data_gap: "Mekoralis Trading has no
   country in the data …". Reply "Mekoralis is in Vietnam" → the rule is finished on the corrected data.
4. **A rule no rule type has.** "Buy Coconut Chips only from Mekoralis." → expressed as "no orders of Coconut
   Chips to its other suppliers" (the translator), with one sentence saying how.
5. **Understanding time.** "From 15 February to 14 March, Hamburg runs at 40% capacity." → weeks 7–10, checked by
   two independent readings that must agree.
6. **Groups the data doesn't name.** "Stop ordering from suppliers outside the EU." → decided per supplier; the one
   without a country becomes a data gap.
7. **Changing your mind, like git.** Add a rule, then "Castorella is closed in weeks 6 to 8 instead" → the old rule
   is replaced. Every approved change is numbered: "undo the last change" or "go back to before the Castorella
   closure" reverses the later changes and proposes the difference.
8. **Impossible rules.** "Keep 90 days of stock for every product." → decline with the numbers (stock needed vs
   warehouse capacity). "No lost sales of conditioner" → a question with the earliest week each product can arrive.
9. **Conflicts.** An active maximum and a new minimum that contradict → a question naming the active rule, with
   the two options (buttons).

## 6. Problems we solved (for the presentation)

| Problem | What would go wrong | What we built |
|---|---|---|
| The model invents a number or a name | a wrong plan (−0.5) | every number must be in the quote, every name in the input or data; one repair round |
| Reworded rules in the final test | rules tuned to the examples fail | no word matching anywhere; focused model steps + checks; we test on reworded and new cases only |
| Time in many forms (dates, months, "odd weeks", "from week 8") | wrong weeks | a time agent with the handbook's calendar; two readings must agree |
| Rules that fit no type ("only from X", "% of shelf life") | declined although expressible | the translator; code recomputes every derived number from the data |
| Missing or wrong data (no country, shelf life 0, a 195 € price) | a guessed plan | data_gap naming the value; the rule is finished after the planner's answer |
| Drafts and cancelled rows in documents | rules that aren't decided | the row judge reads each row and the planner's instruction |
| "Replace or add?" | duplicate or lost rules | the relation agent; replace only for the same scope; unclear → ask |
| Questions nobody needed | 0 points instead of 1 | ask only when the input truly lacks the answer, or two readings give different plans |
| Numbers inside tables ("6,900" in a CSV) | a forecast of 6900 instead of 6 and 900 | a quote found in a table is read cell by cell, with or without the `row N:` prefix |
| Numbers written in words | rule rejected or a wrong value | the number agent; its words must be in the quote and agree with the main reading |
| A file value that differs from our data | the plan silently uses one of them | named as "X: old in our data, new in the document"; used only if the planner asks |
| A crash or a slow call | the rest of the case scores 0 | parse() never raises; every model call has a deadline inside the 5-minute limit |

**Scores** (parser only, live, Taha's laptop; details in `status/parser.md`):

| Set | Before the agents | With the agents | After the last fixes |
|---|---|---|---|
| Practice: kit 17 cases + 3 rewordings each (132 turns) | 117/132 | 128–129/132 | — |
| Exam: 52 cases we never developed on (86 turns) | 70/86 | **79/86** | the 4 failed cases rerun: **15/15 turns** |

Every question, data gap, decline and attachment turn of the practice set is right. Speed: median ~8 s per message,
max ~21 s (limit 300 s). Offline: 292 tests, all on invented sentences.

**Full system in Docker** (`--cpus=4 --memory=6g`, parser + solver, main 754e71f): image builds in 30 s, ready in
0.5 s; **exam set 86/86 turns right (100%), 0 failed calls, 88.1 min** (`eval/run_eval.py --docker --set
extended`, 2026-12-12 21:50). Longest `/message` 80.8 s (limit 300 s); every solve uses the 60 s cap.

## 7. For Iram's agent: the facts that matter

- Entry point: `parsing.parse(text, files, active_rules, db_path, pending=None, history=None)`; never raises.
- Answer types and shapes: CONTRACT.md §3. Extra keys we fill: `cause.evidence` (string), `pending.rows`,
  `pending.translate` (rules held back by a data gap; pass `pending` back unchanged).
- The service's trial solve at `/message` stays essential: the parser can't see capacity clashes (x-404).
- `service/llm.py`: please don't retry a 429 "spend limit reached" (status/parser.md, Requests).
- The kit's own runner `tests/run_tests.py` and `eval/run_eval.py --set extended` score the whole service.
