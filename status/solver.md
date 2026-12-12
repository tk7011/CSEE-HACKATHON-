# Status: Yassine (solver)

**Updated:** 2026-12-12

## Now
Default solve() uses targeted forecast repair and progressive CP-SAT with global fallback. Set SOLVER_REPAIR=cold for the old cold path. The database-matched cache and last related candidate are rechecked against current rules. A candidate is never proof of approval.

## Done
Contract v0.6.1 and 11 rule types. Run python -m solver.check_worker for three focused subprocess checks. Use python -m solver.bench_extended --split dev --methods production --seconds 10 --out production.csv to benchmark the public entry point.

## Last score
Windows offline development at 10 s, 41 cases. Baseline 51/53 valid, targeted 53/53 valid, 40/53 within 1%, mean gap +0.79%, worst +5.92%. This precedes integration.
Linux integrated path: 25 unit tests passed. Forecast 2/2 at 3 s. Smoke 4/5 at 5 s (x-506 cost too high). Earlier service worker snapshot passed x-310 and x-503 at 3 s and x-506 at 10 s. No new HTTP, Docker or holdout score.

## Blocked / Requests to the other roles
Service owns approval and timeouts. Verify current worker and full stack on 4 CPUs and 6 GB.

## Contract change proposal
None.

## Next
Check production on dev before reserved evaluation. Verify examples, rewordings and service score before merging. Coordinate kit removal before publication.
