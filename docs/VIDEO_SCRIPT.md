# Video script (5 minutes)

The organisers asked for a 5-minute video as the presentation. This script follows the README's order, so the video
and the repo tell the same story. Times are targets; cut the waiting in the demo while editing.

| Time | On screen | Said (roughly) | Who |
|---|---|---|---|
| 0:00–0:25 | Title + the plan grid in the UI | "A purchase planner knows dozens of rules that live in their head and in emails: a supplier closes, a warehouse is under repair, snacks need more cover. The plan software ignores them. We built a chat where the planner just says the rule, and the plan follows it." | Iram |
| 0:25–0:40 | The four answer chips (proposal, question, data gap, decline) | "Every message gets exactly one of four answers. We propose only what is clear; otherwise we ask, name the missing data, or decline with the reason. We never guess." | Iram |
| 0:40–2:10 | **Live demo** (sped up) | see "Demo turns" below | Iram |
| 2:10–3:15 | Parser slides: the spine (read → check → agents → answer), then the 7 agents | "The model only reads: it fills a fixed form with names, numbers and the exact quote. Code checks every value against the planner's words and our data. For the hard questions, which weeks, who counts as 'outside the EU', replace the old rule or keep both, numbers in words, a file value that differs from our data, we use seven small agents, and code accepts an answer only if it can verify it. No word matching anywhere, because the final test rewords everything." | Taha |
| 3:15–4:00 | Solver slides: progressive repair, the 15.90% → 5.24% chart, the 90-days capacity diagnosis | "The solver is CP-SAT. Instead of starting from scratch it repairs the previous plan step by step, which cut the cost gap from 15.9% to 5.2%. Every plan is checked against every rule before the planner sees it, and when a rule can't fit, like 90 days of stock, it says why and offers a verified alternative." | Yassine |
| 4:00–4:30 | Results slide | "On 52 new test cases we never developed on, the full system in Docker with 4 CPUs got all 86 turns right, with zero failed calls, in 88 of the 120 minutes. On the organisers' examples and three rewordings each, 128 of 132." | Taha |
| 4:30–4:50 | Bonus tabs in the UI: "Found in the log", "Supplier news" | "Two bonuses: we mined two years of planner overrides for rules nobody wrote down, like Mekoralis only in multiples of 500, and we turn risky news into supplier inquiries and rule proposals. Nothing is activated without the planner's approval." | Iram |
| 4:50–5:00 | Repo link + team | "Rules in plain words, a verified plan out. Thank you." | all |

## Demo turns (0:40–2:10)

Run the container with a short solve cap so recording is quick (`-e SOLVE_TIME_LIMIT_S=10`), open
`http://localhost:8000/`, reset. Rehearse each turn once; if one misbehaves, use another rule of the same answer type.

| # | Planner types | Expected | Point at |
|---|---|---|---|
| 1 | `Snacks need at least 45 days of cover in both warehouses.` | proposal → Approve | the source quote, the plan grid changes, the rule appears as JSON |
| 2 | Attach a CSV/notes file + `Apply what was decided.` | proposal | only the rows in force; the note on rows left out |
| 3 | `Anything sourced from Thailand gets 45 days of safety stock.` | data gap | "Mekoralis Trading has no country", never guessed |
| 4 | `Never hold more than 30 days of stock of anything.` | question | names the 45-day snack rule, offers the choices |
| 5 | `Hold 90 days of stock for every product.` | decline | the reason with numbers; nothing changes |
| 6 | Undo a change in the history | proposal | git-like history: the difference, ready to approve |
