# Status: Taha (parser)

**Updated:** 2026-12-12 16:25 by Claude (for Taha)

## Now
- The parser lives on branch **`parser/slice-1`** (the name is historic: slices 1, 2 and 3 are all on it). Not merged
  into `main` yet: a trial merge is clean (only `DECISIONS.md` conflicts, append-only, keep both), all parser tests
  pass on the merged code, and the service starts with `PARSER=real` (`/health` ok). Merge waits for Taha's OK.
- Next fixes from the exam (below), waiting for Taha's OK.

## Slices

| Slice | What | State |
|---|---|---|
| 1 | Clear one-sentence rules; add / replace / remove / undo | **Done** |
| 2 | Documents (.txt .eml .csv .pdf), rows in force via the row judge (`rowcheck.py`) | **Done** |
| 3 | Data gaps (`gaps.py`), two readings asked only if plans differ (`readings.py`), conflicts (`conflicts.py`), impossible rules + lead-time map (`impossible.py`), replies to our own questions, batches keep clear rules, try harder before asking | **Done**, reviewed (`docs/parser/review-slice-3.md`) |
| 4 | Rules over time (long cases, partial changes) | **Mostly done**: ex-07 and ex-16 pass in all wordings (40/40). Open: several targets in one message (untested), undo of several steps |
| 5 | New concepts and rewordings | **Partly done**: every data_change kind (capacity, demand, lane, %, lead time ±), dates in data changes. Open: fixes 1–9 below, document-vs-data values (B6), number words |

## Last score
- **Offline:** 245 parser tests pass (commit 59f9c45). Fixture and conversation validators hold.
- **Practice** (kit 17 cases + 3 rewordings, live, Taha's laptop): 117/132 at 14:31 → fixes → reruns of the failed cases:
  ex-16 40/40, ex-14 4/4, ex-15 4/4. ex-11 reword 3 turn 2 crashed at 15:01 → guarded (59f9c45), rerun pending.
- **Exam** (52 extended cases, never used for development, 15:14): **70/86 turns (81%)**, median 6.2 s, max 30.7 s.
  Levels 1–2: 23/24; long cases 20/20; weakest: data gaps (0/4 + 0/4 follow-ups), bans "only from X".

## Exam misses → proposed fixes (waiting for Taha's OK)
| # | Cause | Turns | Fix |
|---|---|---|---|
| 1 | "Buy X only from Y" not understood; partial-week bans skipped by the gap check | x-210, x-311 ×2, x-401 t1 | "only from Y" = ban on the product's other suppliers (code finds them); gap check per week |
| 2 | A value reply without the product ("Castorella charges 1.95") | x-401 t2 | take supplier/product from the gap we asked about |
| 3 | Kept the asked-about rule when the planner changed it (overreach of the 14:52 fix) | x-407 t2 | keep it only when the reply gives a missing value |
| 4 | "Hamburg and Munich" ≠ "all warehouses" in checks | x-304 | a list of all warehouses/suppliers/products is stored as all |
| 5 | Regions ("outside the EU") | x-403 ×2 | region table in code (EU, Europe, Asia) |
| 6 | Limits as a share of shelf life; Kitchen Roll shelf life 0 | x-402 ×2 | code computes days per product; 0/missing → data_gap |
| 7 | Retailer demand change (Vendimora) | x-503 | `retailer` field in data changes → its warehouse |
| 8 | "Every other week" question lacks "odd/even/week 1" | x-406 | name odd/even weeks in the question |
| 9 | Forecast CSV: asked first, reason unknown | x-310 | `--show` in live_check to see every answer |
| — | x-404 t2–3: clash only the solver sees | — | not a parser miss: the service's trial solve handles it |

## Blocked / Requests to the other roles
- **Service (Iram), `service/llm.py`:** a 429 "Your API key has reached its configured spend limit" was retried for
  ~32 s per call (live 17:22). It can never succeed: treat it like `auth` (fail at once). And for the final test:
  the judging key needs enough budget, or every case after it runs out fails.
- **Service (Iram):** after the merge, run the whole service in Docker (4 CPUs, 6 GB) with the real solver and
  `PARSER=real`: `python eval/run_eval.py --url http://localhost:8000 --set extended`. Every call must stay under 5 min.
- **Service (Iram): the kit files may stay** (Taha, DECISIONS 15:00); the AGENTS.md reminder to remove them is superseded
  unless the challenge rules say otherwise.
- **Shared (small):** `rules.load_names()` opens `names.json` without `encoding="utf-8"` (Windows only; the live tool works
  around it).

## Contract change proposal (v0.7 candidates, optional and additive)
1. **`source.span`** `{file, start, end}` on each rule's `source`: where the quote sits, for highlighting in the UI.
2. **`cause.evidence`** on question / data_gap / decline: the proof behind the answer. The parser already fills it as a
   string; the service can log it or ignore it.

(Accepted in v0.6: `scope.selector`.)

## Next
1. Merge `parser/slice-1` into `main` (Taha's OK), then the team's Docker run.
2. Fixes 1–4 (about 8 exam turns), then the exam again; fixes 5–8 if time allows.
3. Hand-in: decision log is up to date (`DECISIONS.md`); our numbers above for the presentation.
