# Bonus track B: from a news item to a new rule (demo guide)

**What it does.** Reads the six news items of the kit, decides which ones are a risk for *this* company's purchase
plan and why, drafts inquiries to the suppliers who could help (drafts only, never sent), reads the prepared supplier
replies, and turns every constraint in them into a rule proposal in our contract's JSON (`CONTRACT.md` §2). The planner
approves each one in the chat, and the service re-plans with it. A reply with nothing in it is flagged as such.

## Run it

```bash
python service/server.py                       # then open http://localhost:8000 → tab "Supplier news"
python bonus_work/track_b/pipeline.py          # the same as a markdown report (--json out.json for everything)
python bonus_work/track_b/test_track_b.py      # 19 offline checks
```

No key needed: without `OPENAI_API_KEY` everything runs on the deterministic reader. With a key (and
`TRACK_B_OFFLINE` not `1`), news and replies go to an OpenAI model (`TRACK_B_MODEL`, default `gpt-4.1-mini`) with
Structured Outputs on the contract's own rule schema. Every rule the model returns must pass `validate_rule` against
`db.sqlite`; if a call fails or returns an invalid rule, that item falls back to the deterministic reading.

## Demo script (3 minutes)

1. **Open "Supplier news".** Summary on top: 1 risk, 6 drafts, 11 proposals, nothing useful from Siamelle.
2. **News and risk.** The coconut drought is **high**: it names three products we buy (Coconut Chips, Coconut Water,
   Coconut Milk), and Lotavana supplies all three from Thailand. The numbers show why it matters: the basic plan buys
   8,219 coconut units from Lotavana. It also notes a data gap (Mekoralis has no country in the data, so we cannot tell
   if it is hit). Olive oil is only **watch** (the price rise starts in April, and README's month rule puts week 13 in
   March); Vendimora is our retailer but gives no number. Cocoa (no cocoa products), packaging rules (2030) and German
   retail sales are **not relevant**.
3. **Inquiries.** One draft per supplier, tailored: Lotavana is asked about quantities and prices, current sellers
   (Brenkhof, Mekoralis, Castorella) whether they can deliver more, the others whether they can offer the product at
   all. Siamelle is marked "same country, unlikely to help". Addresses are placeholders; nothing is sent.
4. **Replies.** Five replies give constraints; Siamelle's gives nothing useful (no coconut products, an out-of-plan
   shampoo, "as usual"), and the system says so.
5. **Proposals.** Show B5 (Lotavana: max 3,000 coconut units in total until end of March). Its card says the basic plan
   breaks it (8,219 > 3,000). Click **Propose in chat**, then **Approve**: the rule is active (tab "Active rules", stored
   as JSON with the quoted sentence as `source`). Point at B8: Mekoralis is "closed in the first half of February", no
   exact dates, so the proposal asks the planner to confirm the reading (weeks 5–6) instead of guessing.

## What it found in the kit's replies

| # | Supplier | Rule | Contract type |
|---|---|---|---|
| B1 | Brenkhof | Coconut Milk 1.52 EUR (was 1.44) for orders from 1 Feb = week 5 | `data_change` price |
| B2 | Brenkhof | Coconut Milk in multiples of 400 (trays) | `multiple_of` |
| B3 | Brenkhof | Maintenance closure 25 Jan – 7 Feb → no orders weeks 4–5 | `line_max` 0 |
| B4 | Castorella | Coconut Water at most 1,500 per week (min 750 and price confirmed = data) | `sum_limit` per week |
| B5 | Lotavana | At most 3,000 units of the three coconut products in total until end of March | `sum_limit` |
| B6 | Lotavana | Coconut prices +6 % for orders from week 5 | `data_change` price_pct |
| B7 | Mekoralis | Coconut Chips at most 2,500 per month | `sum_limit` per month |
| B8 | Mekoralis | Closed for Tet "first half of February" → weeks 5–6, **asks to confirm** | `line_max` 0 |
| B9 | Mekoralis | New: Coconut Water 1.58 EUR, min 1,000, lead time 5 weeks | `data_change` lane |
| B10 | Wiszelka | Winter break 15–28 Feb, no orders → weeks 7–8 | `line_max` 0 |
| B11 | Wiszelka | New: Coconut Milk 1.49 EUR, min 2,000, lead time 4, first order week 3 | `data_change` lane + `line_max` 0 weeks 1–2 |

Dates follow the contract's calendar helpers (`rules.week_of_date`, `rules.weeks_overlapping`: a closure blocks every
week it touches; "accept no orders" / "closed" = order weeks, `docs/RULE_MANUAL.md`).

## How it works

| File | Step |
|---|---|
| `world.py` | Loads `db.sqlite`, the news and the replies; normalises countries (`"TH"` → Thailand). Paths: `TRACK_B_DIR`, `DB_PATH`. |
| `news.py` | Risk = exposure (our products / raw material / retailers) × origin (a supplier's country) × impact (less supply, prices) × timing (inside weeks 1–13?). Adds the basic plan's exposure in units. |
| `inquiries.py` | Drafts per supplier: exposed / current seller / possible new source. |
| `replies.py` | Sentence-by-sentence reader with a product context ("this product"); patterns for caps, prices, percentages, pack sizes, closures, new-product offers, first order week, confirmations, "we do not make", out-of-plan statements. |
| `track_b_llm.py` | Optional OpenAI path (named so it never clashes with service/llm.py) (urllib, no new dependency), validated and with fallback. |
| `pipeline.py` | Runs it all; adds `impact` per proposal by grading the basic plan with the kit's checker (`rules.check_plan`). |

Service: `GET /bonus/b` (the whole result) and `POST /bonus/b/propose {"id": "B5"}` (makes it the open proposal; the
usual `POST /approve` activates it). The graded calls are unchanged; `/message`, bonus A and bonus B share `propose_ops()`.

## Limits (say them in the demo if asked)

- The solver is still the stub, so approving a rule does not change the plan yet. The `impact` line shows what the
  rule would force (graded with the checker). Once the real solver lands, the re-plan works with no change here.
- The offline reader knows common phrasings, not all of them (one reworded reply is in the tests). The OpenAI path is
  the general one; it is untested until we get a key.
- It reads `bonus/b_external_signal/` from the kit. When the kit leaves the repo (AGENTS.md), point `TRACK_B_DIR` at
  wherever the news and replies end up, or the tab shows an error.

## Our own reply test set (slice 4)

`corpus/reply_corpus.py`: 30 supplier replies we wrote ourselves (not the kit's), labelled with the contract rules they
should give: caps per week / month / in total, prices absolute and in %, pack sizes, closures by date, new products,
several constraints in one email, replies that must give a question, and replies with nothing useful. Half are `dev`
(may be looked at while improving a reader), half `holdout` (only scored, never used to tune wording).

```
python bonus_work/track_b/eval_replies.py                  # offline pattern reader, no key
python bonus_work/track_b/eval_replies.py --reader parser  # the real parser (reply attached as .eml), needs the key
python bonus_work/track_b/eval_replies.py --reader llm     # track B's own OpenAI path, needs the key
```

Rules are compared by meaning (the checker checks they produce), not by JSON spelling.

Baseline 2026-12-12, offline pattern reader: **dev 15/15, holdout 8/15**. The gap is the point: the patterns were
written against the kit's six emails (and the dev half), and they miss half of the unseen wordings ("at the most",
"8% more expensive", "full boxes only", a price + minimum + lead time spread over one sentence, a per-week cap with a
start date). That is why replies should go through the real parser, with the patterns only as the offline fallback.

## News finder (searches real news itself)

`news_finder.py` builds search terms from the company's own data (each supplier country x the main ingredient of what
we buy there, weighted by plan spend; "<input> prices" for the biggest inputs; transport routes), fetches headlines from
a free keyless service (Google News' public RSS by default, GDELT with `--source gdelt`), drops duplicates and old items,
and runs the same risk check as the kit's news. The result is saved to `data/found_news.json` for an offline demo.

```
python bonus_work/track_b/news_finder.py --queries   # the search terms, no network
python bonus_work/track_b/news_finder.py --fetch     # search now, save the snapshot (run this on a normal network)
```

In the UI: "1b · News found by searching" with a "Search the news now" button (`POST /bonus/b/find`; the saved
snapshot is served at `GET /bonus/b/found`). A search that fails everywhere never replaces the
saved snapshot. Not used by the graded calls.
