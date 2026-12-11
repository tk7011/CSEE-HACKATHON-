# CSEE Hackathon: Spherecast supply-chain rules

A chat service that turns a planner's plain-language rules into constraints on a CP-SAT purchase plan.

> [!IMPORTANT]
> **Remove the organisers' kit before publishing our work (deadline: 2026-12-12 23:59).** It is here only for
> building and testing. Details and the list of files: the note at the top of `AGENTS.md`.

## Run

```bash
pip install -r planner/requirements.txt
python service/server.py                                   # listens on :8000
python tests/run_tests.py --url http://localhost:8000      # scores the 17 example cases
```

Docker, with the final test's limits: `docker build -t team . && docker run -p 8000:8000 --cpus=4 --memory=6g -e OPENAI_API_KEY team`

## Where things are

| What | Where |
|---|---|
| Rules for humans and AI agents (read first) | `AGENTS.md` |
| Interfaces between the parts (rule JSON, `parse`, `solve`) | `CONTRACT.md`, `shared/` (helpers, fixtures; check them with `python shared/tools/validate_fixtures.py`) |
| Service (the six calls) | `service/server.py` |
| Rule understanding (LLM) | `parsing/` |
| Rules → constraints | `solver/`, `planner/` |
| Our own evaluation | `eval/` |
| Decision log | `DECISIONS.md` |
| Who's doing what | `status/` |
| Presentation | _to add_ |
| The organisers' kit README (data model, definitions) | `KIT_README.md` |
