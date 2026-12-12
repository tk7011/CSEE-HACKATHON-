# Evaluation

What we tested, how, the scores over time, where the system fails and why. This is one of the hand-in deliverables
(the brief asks for "our own evaluation"). Scores are updated by `eval/run_eval.py`; the raw log is
`eval/score_log.jsonl`, the readable history `eval/scores.md`.

> [!NOTE]
> **Status 2026-12-11:** parser and solver are still stubs, so the scores below are the baseline that the real parts
> must beat. Sections marked _TODO_ are filled once the real parser and solver land.

## 1. What the final test measures (and so what we measure)

From `KIT_README.md` "Tests and Scoring" and `tests/scoring.json`:

- Each turn of a case scores up to 1 point. A proposal earns 70% for obeying every active rule (checked by
  `tests/checker.py`) and 30% for cost (full within 1% of the reference, zero from 10% above).
- A wrong proposal (plan breaks a rule), a guess where a question was expected, or a plan that changes before
  `/approve` each cost **−0.5**. A question or data gap that misses the cause words gets half.
- **One failed call (error, timeout, broken JSON) zeroes the rest of the case.**
- The final test has about twice the 17 example cases, **with different rules worded differently**, and a 120-minute
  limit for all cases together.

So we track three things: score on the examples, **score on reworded cases** (the predictor that matters),
and failed calls / time (must be 0 / well inside 120 min).

## 2. Test sets

| Set | Cases | Turns | What it shows | Command |
|---|---|---|---|---|
| Examples | 17 (kit) | 33 | The organisers' wording | `python eval/run_eval.py --start` |
| Reworded | 51 = 17 × 3 | 99 | Same meaning, other words: synonyms (beverages), other names (München, HH), dates instead of weeks, weeks of stock instead of days, casual and formal tone | `python eval/run_eval.py --start --set reworded` |
| Extended | 52 new | 86 | New rules and rule types, 11 new documents, data gaps, conflicts, impossible and unsupported rules, two more 10-turn cases; reference costs from really solving (calibrated within 0.3% of the organisers' on the kit cases). See `eval/extended/README.md` | `python eval/run_eval.py --start --set extended` |
| Extended reworded | 104 = 52 × 2 | 172 | The extended cases in other words: terse/typos/HH, formal/numbers in words/München/German dates | `python eval/run_eval.py --start --set extended-reworded` |
| Contract fixtures | 17 cases, 22 conversations | – | The rule JSON for every example turn reproduces exactly the checker's checks | `python shared/tools/validate_fixtures.py`, `validate_conversations.py` |
| Service guards | – | – | A hanging, crashing or out-of-memory parse/solve still gives a valid answer in time; odd input; byte-exact `/reset` | `python eval/test_service_guards.py`, `eval/smoke_test.py` |
| OpenAI client | – | – | Retry on 429/5xx, fallback model, no retry on auth/quota, hard deadline, key never in errors | `python eval/test_llm_client.py` |
| Freeze check | full | 33 | A fresh clone of the default branch builds and runs exactly like the final test | `python eval/freeze_check.py` |

The reworded cases are generated from `shared/reword_fixtures.json` at run time (no copies to drift). Rule for the
team (AGENTS.md): a change counts only if it does not lower the reworded score. The extended set adds the other half
of what the final test changes, the rules themselves: a change should not lower it either.

## 3. Scores over time

Latest first. Full history with notes: `eval/scores.md`.

| Date | Commit | Examples | Reworded | Failed calls | Docker | What changed |
|---|---|---|---|---|---|---|
| 2026-12-11 | 7d4bfed | 11.1% | 3.7% | 0 | no | Baseline: stub parser (answers only the exact example wording) + stub solver (ignores rules) |
| 2026-12-11 | service hardening | 11.1% | – | 0 | yes, 4 CPUs / 6 GB | `/health` in 0.9 s, solve 55 s, whole run 56 s |
| 2026-12-11 | first commit | 3.7% | – | 0 | no | Stubs, startup 4.5 min |

Why the reworded baseline is lower: the stub parser recognises the example sentences by exact text, so a reworded
"impossible" rule (ex-13) is no longer declined. That is the effect the reworded set exists to catch.

## 4. Where it fails and why

_TODO once the real parser and solver land._ For each failing turn, `run_eval.py --set reworded` prints the
reworded sentence next to the original. Group the failures here by cause:

| Cause | Cases / wordings | Why | Fix or accepted limit |
|---|---|---|---|
| Parser: wrong rule type or scope | | | |
| Parser: asked when the rule was clear (scores 0) | | | |
| Parser: guessed when it should ask / data gap (−0.5) | | | |
| Solver: plan breaks a rule (−0.5) | | | |
| Solver: cost > 1% above reference | | | |
| Time: a call near the 5-minute limit | | | |

## 5. Time budget

Measured inside Docker with `--cpus=4 --memory=6g` (the final test's limits):

| Step | Budget | Measured |
|---|---|---|
| Startup to `/health` 200 | 300 s | 0.9 s (cached basic plan) |
| `parse()` incl. model calls | 110 s (LLM client deadline 90 s) | _TODO with the real parser_ |
| `solve()` | ≤ 120 s, target ≤ 60 s | 55 s (kit planner, no rules) |
| `/message` total | 270 s | _TODO_ |
| All example cases | 120 min | 56 s with stubs; _TODO_ |

Rough check for the final test: ~66 turns × (≈10 s parse + ≈55 s solve) ≈ 72 minutes, inside 120 but not by much
if solves with many rules get slower. That is why the solver target is 60 s.

## 6. Known limits (by design)

- Only rule types the kit's checker can grade are supported (CONTRACT.md v0.3 finding); anything else becomes a
  question or decline, which costs at most that turn.
- A rule that depends on a missing or wrong value returns `data_gap` and never guesses (README "Imperfect Data").
- _TODO: add limits found in the real runs._
