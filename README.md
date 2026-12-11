# CSEE Hackathon: Spherecast supply-chain rules

A chat service that turns a planner's plain-language rules into constraints on a CP-SAT purchase plan.

> [!IMPORTANT]
> **Remove the organisers' kit before publishing our work (deadline: 2026-12-12 23:59).** It is here only for
> building and testing. Details and the list of files: the note at the top of `AGENTS.md`.

## Run

```bash
pip install -r planner/requirements.txt
python service/server.py                                   # listens on :8000
python tests/run_tests.py --url http://localhost:8000      # scores the 17 example cases
```

Docker, with the final test's limits: `docker build -t team . && docker run -p 8000:8000 --cpus=4 --memory=6g -e OPENAI_API_KEY team`

Checks that need no server and no LLM (run them before every push that touches `shared/`, `service/` or `CONTRACT.md`):

```bash
python shared/tools/validate_fixtures.py        # fixture rules give exactly the checks of all 17 example cases
python shared/tools/validate_conversations.py   # conversation fixtures + 99 rewordings against the JSON Schemas
python shared/tools/check_validate_rule.py      # validate_rule rejects the rules the review found dangerous
python eval/test_service_guards.py              # a hanging or crashing parse/solve still gives a valid answer
python eval/smoke_test.py --url http://localhost:8000 --db data/db.sqlite   # odd input, byte-exact /reset
```

## Where we are (2026-12-11, end of day 1)

- **Contract v0.5 is on `main`** (`CONTRACT.md`, `shared/`, `docs/RULE_MANUAL.md`): 11 rule types covering every check
  type the kit's checker knows, JSON Schemas for the parser's output, 22 conversation fixtures and 99 rewordings.
  An independent review (`docs/contract-review.md`) found bugs that v0.5 fixed.
- **The service is hardened** (`service/`): `/health` answers in under 1 s from a cached basic plan, every `/message`
  finishes within 270 s, the solver runs in a process that can be killed, and `/reset` restores the data byte for byte.
- **Parser and solver are still stubs** (`parsing/parse.py`, `solver/solve.py`): score 11.1% (stubs), 0 failed calls.
- **Bonus A is built** (`bonus_work/track_a/`): 4 unwritten rules found in the suggestion log, 2 proposed for weeks 1-13,
  approved or rejected in the chat UI's "Found in the log" tab. Findings: `bonus_work/track_a/FINDINGS.md`.
- **Next:** real parser (Taha) and solver, reworded-case runs, bonus B, presentation.

## Where things are

| What | Where |
|---|---|
| Rules for humans and AI agents (read first) | `AGENTS.md` |
| Interfaces between the parts (rule JSON, `parse`, `solve`) | `CONTRACT.md` (v0.5), `shared/` (helpers, JSON Schemas, fixtures, rewordings, tools) |
| Every rule type in plain language, with when to ask or decline (also for the parser prompt) | `docs/RULE_MANUAL.md` |
| Bonus A: rules found in the suggestion log (miner, tests, findings for the demo) | `bonus_work/track_a/` (`FINDINGS.md`) |
| Independent review of the contract (blind rules, red-team findings) | `docs/contract-review.md` |
| How the team and its agents work together | `docs/WORKFLOW.md`, role docs `docs/SOLVER.md`, `docs/PARSER.md`, `docs/SERVICE.md` |
| Service (the six calls) | `service/server.py` (+ `solve_worker.py`, `basic_plan.py`, `cache/`) |
| Rule understanding (LLM) | `parsing/` |
| Rules → constraints | `solver/`, `planner/` |
| Our own evaluation | `eval/` (`README.md`, score history in `scores.md`, service tests) |
| Decision log | `DECISIONS.md` |
| Who's doing what | `status/` |
| Chat UI for the demo | `ui/` (in progress), served by the service |
| Presentation | _to add_ |
| The organisers' kit README (data model, definitions) | `KIT_README.md` |
