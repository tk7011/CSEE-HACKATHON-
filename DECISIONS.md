# DECISIONS.md: append-only log (also our hand-in decision log)

Format: `YYYY-MM-DD HH:MM | who | decision | why`

2026-12-11 | setup | Split into three roles: Solver, Parser, Service | The system has three layers that meet only through the rule JSON and two functions
2026-12-11 | setup | Rules are stored as JSON and applied by pre-written code | No code changes are allowed during the test
2026-12-11 | setup | Contracts (rule JSON + parse/solve signatures) are agreed before anyone builds | Lets all three work in parallel against stubs
2026-12-11 | setup | Organisers' kit at the repo root, read-only except planner/ | The kit's Dockerfile, tests and paths expect that layout
2026-12-11 | setup | Service builds on the kit's skeleton (stdlib HTTP server), not FastAPI | It already speaks the interface; no extra dependency
2026-12-11 | setup | The kit stays in the repo until 2026-12-12 23:59, then gets removed (incl. git history) before publishing | Requested by Iram; see AGENTS.md
2026-12-11 | Iram | CONTRACT.md v0.2 replaces the v0.1 sketch: rule JSON (8 types, scope + params), parse() returns ops/cause/pending, solve() returns status | Answers v0.1's open questions; validate_fixtures.py proves it gives exactly the checks of all 17 example cases
2026-12-11 | Iram | Rule schema lives in code (shared/rules.py validate_rule), not shared/rule_schema.json | One source of truth next to the helpers that use it
2026-12-11 | Iram | The service solves inside /message and /approve only activates the stored result | An infeasible rule becomes a decline before approval, and /approve is instant
