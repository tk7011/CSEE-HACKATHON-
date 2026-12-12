# Rules to plan: a chat that makes a purchase plan follow a planner's rules

Our entry to the Spherecast challenge "Can Your AI Manage a Supply Chain with All Its Rules?" (CSEE x OpenAI
Hackathon, Munich, December 2026). Team: Taha Khedhira (parser), Yassine Ben Jebara (solver), Iram (service, UI,
evaluation, bonus tracks).

A planner writes rules the way they would tell a colleague: *"Wiszelka moves factories, don't order from them in
weeks 4 to 6"*, *"45 days of cover for anything from Thailand"*, or attaches an email, a PDF policy, meeting notes or a
CSV. The system turns each rule into data, re-plans 13 weeks of purchases (30 products, 6 suppliers, 2 warehouses,
weeks 1–13 of 2027) and answers with exactly one of four things:

| Answer | When |
|---|---|
| **proposal** | It understood the rule and found a plan that obeys it. The plan changes only after the planner approves. |
| **question** | The rule can be read two ways that give different plans, or it clashes with an active rule (it names which one). |
| **data gap** | The rule needs a value that is missing or wrong in the data. It names the value and never guesses. |
| **decline** | The rule can't be supported, or no plan can follow it (it gives the reason with numbers). |

**Video (5 min):** _link to add_ · **Evaluation:** [`EVALUATION.md`](EVALUATION.md) · **Decisions:**
[`DECISIONS.md`](DECISIONS.md)

## Results

| Test | Setup | Result |
|---|---|---|
| **Our exam set**: 52 new cases, 86 turns, new rules, documents, data gaps, conflicts; never used for development | full system in Docker, `--cpus=4 --memory=6g`, real key (main 754e71f) | **86/86 turns right, 0 failed calls, 88 min** (limit 120); longest call 81 s (limit 300) |
| Same exam set, parser only | parser before → with the agents → after the last fixes | 70/86 → 79/86 → the failed cases 15/15 |
| **Organisers' 17 examples** + 3 rewordings each (132 turns) | parser only | 128/132; every question, data gap, decline and attachment turn right |
| Organisers' 17 examples | full system, 15 s per solve | 95.3%, every answer type right; points lost on cost only |
| Solver replay of the 17 examples | Docker, 10 s per solve | 30/30 plans valid, mean cost +0.59% above the reference |

Our exam set was written by our team, and its reference costs come from our own reference solve. The final test uses
new rules, so we expect lower there. Details, method and failures: [`EVALUATION.md`](EVALUATION.md).

## How it works

```mermaid
flowchart LR
    U[Chat UI] --> S[Service: 6 HTTP calls,<br/>time budgets, never crashes]
    S --> P[Parser]
    P --> P1[1 READ<br/>model fills a fixed form]
    P1 --> P2[2 CHECK<br/>code: quote, numbers, names]
    P2 --> P3[3 AGENTS<br/>weeks, groups, replace or add,<br/>numbers in words, file values]
    P3 --> P4[4 ANSWER<br/>proposal / question /<br/>data gap / decline]
    P4 -->|proposal| V[Solver: CP-SAT<br/>warm start + progressive repair]
    V --> C[Plan check:<br/>every rule + basics]
    C --> A[Planner approves → rule stored as JSON,<br/>change history with undo]
```

Three ideas hold it together:

- **Rules are data.** Every accepted rule is JSON of one of 11 types ([`CONTRACT.md`](CONTRACT.md)), validated, and
  applied by code written beforehand. No rule ever needs a code change, which the final test requires.
- **The model only reads; code decides.** The language model turns words into a form. Code checks every value
  against the planner's words and the data, and CP-SAT guarantees that the plan obeys every rule at the lowest cost
  it can find in time. An LLM can promise neither.
- **Never guess, never crash.** Missing data → data gap naming the value. A wrong plan costs more than an honest
  question, so we ask only when the input really lacks the answer. Every call has a deadline and a valid fallback
  answer, because one failed call costs the rest of a conversation.

### Parser (`parsing/`, Taha)

Full page: [`docs/parser/ARCHITECTURE.md`](docs/parser/ARCHITECTURE.md).

1. **Read.** The main model fills a strict form: one row per rule with its type, names as written, numbers as stated
   and the exact quote. Attachments (`.txt`, `.eml`, `.csv`, `.pdf`) are read into text first.
2. **Check.** Code checks that the quote is in the message or the file, every number is in the quote and every name
   is in the data. Anything wrong gets one repair round that names the row and the field.
3. **Agents.** Seven small model steps answer the hard questions, and code accepts an answer only if it can verify it:

   | Agent | Decides | Checked by |
   |---|---|---|
   | Row judge | which rows of an attached table are in force (drafts, cancelled) | its reason must appear in the row or the message |
   | Time agent | which weeks a rule covers ("15 February to 14 March" → weeks 7–10) | a second independent reading; both must agree |
   | Translator | a rule no type fits ("only from X" → a ban on the other suppliers) | derived numbers recomputed from our data |
   | Group agent | who is "outside the EU", what counts as "toiletries" | per supplier/product; a missing value → data gap |
   | Relation agent | replace the active rule or keep both | "replace" needs the planner's own words as evidence; else ask |
   | Number agent | numbers written in words | its words must be in the quote and agree with the main reading |
   | Document values | a file value that differs from our data | named as old and new value; used only if the planner asks |

4. **Answer.** Careful checks before proposing: missing or wrong data, impossible limits, clashes with active rules,
   two readings that give different plans. Approved changes form a history like git commits: "go back to before the
   Wiszelka closure" reverses the later changes and proposes the difference.

There is **no word matching** anywhere in the decision code and no rule written for one test sentence: the final
test rewords everything, so only general mechanisms count.

### Solver (`solver/`, Yassine)

Full page: [`docs/SOLVER.md`](docs/SOLVER.md).

- **CP-SAT model** (OR-Tools): integer order quantities linked to supplier minimums, lead times, inventory, sales and
  warehouse capacity; minimise purchasing, ordering, storage, shortage and penalty costs. Every rule is expanded into
  constraints through the shared contract (`shared.rules.rule_to_checks`).
- **Progressive repair.** It starts from the previous plan and first reopens only the affected orders, then related
  orders, then the full plan. On ex-16 (nine successive rule changes, 10 s per solve) the mean cost gap fell from
  15.90% (start from scratch) to 5.24%.
- **Targeted repair by rule type.** A new spending cap first resizes or delays orders; a higher forecast first
  replans the affected products and warehouses.
- **Capacity diagnosis.** "Keep 90 days of stock for every product" needs 111,575 units in Hamburg against 86,000 of
  space; the solver declines and offers a verified alternative (49 days) without changing the rule itself.
- **Every plan is verified** against all active rules and the basic constraints before it is shown.

### Service and UI (`service/`, `ui/`, Iram)

- Six HTTP calls from [`INTERFACE.md`](INTERFACE.md); `/health` answers from a cached basic plan in under a second.
- **Time budgets** inside the 5-minute limit: `parse()` 110 s, each solve 60 s in a killable worker process. A
  hanging, crashing or out-of-memory part still gives a valid answer.
- **A trial solve on every proposal** tells a clash with active rules (question naming them) from a rule that is
  impossible on its own (decline). A plan that fails our own check is never proposed.
- **Byte-exact `/reset`**, and the parser and solver behind switches (`PARSER=stub`, `SOLVER=stub`) as escape hatches.
- **Chat UI** at `http://localhost:8000/`: the four answer types colour-coded, Approve on the latest proposal,
  attachments, the plan grid with changes highlighted, cost deltas, active rules with their JSON, the change history
  with an Undo per change, and the source quote under each proposed rule.

### Bonus tracks

- **A, rules nobody wrote down** ([`bonus_work/track_a/FINDINGS.md`](bonus_work/track_a/FINDINGS.md)): two years of
  planner decisions (635 suggested lines) mined for habits with evidence for and against. Example: every Mekoralis
  line is a multiple of 500 (90 for, 0 against) → proposed as a rule; nothing is activated without approval.
- **B, from a news item to a rule** ([`bonus_work/track_b/README.md`](bonus_work/track_b/README.md)): decides which
  news items are a risk for this plan and why, drafts supplier inquiries (never sent), reads the replies and turns
  each constraint into a rule proposal the planner approves. UI tab "Supplier news".

## Run it

With Docker, exactly as the final test does (4 CPUs, 6 GB):

```bash
docker build -t team .
docker run -p 8000:8000 --cpus=4 --memory=6g -e OPENAI_API_KEY -e DB_PATH=/data/db.sqlite -e PORT=8000 \
  -v "$PWD/data:/data" team
```

Open **http://localhost:8000/** for the chat UI. `GET /health` returns 200 within about a second.

Without Docker (Python 3.10+):

One command (makes `.venv`, installs ortools and pypdf, reads `OPENAI_API_KEY` from `.env`, sets `PYTHONUTF8=1`,
starts the server on :8000):

```powershell
.\scripts\run_local.ps1                    # Windows PowerShell; options: -Solver stub -Parser stub -SolveSeconds 30 -Port 8001
```

```bash
scripts/run_local.sh                      # macOS/Linux/Git Bash; options as env vars: SOLVER=stub PARSER=stub SOLVE_TIME_LIMIT_S=30 PORT=8001
```

By hand:

```bash
pip install -r planner/requirements.txt -r service/requirements.txt
export OPENAI_API_KEY=sk-...          # never commit it; .env is git-ignored
python service/server.py              # :8000
```

Model names are set in one place, `service/llm.py` (`MODELS`), or with `OPENAI_MODEL` / `OPENAI_MODEL_FALLBACKS`.

## Test it

```bash
python eval/run_eval.py --start --set both      # 17 example cases + 51 reworded cases, logged in eval/score_log.jsonl
python tests/run_tests.py --url http://localhost:8000 --max-minutes 120   # the organisers' runner
python eval/freeze_check.py                     # fresh clone → docker build → final-test run → /health → tests
```

Checks without a server or a model: `shared/tools/validate_fixtures.py`, `shared/tools/validate_conversations.py`,
`shared/tools/check_validate_rule.py`, `eval/test_service_guards.py`, `eval/test_llm_client.py`.

## Where each deliverable is

| Deliverable | Where |
|---|---|
| Dockerfile (repo root) | `Dockerfile` |
| Chat UI | `ui/index.html`, served at `GET /` |
| Presentation (video, 5 min) | _link to add_; script in `docs/VIDEO_SCRIPT.md` |
| Our own evaluation | `EVALUATION.md`; runs logged in `eval/scores.md` and `eval/score_log.jsonl` |
| Decision log | `DECISIONS.md` |
| Architecture pages | `docs/parser/ARCHITECTURE.md`, `docs/SOLVER.md`, `docs/CODE_WALKTHROUGH.md` |
| Bonus tracks A and B | `bonus_work/track_a/FINDINGS.md`, `bonus_work/track_b/README.md` |

## Where the code is

| Part | Where |
|---|---|
| Service: the six calls, state, time budgets | `service/server.py` (+ `solve_worker.py`, `basic_plan.py`, `llm.py`) |
| Rule understanding (LLM) | `parsing/` (switch: `PARSER=real` default, `PARSER=stub`, see `service/parser_loader.py`) |
| Planning (CP-SAT) | `solver/` (switch: `SOLVER=real` default, `SOLVER=stub`, fallback after a failed solve: `service/solver_loader.py`) |
| Rules → CP-SAT constraints | `solver/`, `planner/` |
| Rule contract: JSON format, validation, schemas, fixtures | `CONTRACT.md`, `shared/` |
| Every rule type in plain language | `docs/RULE_MANUAL.md` |
| Team workflow and roles | `AGENTS.md`, `docs/WORKFLOW.md`, `docs/SOLVER.md`, `docs/PARSER.md`, `docs/SERVICE.md`, `status/` |
| Code-freeze checklist | `docs/FREEZE_CHECKLIST.md` |
