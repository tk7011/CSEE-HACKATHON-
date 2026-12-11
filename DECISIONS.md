# DECISIONS.md: append-only log (also our hand-in decision log)

Format: `YYYY-MM-DD HH:MM | who | decision | why`

2026-12-11 | setup | Split into three roles: Solver, Parser, Service | The system has three layers that meet only through the rule JSON and two functions
2026-12-11 | setup | Rules are stored as JSON (shared/rule_schema.json) and applied by pre-written code | No code changes are allowed during the test
2026-12-11 | setup | Contracts (rule JSON + parse/solve signatures) are agreed before anyone builds | Lets all three work in parallel against stubs
2026-12-11 | setup | Organisers' kit at the repo root, read-only except planner/ | The kit's Dockerfile, tests and paths expect that layout
2026-12-11 | setup | Service builds on the kit's skeleton (stdlib HTTP server), not FastAPI | It already speaks the interface; no extra dependency
2026-12-11 | setup | The kit stays in the repo until 2026-12-12 23:59, then gets removed (incl. git history) before publishing | Requested by Iram; see AGENTS.md
