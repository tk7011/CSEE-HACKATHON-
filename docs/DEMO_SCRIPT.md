# Demo script (draft)

**Goal:** in ~5 minutes show that a planner talks in plain language and the system answers with exactly one of the
four answer types, never guesses, and changes the plan only after approval. Five rules, in an order that tells a
story: easy → file → missing data → conflict → impossible.

> [!IMPORTANT]
> Draft, written while parser and solver are stubs. **Rehearse with the real parts** and fix the wording to what
> actually works. Each turn takes one model call plus one solve (~1 min on 4 CPUs today), so either run the demo on a
> fast machine or pre-record a fallback video of the same script. Our own wordings are used on purpose, not the
> example cases' sentences: the jury should see that the system generalises.

Setup: `docker run … team` (or `python service/server.py`), open `http://localhost:8000/`, click **Reset** twice.

| # | Planner types | Expected answer | What to point at |
|---|---|---|---|
| 0 | _(nothing)_ | Basic plan in the grid, total cost | "This is the plan without any of the planner's rules: cheapest, but blind to how the business works." |
| 1 | `Snacks need at least 45 days of cover in both warehouses.` | **proposal** → Approve | Days are turned into units with the README's own definition; snack lines in the grid change, cost goes up, the rule appears under Active rules as JSON (**rules are data**). |
| 2 | Attach `examples/documents/operations_meeting_notes.txt`, type `Notes from Monday's ops meeting. Please apply what was decided about Siamelle.` | **proposal** → Approve | The decision is buried in the notes among other topics; the system pulls out only that one rule. (Level 3: attachments `.txt/.eml/.csv/.pdf`.) |
| 3 | `Anything sourced from Thailand gets 45 days of safety stock.` | **data_gap** naming *Mekoralis Trading* and *country* | The data has no country for Mekoralis. The system names the missing value instead of guessing (a guess scores −0.5). |
| 3b | `Mekoralis Trading is a Vietnamese company.` | **proposal** → Approve | The answer completes the open rule; the fix is stored as a data change, also as data. |
| 4 | `Never hold more than 30 days of stock of anything.` | **question** naming the 45-day snack rule (R1) | Both rules can't hold. The system re-solves to tell a *clash* (question) from an *impossible* rule (decline), and offers the options. |
| 4b | `Keep the snack rule; the 30-day cap is for everything else.` | **proposal** → Approve | Scope narrowed by the planner; both rules active. |
| 5 | `Hold 90 days of stock for every product.` | **decline** with the reason | Impossible on its own (capacity / shelf life). Nothing becomes active; the plan didn't change. |
| 6 | Click **Reset** | Basic plan again | `/reset` restores the data byte for byte. |

**Check the expected answers before the demo.** Turns 1, 3/3b, 4/4b and 5 mirror the meaning of ex-12, ex-11 and
ex-13; turn 2 mirrors ex-10. If a step misbehaves in rehearsal, swap in another rule of the same answer type rather
than demoing a failure.

## Bonus moments (if time, ~1 min each)

- **Track A** (_once built_): "From two years of planner overrides we found three unwritten rules" → show evidence
  counts → the planner approves one → it becomes an ordinary rule.
- **Track B** (_once built_): a risky news item → drafted supplier inquiry → the reply → a proposed rule.

## Lines to have ready

- "Why CP-SAT and not the LLM for the plan?" — the LLM only translates words into rule JSON; the optimiser
  guarantees every rule holds and the cost is minimal. An LLM can't promise either.
- "What if the model is down?" — every call has a deadline; on failure the system asks the planner to repeat the
  rule (a question costs at most that rule; a crash would cost the rest of the conversation).
