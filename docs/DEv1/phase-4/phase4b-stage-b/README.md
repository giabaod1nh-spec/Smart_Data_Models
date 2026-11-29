# Phase 4B Stage B — Gold serving implementation plan

Review date: 2026-11-29 (Asia/Bangkok). Audited branch: `codex/phase-1-v1-raw`. Source baseline: `223acc0d3153e018a9c8cf49ccf6882f4c4b3a90`.

**PLAN READY FOR OWNER REVIEW. Stage B application implementation has not started.** This delivery changes only this directory's Markdown. The assignment authorizes planning, commit and push; it does not authorize executing the implementation packages below.

## Objective and evidence vocabulary

Make the approved isolated Analytics Overview accessible through an authenticated Spring API, with historical discovery, four selected-window cards, priority ranking, pressure heatmap, trends, persistence and P0 historical direction detail. Preserve Gold publication correctness and existing Analytics/Realtime behavior. Stage C implements the frontend; Phase 5 owns deployment/cutover.

Every current-state finding is classified as `VERIFIED_IN_SOURCE` or `VERIFIED_BY_RETAINED_EVIDENCE`. All new routes, budgets, modules and algorithms in this set are `PROPOSED_FOR_STAGE_B`, even when written imperatively as implementation requirements. `OWNER_APPROVAL_REQUIRED` identifies scope/deployment authorization, not a request to approve routine programming choices. `DEFERRED` means no acceptance credit.

## Stage A readiness

`VERIFIED_BY_RETAINED_EVIDENCE`: the owner-prioritized isolated Overview milestone is complete. The retained fixed-E2 capture contains 3,000 original V1 events over 600 simulation seconds, 10,200 Occupancy and 10,200 Queue samples. Ten 60s and two 300s windows contain 276 effective physical rows, each window having 17 Direction, five Intersection and one Network row. All four latest cards are `OK`. Ranking, heatmap, trends, independent physical arithmetic/lineage, restart and separate-checkpoint replay passed their recorded checks. Drain has zero pending work, holds and faults.

`VERIFIED_IN_SOURCE`: the implemented metric set is `stage_a_verified_v2`, source semantics `silver_observation_metadata_v1`, coverage policy `isolated_strict_v1`. Pressure is `traffic_pressure_e2_stage_a_v1`: 80% E2 Occupancy + 20% Stopped Ratio; Moderate 20; High 25 at 60s and 20.4 at 300s. These are frozen for the approved isolated scope.

`DEFERRED`: actual Adaptive Experiments, representative performance, coexistence and operational acceptance; optional storage/signal/trip/waiting/crossing enhancements; Phase 5 cutover. Original full Stage A acceptance remains open. These do not block this scoped Stage B design and do not imply production readiness. Latest [execution status](../phase4b-stage-a/execution-status.md) and its dated approval records supersede historical blocked/pending passages in older Stage A plans. See the explicit reconciliation in [source audit](source-audit.md).

## Recommended architecture

`PROPOSED_FOR_STAGE_B`: React → Spring ADMIN-session API → localhost HTTP/JSON FastAPI adapter → existing, minimally extended GoldReader → SQLite authority + immutable ClickHouse rows. One Python process, one Uvicorn worker, bounded reads and bounded memory; no scheduler, Redis, gateway, new database, WebSocket or SSE. Spring does not query new physical Gold tables or mirror effective revisions.

SQLite remains the sole publication authority. GoldReader pins the complete selection, releases SQLite, reads and verifies exact physical manifests, and revalidates the complete fence before response. Cache and pagination also revalidate. Replay is excluded from normal serving. See [decision](architecture-decision.md) and [runtime design](serving-architecture.md).

## Document and package index

| Document | Implementation purpose |
|---|---|
| [source-audit.md](source-audit.md) | Source anchors, retained proof, SB-FIX-01–07, legacy migration matrix |
| [architecture-decision.md](architecture-decision.md) | Four alternatives, frozen constraints, recommended decision |
| [serving-architecture.md](serving-architecture.md) | Process ownership, identities, transport, lifecycle, failure recovery |
| [api-contract.md](api-contract.md) | Exact public/internal routes, selectors, DTOs and typed errors |
| [query-refresh-and-pagination.md](query-refresh-and-pagination.md) | Atomic selection, bounds, batching, cache/polling and measurements |
| [implementation-plan.md](implementation-plan.md) | B-01 → B-02 → B-03 → B-04 → B-05 → B-06; files, steps, tests and rollback |
| [acceptance-and-verification.md](acceptance-and-verification.md) | Executable gates and physical API/oracle requirements |
| [stage-c-handover.md](stage-c-handover.md) | Frontend integration and supported/deferred behavior |

## Outstanding owner decisions

1. `OWNER_APPROVAL_REQUIRED`: authorize later execution of B-01–B-06 for the isolated Overview and P0 direction-read scope. This task authorizes documents only. Approve the persistent local transport/credential boundary and additive API contract together; FastAPI and `/api/analytics/v1` are the concrete recommendations.
2. `OWNER_APPROVAL_REQUIRED`: approve the single retained, non-replicated ClickHouse deployment as the initial physical read-consistency scope. Replication, remote exposure, production credentials and cutover require later deployment review. Do not generalize local exact-read verification to arbitrary replicas.

Routine request/resource guards are resolved here: two concurrent data reads, at most 12 result IDs in a work group, at most 120 analysis windows plus selected/predecessor scope, 10-second visible Follow Latest metadata polling and a bounded ephemeral selection cache. The initial 8s Python/10s Spring deadlines are failure limits, not a promise that every request within the window cap completes. Expensive valid requests fail explicitly with `QUERY_TIMEOUT`; over-budget requests fail with `QUERY_BUDGET_EXCEEDED` or admission `429`, never with truncated success. Longer Full Run is outside the cap. Functional capacity inside these limits remains to be measured and may be tuned from B-05 evidence before B-06.

## Exit criteria

Planning exit: all seven Reader/compatibility findings have concrete dispositions, every P0 output has a DTO and consistency rule, every package has executable tests and rollback, and Git delivery contains only authorized Stage B Markdown.

Later implementation exit: B-05 physical Spring API results match the retained independent Gold oracle at 60s and 300s; invalidation/cache/pagination/auth/dependency-failure gates pass; historical serving works with all source/Realtime workers stopped; legacy routes and Realtime regressions remain intact; B-06 publishes a qualified Stage C contract and evidence index. Mocks alone cannot satisfy functional acceptance. No performance or full Stage A gate is closed by that functional exit.

## Planning and Git baseline

Before writing, `git branch --show-current`, `git rev-parse HEAD`, `git status --porcelain=v1 --untracked-files=all`, `git diff --name-only`, and `git diff --cached --name-only` were inspected. Branch and SHA matched the baseline above; status, worktree diff and index diff were empty. No `AGENTS.md` was found in the repository or applicable parent directories. `docs/**` is ignored by default; delivery must force-add only the nine explicit authorized Markdown paths. No implementation test suite or new physical processing was run for this planning delivery.
