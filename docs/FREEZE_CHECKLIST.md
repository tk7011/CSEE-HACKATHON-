# Code-freeze checklist

At the code freeze the organisers clone the repo and build **the newest commit of the default branch**
(INTERFACE.md section 1). Nobody can change anything after that. Run this list on the default branch, after the last
merge, and keep `last-good` pointing at a commit that passed it.

## Automatic: `eval/freeze_check.py`

```bash
python eval/freeze_check.py                     # clone origin's default branch → static checks → docker build →
                                                # docker run (final-test flags) → /health ≤ 300 s → run_tests --max-minutes 120
OPENAI_API_KEY=sk-... python eval/freeze_check.py   # also one real model call with the configured model names
python eval/freeze_check.py --only ex-01,ex-13  # quick version
python eval/freeze_check.py --ref my-branch     # before merging a branch
```

It ends with `FREEZE CHECK: PASS` or `FAIL`. `WARN` lines don't fail it but must be read.

In a Claude Code cloud container, Docker needs `sudo dockerd &` first, and pip inside the build needs the proxy's CA:

```bash
sed 's#^RUN pip install#COPY --from=ccr ca-bundle.crt /tmp/ca.crt\nENV PIP_CERT=/tmp/ca.crt\nRUN pip install#' Dockerfile > /tmp/Dockerfile.ccr
python eval/freeze_check.py --dockerfile /tmp/Dockerfile.ccr \
  --build-args "--network host --build-arg HTTPS_PROXY=$HTTPS_PROXY --build-context ccr=$HOME/.ccr"
```

Never commit that Dockerfile.

## What it checks

| # | Check | Why (source) |
|---|---|---|
| 1 | Fresh `git clone` of the default branch | "We clone your repository … newest commit of its default branch" |
| 2 | `Dockerfile` at the root | INTERFACE.md §1 |
| 3 | No API key in any commit of the history, no tracked `.env`, `.env` in `.dockerignore` | "Do not put a key into your repository" |
| 4 | README, DECISIONS, EVALUATION, chat UI exist | Hand-in list (AGENTS.md) |
| 5 | Kit files still present → warning | Must be removed incl. history before publishing (AGENTS.md) |
| 6 | `docker build -t team .` | INTERFACE.md §1 |
| 7 | `docker run --cpus=4 --memory=6g -e OPENAI_API_KEY -e DB_PATH=/data/db.sqlite -e PORT=8000 -v folder:/data` | The exact final-test command |
| 8 | `GET /health` 200 within 300 s | "ready within 5 minutes after the start" |
| 9 | `tests/run_tests.py --max-minutes 120`: no failed call, time limit not reached | One failed call zeroes the rest of a case |
| 10 | One real model call (if the key is set) | Model names allowed by the organisers actually work |

## By hand (tick before the freeze)

- [ ] Model names in `service/llm.py` (`MODELS`) are the ones the organisers allowed, or set via `ENV` in the Dockerfile
- [ ] `python eval/run_eval.py --url … --set both --docker` run on the final commit; scores pasted in `EVALUATION.md`
- [ ] All service tests pass: `eval/test_service_guards.py`, `eval/test_llm_client.py`, `eval/smoke_test.py`
- [ ] Contract checks pass: `shared/tools/validate_fixtures.py`, `validate_conversations.py`, `check_validate_rule.py`
- [ ] No debug switches left on in the Dockerfile (e.g. `PARSER_STUB_PROPOSALS`)
- [ ] `git tag -f last-good && git push -f origin last-good` on the commit that passed
- [ ] The default branch on GitHub is `main` and holds that commit
- [ ] The organisers' GitHub account has read access (ask them which account)
- [ ] README links every deliverable; DECISIONS.md, EVALUATION.md and the slides are current
- [ ] Kit removed from the repo and its history before publishing (AGENTS.md; decide what replaces `planner/` and `data/`)
