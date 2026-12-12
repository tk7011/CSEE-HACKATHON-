# Status: Iram (service & delivery, contract owner)

**Updated:** 2026-12-12 22:20 (CET) by Claude Code

## Now
- **Review of main fixes (branch `claude/project-thread-ay0gj3`):** helper checks that ask for the backup model by
  name now fall back to the main model (`llm.model_order`); an empty message no longer drops our open question;
  outdated loader comments. Tests: `eval/test_llm_client.py`, `eval/test_service_guards.py` (both 0 failed).
- **Spent budget fails at once (branch `claude/project-thread-u4yh82`, Taha's request):** `service/llm.py` turns a
  429/402/403 that says quota / spend limit / billing (code, type or message) into `quota`, no retry, no backup
  model (was ~25-32 s of retries). Plain rate-limit 429s still retry. `eval/test_llm_client.py` 21/21.
  Still open: full-service Docker run on the 52 extended cases, handed to Yassine (issue #33); judging key needs budget.
- **Bonus track B (chosen; draft PR 25, branch `claude/bonus-track-b`, replaces PRs 10+11):** plan-aware warnings
  (`plan_risk.py`), what-if scenarios on the real solver (`scenario.py`, `POST /bonus/b/scenario`), 30-reply labelled
  test set (`corpus/`, `eval_replies.py`: offline reader dev 15/15, holdout 8/15; parser run needs the key), indirect
  news via `data/exposure_map.json` (cocoa -> nuts). Kit removal: bonus code reads `bonus/` (set `TRACK_B_DIR`).
- **Never propose a plan that fails our own check (branch `claude/project-thread-5z0n91`):** solver plan that
  `check_plan` says breaks a rule/basic constraint -> checked older plan, else decline naming it (was: proposed anyway).
  Check error -> plan kept. Non-infeasible declines no longer claim "No plan can follow". Stub score 11.1% before/after.
  Full real-stack run: `python eval/freeze_check.py` on Iram's PC with the key, once the parser is on main.
- **Solver switch + 60 s cap + one-command run (PR from `claude/project-thread-7st7su`):** `SOLVER=real` (default) |
  `stub` (`service/solver_loader.py`, stub in `service/stub_solver.py`); failed import -> stub; failed/timeout/empty
  solve -> last approved or basic plan if `check_plan` passes, else decline. `SOLVE_TIME_LIMIT_S` 60 s default.
  `scripts/run_local.ps1` / `run_local.sh`. Tested with `solver/setup` merged locally: ex-01/02/03 3/3 at 60 s each;
  ex-01/02/03/06 at 15 s cap 95.0%, at 2 s cap 83.2% (all plans valid). Main runs the placeholder until Yassine's PR.
- **Extended evaluation set (PR from `claude/project-thread-cyc2w6`):** 52 new cases in the kit format,
  `eval/extended/` (README there). Run with `python eval/run_eval.py --start --set extended`; log it next to examples
  and reworded after every merge.
- Evaluation + delivery scaffolding (this PR): `service/llm.py` (OpenAI config + client with retry/deadline),
  `eval/run_eval.py` (score log incl. 51 reworded cases), `eval/freeze_check.py` + `docs/FREEZE_CHECKLIST.md`,
  `EVALUATION.md`, jury `README.md`, `docs/DEMO_SCRIPT.md`, `docs/presentation/SLIDES_OUTLINE.md`,
  `docs/CODE_WALKTHROUGH.md`.
- **Parser wired in behind a switch (PR from `claude/project-thread-un41z2`):** `PARSER=real` (default) uses the
  `parsing` package, `PARSER=stub` the fixture stub (`service/stub_parser.py`). Taha's parser goes live on main when
  he merges it, with no service change. Tested offline against `parser/slice-1` + PR 15 (guards, switch test,
  run_tests without a key: 0 failed calls). Real-key run on Iram's PC still to do.
- Kit: stays in the repo, repo stays private (Iram, 2026-12-12). Never make the repo public with the kit in it.

## Done (today)
- Bonus A: 4 patterns in the suggestion log (Mekoralis multiples of 500: 90/0; Wiszelka closed week 7: 9/0; drinks +16%
  May-July and Castorella closed in August: outside weeks 1-13, shown not proposed); 7 comment groups classed as
  one-time decisions. Propose → normal proposal → Approve; never auto-activated. `python bonus_work/track_a/test_mine.py`.
- Bonus track B (`bonus_work/track_b/`, demo guide in its README): news risk, inquiry drafts, replies → 11 contract-JSON
  rule proposals, Siamelle flagged "nothing useful"; UI tab "Supplier news", `GET /bonus/b`, `POST /bonus/b/propose`.
  Offline by default, optional OpenAI path. `python bonus_work/track_b/test_track_b.py` 19/19.
- Chat UI (PR 8): four answer types colour-coded, Approve on the latest proposal, file attach (.txt/.eml/.csv/.pdf),
  plan grid (product × supplier/warehouse × week, changes vs previous plan highlighted), cost/lines/units deltas,
  active rules with their JSON, two-click reset. Service adds `cost` to the plan JSON and serves `/ui/names.json`.
- Contract v0.2 → v0.5 (PRs 1, 2, 5): 11 rule types, JSON Schemas incl. OpenAI strict, `docs/RULE_MANUAL.md`,
  22 conversation fixtures, 99 rewordings; v0.5 = clash → question, `>=` totals only in orderable weeks, `cost_max`,
  `lead_time_delta`, `suspect_values()`, stricter `validate_rule`.
- Independent contract review + fixes (PR 3, `docs/contract-review.md`).
- Service hardening (PR 4): `/health` < 1 s from the cached basic plan, `/message` ≤ 270 s, solver in a killable worker
  process, `parse()` 110 s cap, byte-exact `/reset`, never-crash guards, second solve (≤ 60 s) to tell clash from
  impossible.

## Last score
**95.3% on the 17 examples, 0 failed calls** (2026-12-12, Iram's PC, real key, 15 s per solve): main 35acbae (real
solver) + `parser/slice-1` c35edf9 merged on a test branch. Losses on cost only. The parser is not on main until Taha
opens a PR. Details: `EVALUATION.md` §3–5.
Earlier: `Examples 11.1%, reworded 3.7% (stubs), 0 failed calls` (`eval/run_eval.py --set both`, commit 7d4bfed).
Freeze check on `main` in Docker `--cpus=4 --memory=6g`: PASS (build 31 s, /health 1.6 s, 76 MiB).
All contract checks and `eval/test_service_guards.py` pass on `main` (2026-12-11 23:55).

## Blocked / Requests to the other roles
- **Parser (Taha), from the review of main 754e71f (Iram, 2026-12-12 22:15), low risk.** The new "replace needs the
  planner's own words" check (`parsing/parse.py` `_evaluate`) accepts `because` only as an exact substring of the
  current message after `_norm` (lower case + spaces). Quote marks, a final full stop or "..." from the model, or
  deciding words that sit in `pending["original_text"]` (the planner answering our question), turn a real replace into
  a question. Suggested: strip quotes/punctuation before comparing, and also look in the original message and the files.
  Also: `shared/rules.py` `load_names()` still opens `names.json` without `encoding="utf-8"` (Windows only).
- **Solver (Yassine), cleanup (review of main, 2026-12-12 22:15), no score effect.** `solver/` ships ~11 research
  files that `solve()` never imports (`bench_*`, `compare`, `replay`, `milp`, `demo_stock`, `check_*`, ~1,300 lines;
  `solve.py` imports `planner` only for them). Please move them to `solver/bench/` or delete them before the hand-in,
  so the jury reads only the real solver.
- **Solver (Yassine), solve time (Iram, 2026-12-12 12:08).** `solver/setup` works end to end with the real parser
  (local merge with PR 19 + PR 15, recorded model answer: proposal, `status ok`), but one solve took 125 s: it uses the
  whole `time_limit_s` (120 s). Please aim for <= 60 s per solve (AGENTS.md: a message can need two solves, ~66 turns
  share 120 min), e.g. stop at a good-enough gap or use a smaller default limit. Also: on Iram's Windows PC the
  placeholder's basic re-solve took > 150 s, so please check your timings on Windows/Docker 4 CPUs too.
- **Parser (Taha), please review PR #15 first (head start from Iram, 2026-12-12 morning).** It goes into your branch
  `parser/slice-1`, not main, and is not merged. It builds slice 2 (documents) on your slice 1, following your
  design: `parsing/files.py` (.txt/.eml/.csv/.pdf → text), quotes found in files, CSV rows marked draft/cancelled
  left out by code, unreadable file → question by name, faster near-match on long files (review 8d), 2 live fixes
  ("odd weeks (1, 3, 5, ...)" as a rhythm; `live_check.py` UTF-8 on Windows). Handoff + what's left: your
  `status/parser.md` on that branch; 3 DECISIONS lines there marked "to confirm".
  **Live, real key (Iram's PC):** 44/44 right on ex-01..10 + ex-17, originals + 3 rewordings each, median ~6 s,
  max ~19 s. Also first real-key test of `service/llm.py`: structured output works with gpt-6.2-astra.
  `pypdf` is in the image now (PR #16, merged). Small shared fix for whoever touches `shared/rules.py`:
  `load_names()` should open `names.json` with `encoding="utf-8"` (Windows only).
- **Solver:** aim for ≤ 60 s per solve in Docker (one `/message` can need two solves; ~66 turns in 120 min).
  Respect `time_limit_s` (≤ 120 s, killed 30 s later), return the best plan found as `status: "ok"`. Startup is solved.
  Read the v0.5 changes in `docs/SOLVER.md`.
- **Parser (Taha): `service/llm.py` is on `main` and ready for you.** Call OpenAI through it (`llm.chat_json(messages, schema=..., deadline_s=90)`,
  on `llm.LLMError` return `llm.fallback_answer(text, str(error))`): models, key, retries and deadline are handled
  there. If you'd rather have it in `shared/`, say so and we move it via the contract process.
  `parse()` gets 110 s and receives `history`; use your own `parsing/schema.py` (the shared `parse_result.openai.json` is reference only: OpenAI rejects it,
  more than 4 nested object levels) and `docs/RULE_MANUAL.md` in the prompt. Please open a PR for `parser/setup` (your name in AGENTS.md) so it lands on `main`.
- **Parser (Taha), answer to "solve before answering":** yes, `/message` already does it (`service/server.py`
  `handle_message` + `conflict_question`): proposal → solve now → infeasible alone = `decline`, infeasible only with
  active rules = `question` naming them, else the plan is kept and `/approve` returns it instantly. Your
  `scope.selector` proposal is in contract v0.6 (keys renamed slightly: `product_supplier_country`, plus `exclude`).
- **Everyone, models (decided 2026-12-12):** `gpt-6.2-astra` main, `gpt-6.2-sol` backup, set only in
  `service/llm.py` (`MODELS`, or env `OPENAI_MODEL` / `OPENAI_MODEL_FALLBACKS`). Don't name a model anywhere else.
  Tested with a real key 2026-12-12 through the parser's live check: structured output works.
- **Everyone, new test set (PR 13):** `eval/extended/` has 52 new cases (new rules, documents, data gaps, conflicts).
  Taha: test the parser on them (`python eval/run_eval.py --start --set extended`), the final test changes the rules,
  not just the words. Yassine: the reference costs come from `eval/extended/tools/reference_solve.py` (kit model +
  one constraint per check), a handy cross-check for solve.py. 6 debatable expectations are listed in
  `eval/extended/README.md`: tell Iram if you read one differently.
- **Everyone, scores:** after every merge run `python eval/run_eval.py --start --set both --note "..."` (logs to
  `eval/score_log.jsonl` + `eval/scores.md`). The reworded score is the one that predicts the final test.
- **Before the code freeze:** `python eval/freeze_check.py` on `main` must say PASS (`docs/FREEZE_CHECKLIST.md`).
- **Both:** please push work in progress to your role branch so we can integrate early.

## Contract change proposal
- none

## Next
1. Once the real parser/solver land: `python eval/run_eval.py --url … --set both --docker`, fill `EVALUATION.md` §4–5.
2. Models set: gpt-6.2-astra, fallback gpt-6.2-sol (`service/llm.py`). Test one real call with the key (`python service/llm.py`).
3. Build the slides from `docs/presentation/SLIDES_OUTLINE.md`; rehearse `docs/DEMO_SCRIPT.md` with the real parts.
   (Bonus A and B are in PRs 10 and 11.)
4. (Dropped 2026-12-12: the kit stays and the repo stays private, see DECISIONS.md.)
