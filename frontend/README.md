# Smart Traffic React Dashboard

React, TypeScript and Vite implement Operations, intersection inspection, system monitoring and Research Analytics/Experiments. Product intent is defined in [PRODUCT.md](../PRODUCT.md) and visual rules in [DESIGN.md](../DESIGN.md).

## Start

Install dependencies as described in [the project README](../README.md). From the repository root on Windows, run the following in a frontend terminal.

```powershell
Set-Location D:\DO_AN_TTTN_v1\Smart_Data_Models
task fe
```

Vite uses port 5173 with strictPort. Leave `VITE_API_BASE_URL` unset for same-origin development requests. `/api` proxies to Spring `127.0.0.1:8085`. Cookies carry the Spring ADMIN session. `/live` and `/ws` proxy live telemetry to Python 9090 and `/rl` proxies read-only agent telemetry. Control mutations use Spring application APIs.

## Research data contract

`src/api/researchApi.ts` requests the run catalog, six dataset types and Fixed/Adaptive comparisons. It follows server pagination and checks that all pages use the same publication. Catalog/dataset/comparison hooks use a 15-second refresh cadence and the shared HTTP client has a 15-second request timeout.

`ResearchAnalyticsPage` can issue multiple dataset reads after selecting a published window. `ResearchExperimentsPage` requests evaluation/network evidence and comparison. Publication changes, missing OFFICIAL data, incompatible experiments, partial quality and backend failures have explicit states. Failed live requests do not receive substituted mock metrics.

The server contract is [analytics-api-v1.openapi.yaml](../contracts/analytics-api-v1.openapi.yaml). Metric numbers are displayed from Gold rather than recomputed in the browser. Realtime/current-run state and selected historical research runs remain separate.

## Local checks

From `frontend/`, the existing scripts are `npm.cmd test`, `npm.cmd run build`, `npm.cmd run lint` and `npm.cmd run typecheck`. The build script runs project TypeScript build checking and Vite bundling. API acceptance helpers in `scripts/` use the running proxy and backend.

`npm.cmd run ui:preview` selects the explicitly labeled preview mode. It is a separate workflow from live backend verification. No UI or production build was executed for this documentation update.
