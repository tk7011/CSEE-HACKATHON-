# Parser research notes (2026-12-12, ~30 min sprint)

What others did with LLMs + solvers + rules, and what we take from it. Short on purpose.

| # | Source | What it shows | What we take |
|---|---|---|---|
| 1 | **OptiGuide** (Microsoft Research, used in Microsoft's cloud supply chain) | The LLM does not replace the solver: it turns the planner's question into a change of the solver's input, reruns the solver, and explains the result in plain language. | Same split as ours. Cite it in the pitch: "the architecture Microsoft runs in production". |
| 2 | **OptiMUS-0.3** (Stanford, optimization modeling with LLMs) | Moved *back* from a flexible multi-agent system to a fixed pipeline: the agents' flexibility caused more errors than it helped, and random errors were hard to fix. Main risk: the LLM invents constraints. | **No team of free agents.** A fixed pipeline, with every rule checked by code. Put this in DECISIONS.md. |
| 3 | **NL4Opt / "Holy Grail 2.0"** (NL to constraint models) | Splitting the job (first extract the entities, then the relations, then the model) beats doing it in one step. | Our one-table extraction, then code that resolves and checks. |
| 4 | **Chain-of-Experts, MIRROR, ORThought** (multi-agent OR modeling) | Multi-agent setups help on very complex models but use many tokens; a single well-guided reasoning step can do as well. | Not worth it for us (120-minute budget, small rules). At most: one extra "reviewer" call when unsure. |
| 5 | **CLAM; "Clarify When Necessary"; "Knowing but Not Showing"** | LLMs often notice ambiguity but still answer directly instead of asking. Good systems split it: (1) is a question needed? (2) which question? (3) answer after the reply. | The LLM fills an "unclear about" column, but **code** decides whether to ask. Never trust the LLM to ask on its own. |
| 6 | **Noisy-ToolBench (in AgentAbstain)** | Agents tend to *invent* a missing value instead of asking for it. | Exactly our data_gap trap: every value a rule needs is checked in the data by code (`rules.suspect_values`). |
| 7 | **Self-consistency studies** (e.g. "Can multiple responses reveal the sources of uncertainty?") | Asking several times and comparing the answers is one of the best black-box signals of whether the answer is right. | Option for doubt detection: extract 2–3 times, compare the tables; if they differ → escalate to a stronger model or ask. |
| 8 | **Google LangExtract** | Maps every extracted value to its exact character span in the source, so it can be highlighted; extractions that can't be found in the text are flagged. | **Grounding check:** the quoted sentence must appear in the message/file (exact or near-exact). If not, the LLM made it up → reject. Gives highlighting for free. (We use OpenAI, so we copy the idea, not the library.) |
| 9 | **Oracle Supply Chain Planning 26A, SAP planning assistant** | Planners type a business rule in plain language; the assistant flags exceptions, simulates scenarios in one click and proposes feasible options. | Questions with options and their cost ("Option A: +€X"). |
| 10 | **"Human-on-the-loop" planning (SCM Review 2026); Spherecast's own positioning** | Agents watch the data and flag risks early; humans handle exceptions. Spherecast describes Agnes as executing on its own, with teams on the exceptions. | Your "forecast problems" idea: a data health check at startup + "this rule will cause a shortage of X in week 6". Pitch it as exception-based. |

Links:
- OptiGuide: https://arxiv.org/abs/2307.03875 · https://github.com/microsoft/OptiGuide
- OptiMUS-0.3: https://arxiv.org/abs/2407.19633
- Holy Grail 2.0: https://arxiv.org/abs/2308.01589
- Chain-of-Experts (ICLR 2024): https://proceedings.iclr.cc/paper_files/paper/2024/hash/d45ee77826332c100a1e15f7765b99ff-Abstract-Conference.html · ORThought: https://arxiv.org/abs/2508.14410
- CLAM: https://arxiv.org/abs/2212.07769 · Clarify When Necessary: https://arxiv.org/abs/2311.09469 · Knowing but Not Showing: https://arxiv.org/abs/2605.25284
- AgentAbstain: https://arxiv.org/abs/2607.10059
- Self-consistency for uncertainty: https://arxiv.org/abs/2509.04464
- LangExtract: https://github.com/google/langextract
- Oracle SCP 26A: https://blogs.oracle.com/scm/less-routine-more-inspiration-oracle-supply-chain-planning-update-26a
- SAP planning assistant: https://www.sap.com/india/use-cases/joule-assistant/supply-chain-planning-ai
- Human-on-the-loop planning: https://www.scmr.com/article/from-human-in-the-loop-to-human-on-the-loop-an-ai-agent-architecture-for-proactive-planning/news
- Spherecast: https://www.choppingblock.ai/companies/spherecast
