# Every place the parser asks: is the question really needed?

Decided by Taha 2026-12-12 13:12 (see DECISIONS.md 13:15): the 1-in-3 principle; try harder first for A1, A3, A4, A6, A7 (slice 3); keep A2, A5, A9–A12; B5 = ask with the lead-time map; 8e skipped, name-linking step open.

## The rule we judge by

Per turn: a right proposal earns up to **+1**, a wrong proposal costs **−0.5**, a question earns **0** when it
wasn't needed and **+1** when the case expects it. So for a rule that IS clear, proposing beats asking as soon as
we're right more than a third of the time (1.5·p − 0.5 > 0). A question is only the best answer when the
planner's input truly doesn't contain the answer, or the case expects us to ask (data gaps, conflicts, impossible).

**"Try harder first"** = before asking, use what we have: a targeted repair with the exact problem, the data, the
active rules, the message's own context. Only if that still leaves two real readings do we ask.

## A. Questions the parser asks today

| # | When | Example | Really unclear? | Try harder first | Proposal |
|---|---|---|---|---|---|
| A1 | The model found **no rule** | "thanks!"; a rule phrased as small talk ("we'd love Hamburg to never go below 20 days of snacks") | Sometimes. "thanks!" yes; small talk with names and numbers no | If the message has a number or a known name: one repair "the message likely states a rule, look again" | Repair once when there's rule material; else ask |
| A2 | A **quote or number not found** in the input, still after the repair | The model keeps quoting words that aren't there | Rarely the planner's fault: our model is confused | Nothing stronger than astra; we could retry with the problem stated more plainly | Keep the question, but say what we read |
| A3 | A **name not in the data** | "Brenkhoff Gmbh"; "Kokoya Ltd" | Mixed: a typo (no), a new supplier (it's a data gap), a product we don't sell (ask) | Repair with the closest real names: the model picks one, or says "new" → data_gap | Repair first; ask only if the model still can't place it |
| A4 | A name with **several matches** | "coconut" → Coconut Chips, Water, Milk | Often **not**: "coconut products" means all three (ex-14); "the oat drink" when there's only one oat drink is clear | Use context: plural / "all" / "products" → all matches; a size or unit → that one | Decide by context in code + repair; ask only if two readings remain |
| A5 | A **number missing** | "We need more safety stock for drinks" | **Yes**: the planner didn't say how much, and we must never invent it | — | Keep the question (name what's missing) |
| A6 | **Which active rule** is meant (unknown or missing target) | "Remove the closure rule" with two closures active | Only if two rules fit | Code matches the message against the active rules' names, suppliers, weeks: exactly one fits → use it | Match in code first; ask only if 2+ fit |
| A7 | **Replace or add?** (the model says add, the planner talks about change, and an active rule of the same type overlaps) | "Change of plan: no orders from Castorella in weeks 3 to 5" with R1 = Castorella weeks 2–4 | Often **not**: same supplier, same type, "change of plan" → replace | Same type + same products/suppliers + change words → replace; only a partial overlap is unclear | Replace when the scope is the same; ask only for partial overlaps |
| A8 | An **answer to our own question** (pending) | "Apply the rule exactly as I wrote it." | No: this is the follow-up flow | Slice 3 builds it | Not a real question once slice 3 is done |
| A9 | An **unreadable file** | A scanned PDF with no text | **Yes**: we can't read it, and guessing what it says is the worst option | — | Keep |
| A10 | The row judge says **unsure** | Status "phase 2" with no hint in the message | Rarely, by design | Already a narrow task with a retry | Keep |
| A11 | An **internal error** | A bug in our code | Our fault, not the planner's | Fix the bug | Keep as the last safety net (never crash) |
| A12 | **OpenAI down** (Iram's fallback) | Timeout, rate limit | Not about the rule | The service retries; the backup model is tried | Keep |

## B. Questions and other answers planned for slice 3 (mostly expected by the test)

| # | When | Example | Expected by the test? | Proposal |
|---|---|---|---|---|
| B1 | A **data value the rule needs is missing or wrong** | "products from Thailand" while Mekoralis has no country | **Yes**, `data_gap` (ex-11) | Keep: it scores +1 when it names the value |
| B2 | **Two readings that give different plans** | "from Thailand": any supplier there (9 products) or only there (6)? | Yes (ex-11 accepts it) | Ask only if the checks differ (decided 04:05); readings with their products as options |
| B3 | A **conflict** with an active rule | max 30 days vs snacks ≥ 45 | **Yes**, `question` (ex-12) | Keep; name the rule, ideally with priced options later |
| B4 | **Impossible** | 90 days for every product | **Yes**, `decline` or question (ex-13) | Keep; decline with the numbers |
| B5 | Lost-sales limit too strict (D5) | "no lost sales on drinks" in weeks 1–2 | Iram's D5 says question | Question with your lead-time map; or propose "from the first possible week" (to discuss) |
| B6 | **A document's value differs from the data**, only mentioned in passing | email says €1.20, data €1.05 | Contract says question | Keep for "in passing"; propose when told to use the document |
| B7 | A **stock total across both warehouses** | "never more than 5,000 drinks in total" | Contract: ask, then decline | Keep (the checker can't express it) |

## Decisions needed from Taha

1. The rule itself: propose when we're more likely than 1 in 3 to be right; ask only when the input lacks the answer
   or the test expects a question?
2. A1, A3, A4, A6, A7: "try harder first" as proposed in each line?
3. A2, A5, A9–A12: keep as they are?
4. B5: question with the lead-time map, or propose "from the first possible week"?
5. Review item 8e (the quote must contain the rule's name): keep skipped (the names check over the whole input covers
   it in general)?
