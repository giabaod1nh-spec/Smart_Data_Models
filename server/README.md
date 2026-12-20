# Smart Traffic Spring Server

The current Windows task runs Spring on **http://localhost:8085** with profiles `local,analytics`. It serves authenticated application/research APIs, reads current context from Orion and proxies supported control mutations to Python 9090. PostgreSQL stores application/authentication state. ClickHouse serves historical Gold results.

## Start

Install Java 21, configure PostgreSQL as described in [the project README](../README.md), and start the infrastructure required by the workflow.

```powershell
Set-Location D:\DO_AN_TTTN_v1\Smart_Data_Models
task spring
```

The Taskfile sets `PROJECTOR_BASE_URL=http://localhost:8094`. Running Maven directly requires equivalent profiles, port and upstream configuration. Keep JAVA_HOME under the operator's environment management.

## API and session authentication

| Surface | Routes or role |
|---|---|
| Login | `POST /api/auth/login`, public |
| Public aggregate health | `GET /api/system/health` |
| Realtime/context | `/api/realtime/**` and entity routes, ADMIN |
| Research policy/catalog | `/api/analytics/comparison-policy`, `/api/analytics/runs`, ADMIN |
| Run metadata/datasets | `/api/analytics/runs/{runId}` and `/{dataset}`, ADMIN |
| Paired comparison | `/api/analytics/compare`, ADMIN |
| Reverse control | `/api/control/**`, ADMIN |

Authentication uses HttpSession and JSESSIONID. Vite on 5173 proxies `/api` to 8085 and preserves the browser session. A Spring restart can expire an in-memory session. React handles 401/403 through its HTTP interceptor. API responses use `{status,data,message}`.

The analytics profile enables Research routes and uses `gold_dashboard_reader` by default. Legacy analytical routes are disabled by `app.analytics.legacy-enabled=false`. Credentials and endpoints are configurable through the existing Spring properties and environment variables.

## Research semantics

Read [the OpenAPI](../contracts/analytics-api-v1.openapi.yaml) for parameters and DTOs. Published metric values retain their units, population, quality, reasons and evidence. A non-PUBLISHED run yields an empty dataset page with its state. An incompatible pair returns explicit reasons and no deltas. Source/result signatures and revision checks protect against mixed publications.

The query executor permits three concurrent ClickHouse queries. The configured query/client deadline remains 15 seconds. Scoped run/result SQL and current-result catalog scans reduce aggregation work. The gate bounds Spring workload and does not establish a system-wide capacity guarantee.

## Control and telemetry

[The command spec](../contracts/control-command-v1.openapi.yaml) describes command submission and status. Acceptance, dispatch, execution and observation are separate states. HTTP acceptance alone does not prove the signal was applied. The command domain can be disabled by configuration.

Development live vehicle and RL telemetry are proxied by Vite directly to Python through `/live`, `/ws` and `/rl`. Application control mutations use Spring.

## Tests and related documentation

Run `./mvnw.cmd test` from this directory with Java 21. Live-tagged ClickHouse tests need the matching local infrastructure and retained fixture runs. Existing API concurrency scripts run from the repository root. See [DEVELOPMENT_GUIDE.md](../docs/shared/DEVELOPMENT_GUIDE.md) and [the V1 acceptance map](../docs/shared/V1_INTEGRATION_COMPLETION.md).

This documentation revision did not run Maven, restart Spring or verify a live browser session.
