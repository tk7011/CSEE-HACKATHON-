# Where the parser wins and loses points

Source: `INTERFACE.md` section 4 and `tests/scoring.json`. Each turn of a test case gives at most 1 point.
The score is the sum of the points divided by the number of turns. The long case (10 turns) counts 15% of the total.

## The scoring table

| Situation | Points |
|---|---|
| A proposal was expected, and the plan obeys the basic constraints and the new rule | 0.7 × (active rules obeyed ÷ active rules) + 0.3 × cost score |
| The plan breaks the new rule or a basic constraint | **−0.5** |
| A question, data gap or decline was expected and given, and the text names the cause | **1** |
| The same, but the text does not name the cause | 0.5 |
| A question or decline, although the rule is clear and possible | **0** |
| A proposal, although a question or decline was expected | 0 if the plan is what the planner wanted, else **−0.5** |
| A reply of the wrong non-proposal type (e.g. decline where a question was expected) | 0 |
| The turn with the planner's answer, after a proposal instead of the expected question | 0 (skipped) |
| The plan changes before the approval | −0.5 |
| A call fails, takes longer than 5 minutes or breaks the interface | 0 for this turn **and the rest of the case** |
| A turn that hasn't started when the team's 120 minutes are over | 0 |

**Cost score:** 1 if the plan costs at most 1% more than Spherecast's reference plan, falling in a straight line to 0 at 10% more.
It only counts when the plan obeys all active rules.

**Naming the cause (`mention`):** the reply text must contain one word or phrase from each group the case lists, as a whole word.
Case doesn't matter; `-`, `_` and spaces count alike inside phrases; simple plurals and endings (-s, -es, -ed, -ing) are accepted.
Use the exact names from the database (supplier, product, category, warehouse) in every question and data gap.

## What this means for the parser

| Mistake | Cost | How to avoid it |
|---|---|---|
| Asking when the rule was clear (one reasonable reading) | 0 instead of up to 1 | Ask only when two readings give different plans, or the rule clashes with an active rule |
| Proposing when a question was needed, with the wrong reading | −0.5 | Detect real ambiguity and conflicts in code, not by feel |
| Right question, but without the product/supplier/value name | 0.5 instead of 1 | Always put the exact database names of the cause in the text |
| Wrong name → id match (e.g. missing that "TH" = Thailand) | wrong plan, −0.5 | Match names in code against the database, never trust ids from the LLM |
| Missing the relevant sentence in a document | wrong or empty rule | Extract with the planner's instruction as context; keep the quoted sentence |
| A crash, or a call over 5 minutes | 0 for the rest of the case | Catch every error; keep LLM calls few and bounded |
| A data gap the rule needs, guessed instead of reported | −0.5 | Check every value a rule depends on before proposing |

## Example cases by expected answer

| Expected | Cases |
|---|---|
| proposal | ex-01 to ex-10, ex-12 turn 1 and 3, ex-13 turn 2, ex-14, ex-15, ex-16, ex-17 |
| question or data_gap | ex-11 turn 1 (missing country of Mekoralis, products with suppliers in two countries) |
| question | ex-12 turn 2 (30-day maximum vs active 45-day snack rule) |
| decline or question | ex-13 turn 1 (90 days for every product is impossible) |
