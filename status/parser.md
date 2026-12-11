# Status: Taha (parser)

**Updated:** 2026-12-12 00:35 by Claude (for Taha)

## Now
- Designing the parser (brainstorming): LLM extracts, code decides. Read contract v0.5 and `docs/RULE_MANUAL.md`.

## Done (since last update)
- `docs/parser/scoring.md`: where the parser wins and loses points.
- `docs/parser/io.md`: parser inputs and outputs (to update to contract v0.5: `pending`, `history`, `ops`).

## Last score
`Examples –, reworded –` (parser not started; the stub answers from fixtures).

## Blocked / Requests to the other roles
- **Service (Iram):** try a solve when the parser returns a `proposal`, before answering. No plan → `decline`; no plan
  only together with an active rule → `question` (contract §5 already describes this; please confirm the service does it
  at `/message`, and keeps that plan for `/approve` so approval is instant).

## Contract change proposal
**Optional `scope.selector`: remember how a scope was chosen, not only the ids.** (additive, for Iram to review)

- **What:** an optional key `selector` inside `scope`. It records the planner's own grouping, for display, audit and
  re-resolving. The solver and the checker ignore it; the ids in `scope` stay the only thing that is planned with.
  ```json
  "scope": { "suppliers": null, "products": [7,8,9,10,11,12], "warehouses": null, "weeks": null,
             "selector": { "category": ["Drinks"] } }
  ```
  Keys (all optional, combined with AND): `category` (list of category names), `supplier_country` (list of country names),
  `product_name_contains` (list of words, e.g. `["coconut"]`), `supplier_names`, `product_names`,
  `warehouse_names` (as the planner said them, after matching to the data).
- **Why:**
  1. **Data fixes:** when a later `attribute` change sets a value (e.g. Mekoralis's country), the rules whose selector
     uses that field can be re-resolved by code (`rules.resolve_selector`) instead of by a new LLM reading.
  2. **Readability:** `GET /rules`, explanations and the chat UI can say "all Drinks" or "suppliers in Thailand"
     instead of id lists. The jury looks at `GET /rules`.
  3. **Conflicts and references:** "the drinks rule" and overlaps between rules are easier to find by selector.
- **Shape change:** `rule.schema.json` (scope gets an optional `selector` object; in the OpenAI strict schema: all keys
  present, `null` when unused), `rules.normalize_rule` / `to_wire` pass it through, `validate_rule` checks that the
  selector resolves to exactly the ids in `scope` (catches LLM mistakes). Nothing else changes; every v0.5 rule stays valid.

## Next
1. Update `docs/parser/io.md` to contract v0.5.
2. Agree the parser design with Taha, then build in slices: level 1–2 rules → documents → gaps/conflicts → replace/remove.
