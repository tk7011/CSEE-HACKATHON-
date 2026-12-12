# Extended test cases (52 cases, 86 turns, plus 2 rewordings of each turn)

The kit has 17 example cases; the final test has about twice as many, **with other rules, other documents and other
wordings** (KIT_README.md). These 52 cases are new: new rules and rule types, new documents, new data gaps,
conflicts, impossible and unsupported rules, and two more 10-turn cases. They use the kit's case format exactly, so
the kit's own `tests/run_tests.py` plays and scores them.

What each case covers, per turn, with what the build checked: **[COVERAGE.md](COVERAGE.md)**.

## Run them

```bash
python eval/run_eval.py --start --set extended --note "what changed"   # start our service, run, log the score
python eval/run_eval.py --url http://localhost:8000 --set extended      # against a running service / Docker
python eval/run_eval.py --start --set all                               # examples + reworded + extended
python tests/run_tests.py --url http://localhost:8000 --cases eval/extended/cases          # the kit runner directly
python tests/run_tests.py --url http://localhost:8000 --cases eval/extended/cases --only x-301,x-L02
```

The cases need the kit's `tests/` (runner + checker) and `data/db.sqlite`, like the example cases. When the kit is
removed before publishing (AGENTS.md), keep a private copy to go on running them.

**Rewordings.** `tools/rewords.py` holds two more wordings of every one of the 86 turns (172 in all), in the styles
the kit wording lacks: rw1 terse or chatty (abbreviations like wk, qtr, 1k, 30d; lower case; small typos; "HH" for
Hamburg); rw2 formal or indirect (numbers written out, "München", German dates like 15.02.2027, passive voice, the
reason before the rule). Same meaning, so the checks and reference costs stay valid (KIT_README.md "Tests and
Scoring") and nothing is solved again. `python eval/run_eval.py --start --set extended-reworded` builds the 104 variant
cases at run time (no copies to drift) and prints each failing wording next to its original. Only 3 of the 172
rewordings share 30% or more of their 4-word phrases with the kit's sentences (15 of the 86 originals do).

Keep the three numbers apart: **examples** (the kit's 17), **reworded** (same rules, new words) and **extended**
(new rules). A change counts as better only if none of them drops. The extended set is the best predictor of how we
do on rules we have never seen, which is what the final test is.

## Why the expected answers can be trusted

Nothing in a case file is typed in by hand except the planner's words, and every number is checked by code:

1. **Rules → checks.** Each turn's rules are written in our contract's rule JSON (`tools/specs.py`). The checks come
   from `shared/rules.py` `rule_to_checks`, the same function `shared/tools/validate_fixtures.py` proves gives exactly
   the organisers' checks for all 17 kit cases. Days of stock, "applies from the first week an order can arrive",
   maximum stock only in arrival weeks, months by week number and order-week counting are the README definitions
   implemented once there.
2. **Reference cost = a real solve.** `tools/reference_solve.py` builds the kit planner's CP-SAT model on the data with
   the case's data changes applied by `tests/checker.py` itself, adds one constraint per check (a direct translation of
   each `checker.py` check type), solves with the planner's fixed settings (8 workers, seed 1, 60 s deterministic time),
   and stores **the checker's cost** of the resulting plan. Plans are kept in `reference/plans.json`.
3. **Calibration against the organisers.** The same solver on the kit's own cases (rules and data changes from the case
   files) gives these costs next to the organisers' reference costs:

   | Kit case / turn | Organisers | Ours | Ours vs theirs |
   |---|---|---|---|
   | ex-01 / 1 | 271,712.00 | 272,117.04 | +0.15% |
   | ex-02 / 1 | 265,548.87 | 265,905.24 | +0.13% |
   | ex-03 / 1 | 266,908.11 | 266,927.83 | +0.01% |
   | ex-04 / 1 | 265,415.12 | 265,770.42 | +0.13% |
   | ex-05 / 1 | 271,564.00 | 271,719.15 | +0.06% |
   | ex-05 / 2 | 276,271.27 | 276,422.41 | +0.05% |
   | ex-06 / 1 | 265,395.80 | 266,077.91 | +0.26% |
   | ex-07 / 1 | 265,368.70 | 265,782.48 | +0.16% |
   | ex-07 / 2 | 265,553.06 | 265,726.84 | +0.07% |
   | ex-07 / 3 | 265,371.36 | 265,610.87 | +0.09% |

   Ours is never cheaper and at most a few tenths of a percent dearer. The cost score is full up to 1% above the
   reference, so a plan as good as our reference gets the full cost score in the final test too. Run it yourself:
   `python eval/extended/tools/reference_solve.py examples/cases/ex-06.json`.
4. **Every case is validated** (`python eval/extended/tools/validate_cases.py`, seconds, no solving):
   the kit's format and check types; the conversation logic (`answers_previous` follows a question, every question
   turn has `if_guessed`, every question / data gap / decline has `mention` words); every stored reference plan
   re-graded by `tests/checker.py` obeys the basic constraints and every active rule and costs exactly
   `reference_cost`; and the checks still equal what `tools/specs.py` + `shared/rules.py` give today.
5. **The rule matters.** The build grades the plan of the turn before against each new rule: for most turns it breaks
   the new rule, so a system that ignores the rule loses points (column "binding" in COVERAGE.md).
6. **Conflicts and impossible rules are proven.** For each turn that expects a question because of a conflict, or a
   decline because a rule is impossible, CP-SAT proved that no plan obeys the active rules plus the new one.
7. **End to end through the real runner.** `tools/oracle_server.py` is a fake service that gives the expected answer
   to every turn (expected type, first mention word of each group, the reference plan). Played by the kit's
   `tests/run_tests.py`, it scores 100.0% on all 52 cases, so the files, attachments, mention words, the
   `answers_previous` chain and the reference costs all work in the real scoring path.
   (`python eval/extended/tools/oracle_server.py --port 8799 &` then
   `python tests/run_tests.py --url http://localhost:8799 --cases eval/extended/cases`.)

Two checks follow INTERFACE.md section 4 but need a threshold the kit does not publish; we use the same "halfway"
rule the kit states for cost rules:
- **A rule that only adds a cost** (x-506, a fee per order): a `cost_max` check halfway between our reference plan
  and the plan that ignores the fee (the kit's wording exactly).
- **A demand increase** (x-310, x-503): a `lost_sales_max` check per product and warehouse, halfway between the
  reference plan's lost sales and those of the plan that ignores the change, only where ignoring it loses more.
  The kit says such a check fails "a plan that loses clearly more sales"; halfway is our reading of "clearly".

Data fixes given as an answer to a data gap (x-311 lead time, x-401 price) go into `data_changes` but do not count as
rules, like the Mekoralis country fix in kit ex-11.

## Debatable expectations

Where the expected answer can reasonably be argued, the case says so (`debatable` in `tools/specs.py`). Discuss these
before tuning the parser to them:

- **x-211 turn 1** (Munich has its inventory count in week 9 and cannot receive any delive…): The README counts order rules in the order week; this message is about the delivery week, so the checks block the order weeks 9 minus each lead time. A system that blocks order week 9 fails.
- **x-401 turn 1** (From now on, buy all Surface Cleaner 750 ml from Castorella Alimentos.): Our reading of an unlisted data error: Castorella's price 195.00 is 100x Wiszelka's 1.70, so a rule that moves all Surface Cleaner to Castorella depends on a wrong value (data_gap).
- **x-406 turn 1** (Order from Mekoralis Trading only every other week.): Kit ex-04 names the start week; here it is missing, so both weekly patterns fit. A system that picks odd weeks without asking scores 0 (its guess is what the planner wanted), even weeks -0.5.
- **x-409 turn 1** (At least 30% of our Coconut Milk 400 ml must come from Brenkhof Produk…): No checker check can express a share between suppliers, so we expect a decline (or a question). A system could turn it into a fixed quantity with the forecast, which the final test cannot grade.
- **x-504 turn 1** (Mekoralis Trading can ship at most 2,000 units of rice products this q…): 'Rice products' = Rice Crackers 150 g and Jasmine Rice 1 kg (the names that contain rice), like 'coconut products' in kit ex-14.
- **x-508 turn 1** (Keep 30 days of safety stock for all chips.): 'Chips' = the three products named Chips; Seaweed Snack and Rice Crackers are not chips.

## Change or add a case

1. Edit `tools/specs.py` (and `tools/documents.py` for an attachment).
2. `python eval/extended/tools/make_cases.py --only x-123` solves what changed (about 1 minute per new turn on 4 CPUs;
   unchanged turns come from `reference/plans.json`), then run `make_cases.py` without `--only` once to prune unused
   plans and refresh `reference/index.json` and `reference/build_report.json`.
3. Add or update its two rewordings in `tools/rewords.py` (the validator fails until they match the new wording).
4. `python eval/extended/tools/validate_cases.py`, `python eval/extended/tools/coverage.py`, and the oracle run above.
5. Note the change in `DECISIONS.md` (AGENTS.md: the evaluation set never changes silently).

Needs `pip install -r planner/requirements.txt`; regenerating the PDFs also needs `pip install fpdf2` (not a service
dependency, the PDFs are committed).
