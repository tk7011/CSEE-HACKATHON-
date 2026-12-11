# Multi-agent workflow

Goal: three humans, each with their own AI agent (any tool), working on one repo, where every agent knows the same
rules and the current state of the team without anyone copy-pasting context.

## The pieces

| File | Role | Who writes |
|---|---|---|
| `AGENTS.md` | the constitution: project, ownership, test commands, git rules, don'ts | humans (rarely) |
| `CLAUDE.md` | `@AGENTS.md` import, so Claude Code reads the same rules | nobody |
| `CONTRACT.md` + `shared/` | rule JSON and the `parse`/`solve` signatures, so people work in parallel | via the contract process |
| `status/<role>.md` | each agent's current state: now / done / score / requests / next | that role's agent only |
| `DECISIONS.md` | append-only log of decisions and why (also a hand-in item) | anyone |
| `.claude/settings.json` | SessionStart hook prints contract + all status files into the agent's context | setup |
| `eval/` | the referee: one command that gives a score | Service (keep comparable) |

## Principles
1. **Git is the shared memory.** Agents never talk to each other directly; they read each other's status files.
2. **Ownership by folder.** Each agent edits only its folder and status file → no merge conflicts.
3. **Contract first.** Agree on the interfaces in the first 30 minutes; then the parts are independent.
4. **Stubs from hour 1.** The service runs end to end with fake `parse`/`solve`, so integration is a swap, not a project.
5. **Score or it didn't happen.** Claims need numbers from the referee.
6. **Always shippable.** `main` + the `last-good` tag always build and start.

## Session loop for an agent
`git pull` → read contract + status files → work on own branch → run the service + example cases → update own status
file → commit → merge if not worse → push.

## Hour 1 (all three together)
1. Run the example cases once against the stubs for a baseline score (the kit is already in the repo).
2. Read CONTRACT.md (v0.5 since 2026-12-11) and `docs/RULE_MANUAL.md` together (rule types, `parse`/`solve`
   signatures); propose changes through the contract process.
3. Check the fixtures still match: `python shared/tools/validate_fixtures.py`.
4. Fill in names in `AGENTS.md` → "Team and roles", and check the commands under "Build and test".
5. Split up.

## Lessons carried over from Roboduel (Robocode, Dec 2026)
- **Worked:** brainstorm → spec → plan → measured tasks; status files as the hand-off between humans and agents;
  unit tests for pure logic; repeated runs to beat noise.
- **Didn't:** judging a change from one short run (noise looked like a regression); testing something other than
  what ships (here: outside Docker, or only the original wording of the cases); agents without push access, so
  humans copy-pasted commands at 5 a.m.
- **Do from the start:** every agent gets a shell and push access to its own branch; agree in hour 1 how a change is
  judged (which cases, how many runs, what counts as worse); one person owns the pitch from hour 1.

## Lessons (fill in during this hackathon)
- What worked: contract first, with fixtures proven against the kit's own checker (all 17 cases) before anyone built;
  an independent review of the contract found real bugs (silently ignored filters, rules that crashed the checker)
  before any code depended on them; measuring in Docker showed the startup problem was solvable by caching.
- What didn't: stacked PRs (v0.3 on v0.2, service on v0.4) needed rebases and merges; teammates had not pushed code
  by the end of day 1, so integration risk is still open.
- Change for next time:
