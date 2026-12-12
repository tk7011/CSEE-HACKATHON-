# Status: Taha (parser)

**Updated:** 2026-12-12 21:55 by Claude (for Taha)

## Now
- **Parser is merged into main (f142981):** agents instead of word matching, slices 1–5. 287 tests pass, the service
  starts with the real parser + real solver. Architecture and demo moments: `docs/parser/ARCHITECTURE.md`.
- **Request to Iram:** can you run the full service in Docker (4 CPUs, 6 GB) and
  `python eval/run_eval.py --url http://localhost:8000 --set examples` (then `--set extended`)? Every call must stay
  under 5 min, and the judging key needs budget.
- Taha is running the final parser-only measurements (practice + exam); numbers follow here.

## Slices

| Slice | What | State |
|---|---|---|
| 1 | Clear one-sentence rules; add / replace / remove | done |
| 2 | Documents (.txt .eml .csv .pdf), row judge for rows in force | done |
| 3 | Data gaps, two readings, conflicts, impossible rules, replies to our questions, batches | done |
| 4 | Rules over time: replace or keep both (relation agent), change history like git (undo several steps, go back to change N) | done |
| 5 | New concepts: every data change kind, translator ("only from X", "% of shelf life"), group agent ("outside the EU"), time agent, number agent (numbers in words), document values vs our data | done |

## Last score
- **Full system in Docker** (main 754e71f = `last-good`, `--cpus=4 --memory=6g`, real parser + real solver, Taha's
  laptop, 2026-12-12 21:50): **exam set 100% (86/86 turns), 0 failed calls, 88.1 min**; longest `/message` 80.8 s;
  every solve uses the 60 s cap. Iram: this is the Docker run from your Next list (issue #33).
- **Exam, parser only, with the agents:** 79/86; the 4 failed cases fixed and rerun: 15/15 turns.
- **Offline:** 292 parser tests pass (754e71f); fixture and conversation validators hold.
- **Practice** (kit 17 cases + 3 rewordings, live, parser only): 117/132 → 129/132 (fixes) → 128/132 with the agents;
  the 4 misses fixed and rerun: ex-05 + ex-11 16/16.
- **Exam** (52 extended cases, never developed on, parser only): 70/86 this afternoon; every failed case passes in
  reruns with the agents (x-205, x-210, x-212, x-302, x-304, x-306, x-310, x-311, x-401, x-402, x-403, x-406, x-407,
  x-502, x-503, x-L02: 31/31 after fixes) except x-404 (a clash only the service's trial solve sees).
- Speed: median 8–10 s per message, slowest seen 67 s; far under the 5-minute limit.
- Final full runs (practice + exam) in progress.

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
1. Final parser runs (practice + exam) → numbers here and in the evaluation page.
2. `last-good` tag on f142981 (Taha, from his laptop: the tag push fails from Claude's workspace).
3. Full-service run in Docker (Iram), then the presentation.
