# Score history

| Date | Commit | Examples score | Reworded score | Docker? | Notes |
|---|---|---|---|---|---|
| 2026-12-12 | main 35acbae + parser/slice-1 c35edf9 (test merge 77a6a1e, not on main) | **95.3%** (31.45 of 33 points: L1 3.00/3, L2 6.73/7, L3 3.98/4, L4 6.91/7, L5 1.73/2, long 8.50/10) | – | no (Iram's Windows PC, real OpenAI key, `-SolveSeconds 15`) | First end-to-end run, real parser + real solver. 0 failed calls, every answer type right, losses are cost only (15 s cap). Parse 5–17 s, max /message 31.9 s, ~19 min for all 33 turns |
| 2026-12-11 | first commit | 3.7% (1.0 of 33 points; only ex-13 turn 1) | – | no (laptop, 4 cores) | Stubs: parse declines all, solve = basic plan. All calls answered, none failed. Startup (basic plan) took ~4.5 min |
| 2026-12-11 | contract v0.2 (PR 1) | 11.1% (ex-12 and ex-13 questions/declines right; nothing else proposed) | – | no (cloud, 4 cores) | Stub parser answers the fixtures' questions/declines; proposals off by default. With PARSER_STUB_PROPOSALS=1 the stub solver ignores the rules: 0.0%, no failed calls. Startup ~4 min |
| 2026-12-11 | service hardening (this branch) | 11.1% (unchanged, stubs) | – | yes (`--cpus=4 --memory=6g`, `-v folder:/data`, `--max-minutes 120`) | `/health` 200 after 0.9 s (was ~1–4 min). 0 failed calls. With `PARSER_STUB_PROPOSALS=1`: 0.0% as before, all 33 turns ran, first solve 55 s in Docker, whole run 56 s. Smoke + guard tests pass |
| 2026-12-11 | 7d4bfed | 11.1% | – | no | 0 failed calls, 0.0 min. baseline: stub parser + stub solver |
| 2026-12-11 | 7d4bfed | – | 3.7% | no | 0 failed calls, 0.0 min. baseline: stub parser + stub solver |
| 2026-12-12 | 8934807 (dirty) | – | – | no | 0 failed calls, 0.0 min. extended set: 3.2% over 86 turns. baseline: stub parser + stub solver; extended set added |
| 2026-12-12 | 27ab6eb (dirty) | – | – | no | 0 failed calls, 0.0 min. extended-reworded set: 3.2% over 172 turns. baseline: stub parser + stub solver; rewordings added |
