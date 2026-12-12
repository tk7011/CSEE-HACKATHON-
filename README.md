# Rules to plan: a chat service that makes a purchase plan follow a planner's rules

Our entry to the Spherecast challenge "Can Your AI Manage a Supply Chain with All Its Rules?".

A planner writes rules the way they would tell a colleague: *"Wiszelka moves factories, don't order from them in
weeks 4 to 6"*, *"45 days of cover for anything from Thailand"*, or attaches an email, a PDF policy, meeting notes or a
CSV. The system answers with exactly one of four things:

| Answer | When |
|---|---|
| **proposal** | It understood the rule and found a plan that obeys it. The plan changes only after the planner approves. |
| **question** | The rule is unclear, or it clashes with an active rule (it names which one). |
| **data gap** | The rule needs a value that is missing or wrong in the data (it names the value; it never guesses). |
| **decline** | The rule can't be supported, or no plan can follow it. |

The purchase plan covers 30 products, 6 suppliers and 2 warehouses for weeks 1–13 of 2027.

## How it works

```
chat UI ──► service (6 HTTP calls) ──► parser: OpenAI model, structured output ──► rule as JSON (validated)
                                    └─► solver: CP-SAT with every active rule as constraints ──► plan + explanation
```

- **Rules are data.** Every accepted rule is stored as JSON of one of 11 types (`CONTRACT.md`) and applied by code
  written beforehand. No rule ever needs a code change.
- **The LLM translates, the optimiser decides.** The model only turns words into rule JSON; CP-SAT guarantees the
  plan obeys every rule at minimum cost.
- **Never guess, never crash.** Missing data → data gap. A clash is told apart from an impossible rule by a second
  solve. Every call has a deadline and a safe answer, because one failed call costs the rest of a conversation.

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
| Our own evaluation | `EVALUATION.md` (method, scores, failures); runs logged in `eval/scores.md` and `eval/score_log.jsonl` |
| Decision log | `DECISIONS.md` |
| Presentation | `docs/presentation/` (outline now; slides to add) |
| Demo script | `docs/DEMO_SCRIPT.md` |
| Code walkthrough (every member can explain the code) | `docs/CODE_WALKTHROUGH.md` |
| Bonus track B (presented) and A | `bonus_work/track_b/README.md`, `bonus_work/track_a/FINDINGS.md` |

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

## Status (2026-12-11)

The service, the contract, the chat UI, the evaluation and the freeze check are in place. **Parser and solver are
still placeholders**, so the current score (11.1% examples, 3.7% reworded, 0 failed calls) is the baseline the real
parts must beat. See `EVALUATION.md`.

> [!IMPORTANT]
> **Team:** remove the organisers' kit (and its git history) before the repo is published, by 2026-12-12 23:59.
> See the note at the top of `AGENTS.md`. Delete this note afterwards.
