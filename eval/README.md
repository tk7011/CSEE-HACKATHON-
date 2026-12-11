# Our own evaluation

- **Example cases:** `python tests/run_tests.py --url http://localhost:8000` (the 17 kit cases).
- **Reworded cases:** `eval/reworded/` holds copies of kit cases with only `say` reworded (same meaning, so the
  checks and reference cost stay valid; see "Tests and Scoring" in `KIT_README.md`). Name them `rw-01a.json` etc.
  Run: `python tests/run_tests.py --cases eval/reworded`.
- **Rule:** a change counts only if it doesn't lower the reworded score. Log every run in `eval/scores.md`.
