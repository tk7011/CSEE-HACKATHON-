# Bonus track A: the rules nobody wrote down

**What we did.** We read two years of planner decisions (`suggestion_log.csv`: 635 suggested order lines,
December 2024 to December 2026; 464 accepted, 148 changed, 23 rejected) and looked for habits that recur. Each habit
becomes a rule proposal in our normal rule format, with the rows that support it and the rows that speak against it.
The planner approves or rejects each one in the chat UI. **Nothing found is activated without approval.**

Run it: `python bonus_work/track_a/mine.py` (report) · `python bonus_work/track_a/test_mine.py` (checks) ·
in the UI: tab **Found in the log** (served by `GET /discoveries`).

## What we found

| # | Pattern | For | Against | Years | In weeks 1-13 of 2027? |
|---|---|---|---|---|---|
| D1 | **Mekoralis Trading: every line in multiples of 500 units** ("full pallets only") | 90 | 0 | 2024-26 | Yes → rule `multiple_of` 500, supplier Mekoralis |
| D2 | **Wiszelka Partners: no orders in the third week of February** ("winter break at the supplier") | 9 | 0 | 2025-26 | Yes → rule `line_max` 0, Wiszelka, week 7 (15-21 Feb 2027) |
| D3 | Drinks: about +16% in May to July ("hot weeks ahead", "summer") | 30 | 0 | 2025-26 | No (May-July). Reported, not proposed |
| D4 | Castorella Alimentos: no orders in August ("supplier closed in August", "summer shutdown") | 5 | 0 | 2025-26 | No (August). Reported, not proposed |

Together they explain **126 of the 171** changes and rejections.

**D1, pack size.** All 90 Mekoralis lines that were ordered are multiples of 500, and 82 of them only because the
planner rounded the suggestion up. The software itself suggested a multiple of 500 only 9% of the time, and no other
supplier's lines are rounded. Only 24 of the 82 rounded rows say "full pallets only"; the comment just names the
reason. 1,000 does not fit (41 lines against), so 500 is the pack size.

**D2, winter break.** Every Wiszelka suggestion in the week of 17 Feb 2025 and of 16 Feb 2026 was rejected (2 + 7
lines) and no Wiszelka line was ever ordered in that calendar week. Mapped to 2027 that is plan week 7. *What the log
cannot tell:* whether the break is longer. Wiszelka rarely gets suggestions (the nearest ordered lines are late January
and early March), so we propose the one week we can prove and say so in the proposal; the planner can widen it in chat.

**D3 and D4** are real habits too, but our plan covers January to March 2027 only, so a rule would change nothing.
We show them with their evidence and do not propose them, instead of filling the plan with rules that do nothing.

## What we did *not* turn into rules (one-time decisions)

| Comment | Rows | What the planners did | Why it is not a rule |
|---|---|---|---|
| "truck was full" | 9 | 6 up, 3 down | quantities went both ways; 7 products, 4 suppliers |
| "retailer promotion" | 6 | 5 up, 1 down | an event, not a habit; 6 products, 5 suppliers |
| "asked by sales" | 5 | 5 up | one-off requests; 4 products, 4 suppliers |
| "enough stock" | 5 | 5 rejected | the optimiser already avoids overstock; no common scope |
| "stock count was wrong" | 4 | 3 up, 1 down | a data correction at the time |
| "product on hold" | 1 | 1 rejected | a single row |
| (no comment) | 15 | 7 up, 5 down, 3 rejected | small corrections, no common scope |

## How it decides (generalises, no wording rules)

- Three detectors, one per kind of habit: **pack size** (lines of a supplier rounded to a multiple),
  **closure** (every line of a supplier rejected in the same calendar week or month in several years),
  **season uplift** (a category changed by the same percentage in the same months in several years).
- A habit becomes a proposal only if it shows in **at least 2 different years**, has **at least 5 rows** behind it and
  **at most 10% of the rows against it**. Comments are shown as evidence but never decide anything, so a reworded
  or missing comment changes nothing.
- The tests feed it made-up logs: a one-year strike, a promotion and a contradicted "closure" are not proposed.

## How the planner approves

1. Tab **Found in the log** lists each finding with a for/against bar, the planner's comments, the rows themselves and
   the rule as JSON.
2. **Propose this rule** checks the plan with the rule (the normal solve) and puts it in the chat as a proposal.
   **Not a rule** rejects it.
3. The normal **Approve** button activates it. It then shows under Active rules with
   `source.kind: "suggestion_log"` and its evidence counts (CONTRACT.md §2), and can be removed like any rule.

## Notes for the team

- The miner reads the kit's log when it is there and otherwise uses the stored result
  `bonus_work/track_a/discoveries.json`. That file holds rows copied from the kit's log, so it is part of the
  "remove the kit before publishing" check in AGENTS.md.
- The extra endpoints (`GET /discoveries`, `POST /discoveries/propose`, `POST /discoveries/reject`) are not part of
  INTERFACE.md; the final test never calls them.
