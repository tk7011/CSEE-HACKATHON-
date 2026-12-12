# Presentation outline (draft)

~10 slides, ~7 minutes + live demo. One message per slide. Numbers come from `EVALUATION.md` on the final commit.

1. **Title** — team name, one line: "A planner's rules in plain language → a purchase plan that obeys them."
2. **The problem** — a purchase plan for 30 products, 6 suppliers, 2 warehouses, 13 weeks. The optimiser knows
   prices and lead times but not the rules in people's heads, emails and PDFs ("Wiszelka closes weeks 4–6",
   "45 days of cover for Thai products"). Today someone fixes the plan by hand every week.
3. **What we built** — chat → one of four answers (proposal / question / data gap / decline) → approve → new plan.
   Screenshot of the chat UI (`ui-screenshots/` in the project files).
4. **Architecture** — diagram: UI → service (6 calls) → parser (OpenAI, structured output) → rule JSON (validated)
   → solver (CP-SAT) → plan + explanation. Point: **rules are data**, no code per rule.
5. **Why it's trustworthy** — never guesses missing data (data gap), re-solves to tell a clash from an impossible
   rule, plan changes only after approval, every call has a deadline and a safe fallback answer.
6. **Live demo** — `docs/DEMO_SCRIPT.md` (5 rules: easy, file, data gap, conflict, impossible).
7. **Evaluation** — examples vs **reworded** score (the reworded set predicts the final test), failed calls = 0,
   time per turn inside Docker 4 CPUs. Chart: score per commit from `eval/score_log.jsonl`.
8. **Where it fails** — top 2–3 failure causes from `EVALUATION.md` §4, honestly.
9. **Key decisions** — 3–4 from `DECISIONS.md` with the reason: solve inside `/message`; conflict → question via
   second solve; days → units with the README definition; stdlib service for fast start.
10. **Bonus** (if built) — Track A unwritten rules with evidence counts; Track B news → inquiry → rule.
11. **Limits and next steps** — rule types the checker can't grade; LLM latency; what we'd do with a week more.

Speaker split: _fill in_ (every member must be able to explain the code: see `docs/CODE_WALKTHROUGH.md`).
