# Code walkthrough

A 15-minute tour so that every team member can explain the code to the jury (the rules require it). Follow one
message through the system, then read the parts in this order. Line numbers drift; search for the function names.

## One message, end to end

```
browser (ui/index.html)
  └─ POST /message {"text", "files"}                       service/server.py  Handler.do_POST
       └─ handle_message()                                 service/server.py
            ├─ decode_files()        base64 → bytes
            ├─ parse(text, files, active_rules, db, pending, history)   parsing/parse.py   (≤ 110 s, thread timeout)
            │     └─ OpenAI via service/llm.py chat_json()  (structured output against shared/schema/parse_result.openai.json)
            │        → ParseResult {"type", "text", "ops", "cause", "pending"}            CONTRACT.md §3
            ├─ type != proposal → store `pending`, answer question / data_gap / decline
            └─ proposal:
                 ├─ State.apply_ops()   active rules + the ops = candidate rules (validate_rule on each)
                 ├─ run_solve()         solve(candidate, db, time_limit) in a worker process   solver/solve.py
                 │     → SolveResult {"status", "orders", "cost", "reason", "rule_effects"}  CONTRACT.md §4
                 ├─ infeasible → conflict_question(): solve the new rule alone (≤ 60 s)
                 │     ok alone  → question naming the clashing active rules
                 │     not ok    → decline (impossible)
                 └─ ok → keep as the open proposal, answer "proposal"
POST /approve → handle_approve(): candidate becomes active, plan = its solution (instant, no solve)
GET  /plan    → plan of the ACTIVE rules only;  GET /rules → the active rule JSON;  POST /reset → restore_db()
```

## The parts

| Part | File | What to be able to say |
|---|---|---|
| Interface | `INTERFACE.md` (kit) | Six calls, four answer types, 5 min per call, one failed call zeroes the case. |
| Contract | `CONTRACT.md`, `shared/rules.py` | **Rules are data.** 11 rule types; every accepted rule is JSON that passes `validate_rule()`. `rule_to_checks()` turns a rule into exactly the checks the kit's checker grades, so we can grade ourselves (`check_plan()`). `days_to_units()` holds the README's days-of-stock definition in one place. |
| Plain-language rules | `docs/RULE_MANUAL.md` | What each rule type means and when to ask or decline. Also goes into the parser prompt. |
| Service | `service/server.py` | Never crashes a call: every endpoint catches its errors and still returns a valid answer type. Budgets: `/message` 270 s, `parse` 110 s, `solve` ≤ 120 s. Solves inside `/message` so `/approve` is instant and impossible rules become declines. |
| Solver process | `service/solve_worker.py` | `solve()` runs in a separate long-lived process that can be killed at its deadline; a hang or out-of-memory becomes a decline instead of a timeout. |
| Fast start | `service/basic_plan.py`, `service/cache/` | The basic plan is cached by the data's hash, so `/health` is 200 in about a second instead of a minute of solving. |
| Reset | `server.py` `restore_db()` | Copies the original file back (temp file + rename): data and added tables restored byte for byte. |
| OpenAI access | `service/llm.py` | One place for model names (`MODELS`, env-overridable), key only from `OPENAI_API_KEY`, retry with backoff on 429/5xx, fallback model, hard deadline, `fallback_answer()` = a safe question. |
| Parser | `parsing/parse.py` | _Taha: fill in once written._ Message + files + active rules → one ParseResult. Resolves names to ids, checks the data (data gaps), asks when unclear. |
| Solver | `solver/solve.py`, `planner/planner.py` | _Solver owner: fill in._ Kit planner = CP-SAT cost model (orders, stock, capacity, lead times). Each rule type adds one block of constraints, written beforehand. |
| Chat UI | `ui/index.html` | One static page served at `GET /`; uses only the six calls (+ `/ui/names.json`). Grid shows plan changes since the last plan. |
| Evaluation | `eval/run_eval.py`, `EVALUATION.md` | Examples + 51 reworded cases; logs every run; prints which wordings fail. |
| Freeze check | `eval/freeze_check.py`, `docs/FREEZE_CHECKLIST.md` | Clean clone → docker build → the exact final-test run → `/health` → tests. |
| Decisions | `DECISIONS.md` | Every choice with its reason, append-only. |

## Questions the jury may ask

- **Why not let the LLM write the plan?** It can't guarantee every rule holds or that the cost is minimal; CP-SAT can.
  The LLM only translates language into rule JSON, which is then validated.
- **How do you avoid hallucinated rules?** Structured output against a JSON Schema, then `validate_rule()` against
  the data; names resolve to ids from the database; missing values give a data gap.
- **What happens when two rules clash?** No plan with both → solve the new rule alone → possible alone means a clash
  (question naming the active rule), impossible alone means decline.
- **What if the model or the solver hangs?** Deadlines everywhere; the answer becomes a question or decline, never a
  failed call.
