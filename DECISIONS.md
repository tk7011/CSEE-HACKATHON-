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
2026-12-11 | Iram | CONTRACT.md v0.3: extensions P1-P10 adopted (sum_limit.per, stock_min.at/cover_weeks, line_max.week_basis, lost_sales_max.max_share, stock_value_max, surcharge, relative data changes, calendar helpers, min_lost_sales, wider conflict checks) | The final test can only grade through checker.py's checks; v0.3 covers all of them. Analysis: docs/contract-v0.3/PROPOSAL.md
2026-12-11 | Iram | D2: stock_value_max values stock at each product's lowest purchase price; ask if the planner names another basis | The checker takes unit values from the case; this is the README's remaining-stock basis
2026-12-11 | Iram | D3: a closure blocks every week it touches (rules.weeks_overlapping "any_day") | An order placed in a partly closed week could not be taken
2026-12-11 | Iram | D4: cover_weeks sets no minimum in week 13 | Nothing is forecast after the plan
2026-12-11 | Iram | D5: a lost-sales limit below the unavoidable lost sales (rules.min_lost_sales) gets a question offering the first possible week | A wrong proposal scores -0.5; ex-13 accepts a question for an impossible rule
2026-12-11 | Iram | D6: relative changes round prices to 6 decimals, demand to whole units, capacity and shares down | Deterministic, matches ex-15 (40% of 86,000 = 34,400)
2026-12-11 | Iram | D7: a conflict means two rules cannot both hold; a stricter or looser rule of the same type is a proposal and both stay active | Brief: "If both cannot hold, the system asks"; it replaces only when the planner says so
2026-12-11 | Iram | D8: a rule that only acts after week 13 is a proposal that changes nothing, said in the text | Such a plan obeys the rule
2026-12-11 | Iram | docs/RULE_MANUAL.md: plain-language guide to every rule type, usable in the parser prompt | One reference for people and the LLM
2026-12-11 | Iram | CONTRACT.md v0.4: JSON Schemas (shared/schema/, incl. OpenAI strict + per-type fallback), wire vs stored form, rule label + source, never-reused ids + history + undo, batch proposals, withdraw, names table, describe() templates, conversation fixtures (22) and 99 rewordings | Makes the parser's output machine-checkable and covers the conversation turns the 17 cases don't
2026-12-11 | Iram | The LLM returns every schema key (unused ones null); the rule store drops the nulls (rules.normalize_rule) | OpenAI strict mode requires all keys; stored rules stay short and v0.3-compatible
2026-12-11 | Iram | A batch where one part needs a question asks about that part only and keeps the clear rules in pending.draft_ops | /message can return only one answer type; the answer then completes everything in one proposal
2026-12-11 | Iram | "Never mind" on an open proposal = decline with cause.kind "withdrawn" | Decline means "no rule becomes active", which is exactly what happens
2026-12-11 | Iram | A month name uses the README month rule (April = no plan week); explicit closure dates use the overlap rule (1-30 April blocks week 13) | Both follow the README; dates are about days the supplier is closed
2026-12-11 | Iram | Document value differs from the data: propose it if the planner says to use the document, else ask naming both values | An unneeded question scores 0; a silent overwrite is a guess
2026-12-11 | Iram | jsonschema is a dev-only dependency of shared/tools/validate_conversations.py (skipped if missing); the service does not need it | Keeps the image unchanged
2026-12-11 | Iram | CONTRACT.md v0.5 adopts the independent review's recommendations (docs/contract-review.md) | Each one follows the official docs; details below
2026-12-11 | Iram | No plan with the active rules but one without them = conflict → question naming the active rules; no plan even alone → decline | INTERFACE.md §2: "question: … it conflicts with an active rule"; "decline: … the rule is impossible"
2026-12-11 | Iram | A ">=" total counts only weeks in which an order of its selection can still arrive by week 13 | README: "Every order must arrive by week 13"; otherwise "order from X every week" is falsely impossible and a decline scores 0
2026-12-11 | Iram | New rule type cost_max (total plan cost) | checker.py has a cost_max check; INTERFACE.md: the checker knows more check types than the examples use
2026-12-11 | Iram | New relative kind lead_time_delta; supplier-wide lead times skip lanes whose lead time is missing | "Code does the arithmetic" (v0.3); README: never guess a missing value
2026-12-11 | Iram | A new supplier not in the data → data_gap (order cost missing); unknown name → question; "only from X" where X doesn't sell it → question; stock total across warehouses → ask, then decline | README "Imperfect Data" and INTERFACE.md §2 answer types
2026-12-11 | Iram | A supplier filter on stock_min / stock_max_on_arrival / lost_sales_max / stock_value_max is invalid; list the products | It was silently ignored, so the rule applied to every product
2026-12-11 | Iram | Basic plan stored in service/cache/ keyed by the hash of db.sqlite; solved at startup only if the data differs | /health in <1 s instead of 1–4 min of solving against a 5-minute limit; the planner is deterministic, so the file equals a fresh solve
2026-12-11 | Iram | solve() runs in a long-lived worker process with a hard deadline; parse() runs with a thread timeout; /message budget 270 s | A hung or out-of-memory solve can be killed and becomes a decline instead of a timeout that zeroes the rest of the case
2026-12-11 | Iram | /reset copies the original file over db.sqlite (temp file + rename) | Restores values and added tables byte for byte; readers never see half a file
2026-12-11 | Iram | The solver aims for ≤ 60 s per solve in Docker (4 CPUs); the clash-or-impossible second solve is capped at 60 s | ~66 turns in 120 minutes, and one /message can need two solves inside its 270 s budget
2026-12-11 | Iram | Contract changes come as PRs that Iram reviews before merge, never as silent rewrites of CONTRACT.md or shared/ | Iram owns the contract; the other roles build against it
2026-12-12 00:55 | Taha | Parser: the LLM fills one table per message, one row per rule (kind of limit, product/supplier/warehouse names as said, weeks, number + unit, exceptions, quoted source sentence, "unclear about"); code then turns names into ids and validates | One OpenAI strict structured-output call is cheap and testable; names (not ids) from the LLM are checked against the data by code, so a wrong id can't slip through
2026-12-12 00:55 | Taha | Parser keeps the exact quoted source sentence (and file) for every rule, so the UI can highlight it in the PDF/email/notes | The planner (and the jury) can see where each rule came from: trust and audit, at no extra LLM cost
2026-12-12 00:55 | Taha | Parser: the LLM gives signals, code makes the final answer type by fixed rules: AI flagged a real double meaning → question; a name matches nothing → question; a needed value is empty or wrong → data_gap; a clash with an active rule → question; the solver finds no plan → decline; none of these → proposal | The decision is reproducible, explainable and testable without API calls; the LLM's confidence alone is not trusted
