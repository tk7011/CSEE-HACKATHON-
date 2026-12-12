# Our own evaluation

- **Example cases:** `python tests/run_tests.py --url http://localhost:8000` (the 17 kit cases).
- **Reworded cases:** `eval/reworded/` holds copies of kit cases with only `say` reworded (same meaning, so the
  checks and reference cost stay valid; see "Tests and Scoring" in `KIT_README.md`). Name them `rw-01a.json` etc.
  Run: `python tests/run_tests.py --cases eval/reworded`.
- **Rule:** a change counts only if it doesn't lower the reworded score. Log every run in `eval/scores.md`.

## Scripts (2026-12-11)

- `python eval/run_eval.py --start --set both --note "what changed"`: examples + 51 reworded cases (built at run time
  from `shared/reword_fixtures.json`), appends to `eval/score_log.jsonl` and `eval/scores.md`, prints the cases that
  changed since the last run and every reworded turn that lost points next to its original wording.
  `--url` for a running service or the Docker container (`--docker` notes that in the log); `--last` prints the log.
  `--only` runs are printed but not logged (partial runs would break the comparison).
- `python eval/freeze_check.py`: the code-freeze check (see `docs/FREEZE_CHECKLIST.md`).
- `python eval/test_llm_client.py`: `service/llm.py` against a fake OpenAI server (retry, fallback model, deadline).
- Results and failure analysis go in `EVALUATION.md` at the repo root.
