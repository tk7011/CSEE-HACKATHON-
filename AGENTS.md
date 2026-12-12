# AGENTS.md: shared rules for every AI agent on this team

Every agent (Claude Code, Codex, Cursor, Gemini CLI, ChatGPT, …) working in this repo follows these rules.
Read this whole file before doing anything.

> [!NOTE]
> **The organisers' kit stays in this repo, and the repo stays private** (Iram, 2026-12-12; DECISIONS.md).
> The challenge documents neither ask us to remove the kit nor forbid keeping it, and a private repo is allowed
> (KIT_README "What You Hand In": give read access to the account the organisers name). The kit has no licence,
> so **do not make this repo public while the kit is in it or in its history.** If we ever want to publish it,
> `/mnt/project-files/kit-removal/` in the Claude project holds a patch that makes our code run with the kit
> outside git (our own checker, `shared/plancheck.py`, proven to grade like `tests/checker.py`), and the history
> still needs cleaning.

## Project

- **What:** Spherecast challenge "Can Your AI Manage a Supply Chain with All Its Rules?". A chat service that turns a
  planner's plain-language rules into constraints on a purchase plan (30 products, 6 suppliers, 2 warehouses,
  weeks 1–13 of 2027). Each new rule is parsed, stored **as data**, the plan is re-solved with CP-SAT and returned.
- **Fixed interface** (`INTERFACE.md` is the source of truth, this is a summary):
  - `Dockerfile` at the repo root; runs with 4 CPUs and 6 GB of memory; only OpenAI models, through their key.
  - Calls: `/health`, `/reset`, `/message`, `/approve`, `/plan`, `/rules`.
  - `/message` answers with exactly one of: `proposal`, `question`, `data_gap`, `decline`.
  - 5 minutes per call, 120 minutes for the whole test. **One failed call zeroes the rest of that case.**
- **Scoring:** `tests/checker.py` checks the basic constraints, every active rule and the total cost against a reference.
  It never compares plans line by line. The final test has ~2× the 17 example cases, with different rules worded
  differently. So: generalise, never fit the wording of the examples.
- **Traps:** the data has unlisted errors and gaps (a rule that depends on them → `data_gap`, never guess); level 3
  cases attach `.eml`, `.pdf`, `.txt`, `.csv`; the README's definitions (days of stock, when an order counts, safety and
  maximum stock, months by week number) are exactly what the checker uses; no code changes during the test.
- **Hand-in:** repo link with the Dockerfile at the root, a simple chat UI, our own evaluation, a decision log
  (`DECISIONS.md`) and the presentation.
- **Bonus tracks** (judged in the demo): A = mine the 2-year suggestion log for unwritten rules, with evidence, and ask
  the planner to approve them. B = spot risky news items, draft supplier inquiries, propose rules from the replies.

## Team and roles

| Role | Owns | Person |
|---|---|---|
| **Solver** | rule types → CP-SAT constraints, solve time | Yassine |
| **Parser** | message + attachments → rule JSON or one of the four answers; conflicts; data gaps | Taha |
| **Service** | HTTP service (`service/server.py`, from the kit skeleton), state, Dockerfile, chat UI, evaluation, README, decision log, presentation, bonus A | _fill in_ |

## Start of every session (mandatory)

1. Run `git pull --rebase`.
2. Read `CONTRACT.md`, the last 20 lines of `DECISIONS.md` and every file in `status/`.
   (Claude Code loads these automatically through the SessionStart hook in `.claude/settings.json`.)
3. Find out which person and role you serve. If unclear, ask.
4. Read `INTERFACE.md` and the definitions in `KIT_README.md` before touching anything they define, and your role's
   doc: `docs/SOLVER.md`, `docs/PARSER.md` or `docs/SERVICE.md`. Solver and parser: also `docs/RULE_MANUAL.md` (what
   each rule type means and when to ask or decline).

## Ownership: never edit files you don't own

| Path                                                                                                                                  | Owner                                                  |
| ------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------ |
| `solver/**`, `planner/**` (the kit allows changing the planner), `docs/SOLVER.md`, `status/solver.md`                                 | Solver's agent                                         |
| `parsing/**`, `docs/PARSER.md`, `status/parser.md`                                                                                    | Parser's agent                                         |
| `service/**`, `ui/**`, `eval/**`, `Dockerfile`, `.dockerignore`, `README.md`, `bonus_work/**`, `docs/SERVICE.md`, `status/service.md` | Service's agent                                        |
| `shared/**` (`rules.py` helpers + rule validation, fixtures, tools), `CONTRACT.md`                                                    | **shared**: change only via the contract process below |
| `KIT_README.md`, `INTERFACE.md`, `challenge.pdf`, `data/`, `examples/`, `tests/`, `bonus/`, `service_skeleton/`                       | the organisers' kit: **read only, never edit**         |
| `docs/**` (others), `DECISIONS.md`                                                                                                    | anyone, append-only for DECISIONS                      |

If you need something from another role, write it under **Requests** in _your own_ status file and tell your human.
Don't touch their code.

## Contract process (changing `shared/` or `CONTRACT.md`)

1. Write the proposal under **Contract change proposal** in your status file: what, why, and the exact new shape.
2. The affected people agree (chat or in person).
3. One agent makes the change, bumps the version at the top of `CONTRACT.md`, and appends a line to `DECISIONS.md`.
4. The change keeps every part running (stubs included) in the same commit.

## Build and test

```bash
pip install -r planner/requirements.txt                 # once, in a .venv (Python 3.10+)
python service/server.py                                 # our service on :8000 (≈1 min for the basic plan)
python tests/run_tests.py --url http://localhost:8000    # the 17 example cases → score, writes report.json
python tests/run_tests.py --only ex-01,ex-05             # quick check on some cases
python tests/run_tests.py --cases eval/reworded          # our reworded cases (see eval/README.md)
python tests/run_tests.py --max-minutes 120              # with the final test's overall time limit
python shared/tools/validate_fixtures.py                 # contract: fixtures give the checks of all 17 cases
python shared/tools/validate_conversations.py            # contract: conversations + rewordings vs the schemas
python eval/test_service_guards.py                       # service: hangs/crashes still give valid answers
docker build -t team . && docker run -p 8000:8000 --cpus=4 --memory=6g -e OPENAI_API_KEY team   # the real limits
```

- **Score or it didn't happen.** Never claim "better" without numbers before and after: cases passed out of 17,
  and which ones changed. Paste the summary into your status file.
- **Test in the real limits.** Solve and parse times count inside Docker with 4 CPUs, not on a fast laptop.
  Any call near the 5-minute limit is a bug: a timeout zeroes the rest of the case. Budgets in the service:
  `/message` 270 s, `parse()` 110 s, `solve()` ≤ 120 s (target ≤ 60 s, since one message can need two solves).
- **Reworded cases.** The final test rewords everything. Keep a set of reworded example cases and track them
  separately from the originals; a change that only helps the original wording is not an improvement.
- The service must start and `/health` must answer before every push to `main`.

## Git

- Work on branches: `solver/<topic>`, `parser/<topic>`, `service/<topic>`. Merge into `main` only when the service
  starts, the tests run and the score didn't drop.
- Small commits with a prefix: `solver:`, `parser:`, `service:`, `shared:`, `eval:`, `docs:`, `status:`.
- The tag `last-good` always points at the best submittable version: `git tag -f last-good && git push -f origin last-good`.

## Code rules

- **Rules are data.** Every rule the service accepts is stored as JSON that passes `shared/rules.py` `validate_rule()` (CONTRACT.md section 2) and applied
  by code written beforehand. No rule may need a code change.
- **Never guess missing data.** A rule that depends on a missing or wrong value returns `data_gap`, naming the value.
- **Never crash a call.** Every endpoint catches its own errors and still returns a valid answer type.
  A failed call costs the rest of the case; a `question` or `decline` costs at most that rule.
- Use the README's definitions literally (days of stock, order timing, safety/maximum stock, month by week number).
  Put them in one place in code, with the README sentence quoted in a comment.
- Secrets: the OpenAI key comes from an environment variable. Never commit it; `.env` is git-ignored.
- Keep code readable: short functions, explain the CP-SAT modelling and the prompts in comments.

## Status file

Update your status file at the end of **every** task (format in `status/TEMPLATE.md`). Your human and the other
agents read it to know where you stand. Keep it short, current-state only. History lives in git.

## Process (superpowers)

If your tool supports it, install **obra/superpowers** and follow it: brainstorm → plan → implement → verify.
For this repo, "verify" means: service starts + example cases run + score before/after.

## Don't

- Refactor another role's module.
- Edit the organisers' kit files (see the ownership table).
- Add heavy dependencies without a line in `DECISIONS.md` (the image must build and start fast).
- Change the evaluation set (cases, rewordings) silently: scores must stay comparable. Note any change in `DECISIONS.md`.
