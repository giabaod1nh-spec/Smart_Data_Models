# Stage B exact change inventory

Pre-push inventory audit2026-11-30, Asia/Bangkok. Branch `codex/phase-1-v1-raw`, implementation baseline `3633cf861de94c41de1133b19ffba9d3b75b6792`. The candidate scope contained **64 source/document files:12 modified,52 new,0 deleted**;47 new source/docs were normally untracked and5 new Markdown reports were ignored by existing repository rules. Those five report paths were individually reviewed and force-added; generated caches, build output and raw evidence remain excluded.

B-01–B-06 and B-AC-01–25 PASS at the recorded isolated scope. Evidence reused199 Python PASS/0 FAIL/1 pre-existing opt-in SKIP and21 Spring PASS/0 FAIL/ERROR/SKIP. Affected helper/path checks only:62 tests and2 physical range tests PASS, overlapping the199. Real public P07/P14 and five fresh-process memory cases M15 PASS. All21 application production files match the byte fingerprints captured with the passing evidence; no broad test rerun is needed for later documentation/helper portability edits.

## Scope and justified additions

All code changes are Stage B-specific. The owner's later explicit portability request additionally authorizes `server/README.md`, `server/.env.stage-b.example` and the portable setup guide. These make standard datasource environment configuration discoverable, remove a matching legacy README password literal and document fresh own-development DB/schema/ADMIN initialization. They change no Realtime behavior; a Stage B-folder-only document would not fix the server README's misleading credential prerequisite or make setup discoverable from the server entry point. Validation is PORT plus actual external-config Spring startup from a separate working directory; these are configuration/documentation changes, not formula changes.

Existing global requirements/POM/Spring resources/security/Control/Realtime/frontend/producer/shared-event/calibration/reducer files are untouched. No private JSON, password, checkpoint, runtime log or binary is included in this inventory. Original Stage A evidence/data are preserved; only uniquely named disposable physical fixtures receive injected writes and are cleaned. New ignored artifacts are indexed in [evidence](evidence-index.md).

## File purpose, package and verification

| Path | State | Package | Purpose | Verification |
|---|---|---|---|---|
| `contracts/gold-serving-api-v1.openapi.yaml` | NEW | B-01 | Separate public ADMIN/envelope OpenAPI3.1 schema. | Contract/HTTP schemas; Spring tests |
| `contracts/gold-serving-internal-v1.openapi.yaml` | NEW | B-01 | Separate private bearer/raw DTO OpenAPI3.1 schema. | Contract/HTTP schemas |
| `de/gold_runtime/business_clickhouse.py` | MODIFIED | B-02 | Add serial exact-result read_many; preserve read(). | Batch and existing CH tests |
| `de/gold_runtime/business_reader.py` | MODIFIED | B-02 | RO authority joins, identity/manifest checks, no-fallback latest, known context and enriched trends. | Selection + Stage A state/runtime tests |
| `de/gold_runtime/business_selection.py` | NEW | B-02 | Bounded composite fence, metadata fingerprint, row guards and Gold-owned DTO projections. | Selection, batch and HTTP tests |
| `de/gold_serving/__init__.py` | NEW | B-03 | Isolated serving package boundary. | Serving import/HTTP tests |
| `de/gold_serving/admission.py` | NEW | B-03 | No-queue workers; retain canceled work capacity until completion. | Session/cancellation tests |
| `de/gold_serving/app.py` | NEW | B-03 | Authenticated routes, error mapping, deadlines, wire budget and readiness. | API, error and pagination tests |
| `de/gold_serving/errors.py` | NEW | B-03/05 | Safe wire errors and causal driver/server deadline/budget classification without private text. | Error HTTP fixtures and actual installed-driver loopback504/recovery |
| `de/gold_serving/main.py` | NEW | B-03 | Loopback single-worker launcher and startup memory guard. | Persistent real retained internal runner; floor preserved |
| `de/gold_serving/privileges.py` | NEW | B-03/05 | Conservative explicit SELECT-only grant validation. | T199 privilege guards; actual P07/P14 schema/grants and RO write denial |
| `de/gold_serving/registry.py` | NEW | B-03/05 | Validated private authority/profile routing and read-only clients; owned public bounded HTTP pool avoids fractional timeout coercion and cleans failures. | Registry/pool tests; actual grants/schema/read-only/physical probe |
| `de/gold_serving/requirements.txt` | NEW | B-03 | Stage B-only additive dependency entry; process diagnostics. | Final Python imports/tests |
| `de/gold_serving/selectors.py` | NEW | B-01/03 | Strict allowed query syntax, independent selectors and range caps. | Selector/error/HTTP tests |
| `de/gold_serving/service.py` | NEW | B-03/05 | Gold delegation, bounded exclusive clients, deduplication, fresh session fences, causal failure mapping and diagnostics. | API/dedup/page/session/lock tests; retained physical failure/recovery |
| `de/gold_serving/sessions.py` | NEW | B-03 | Scoped HMAC handles/cursors; bounded encoded TTL/LRU store. | Session/pagination tests |
| `de/tests/gold_runtime/test_business_serving_batch.py` | NEW | B-02 | Duplicate sentinel, byte/deadline and safe exact-read fixtures. | Final Python run |
| `de/tests/gold_runtime/test_business_serving_selection.py` | NEW | B-02/05 | Duration/run/window/population/target-aware isolated publisher fixture and correctness/race/context/delta tests. | T199; affected T62 and T2; P14/M15 fixture reuse |
| `de/tests/gold_serving/fixtures/retained-kpi-expectations.json` | NEW | B-01/05 | Frozen approved retained KPI expectations; no generated physical evidence. | Contracts + payload projection |
| `de/tests/gold_serving/test_api.py` | NEW | B-03/05 | Both-duration quality/profile/approach/unsupported-method cases, readiness recovery, later publication/revision and authority replacement. | Final combined Python; HTTP schemas |
| `de/tests/gold_serving/test_authority_faults.py` | NEW | B-03/05 | Actual exclusive SQLite locks on copied disposable authorities before/after CH read; recovery/leak checks. | Final combined Python; four real-lock cases |
| `de/tests/gold_serving/test_contracts.py` | NEW | B-01 | Resolve all OpenAPI references and active/inactive calibration constraints. | Final Python run |
| `de/tests/gold_serving/test_deduplication.py` | NEW | B-03 | Concurrent identical cold requests share one in-flight query. | Final Python run |
| `de/tests/gold_serving/test_errors.py` | NEW | B-03/05 | Typed errors, wire cap, actual driver exception/cause shapes, real loopback timeout and cleanup/recovery. | Final combined Python |
| `de/tests/gold_serving/test_pagination.py` | NEW | B-02/03 | Thirty-window12/12/6 pages; early gap invalidates whole group. | Final Python run |
| `de/tests/gold_serving/test_physical.py` | NEW | B-02/05 | Actual disposable corruption/duplicates/RO denial/revisions/pages, generic range publisher and real two-run Registry. | 11 physical cases in T199; affected2 range cases repeated PASS |
| `de/tests/gold_serving/test_privileges.py` | NEW | B-03 | Allow explicit SELECT; reject broad/write/role/delegable grants. | Final Python run |
| `de/tests/gold_serving/test_registry.py` | NEW | B-03/06 | Unsafe/replay/duplicate config, native fixture path and bounded HTTP pool/cleanup guards. | T199; affected T62 PASS |
| `de/tests/gold_serving/test_selectors.py` | NEW | B-01/03 | Strict integers, exclusivity, alignment, partial boundary and caps. | Final Python run |
| `de/tests/gold_serving/test_sessions.py` | NEW | B-03 | HMAC scope/expiry/restart/detail tokens; canceled/timed-out workers keep slots until actual exit. | Final combined Python |
| `docs/DEv1/phase-4/phase4b-stage-b/README.md` | MODIFIED | B-06 | Update authorized execution status and actual verification links. | Documentation/link/scope review |
| `docs/DEv1/phase-4/phase4b-stage-b/acceptance-and-verification.md` | MODIFIED | B-06 | Preserve frozen criteria; link actual results and implemented test entry points. | Individual acceptance review |
| `docs/DEv1/phase-4/phase4b-stage-b/api-contract.md` | MODIFIED | B-01/06 | Execution status alongside frozen contract definitions. | Schema generator/HTTP tests |
| `docs/DEv1/phase-4/phase4b-stage-b/architecture-decision.md` | MODIFIED | B-06 | Record implementation authorization while preserving approved ADR. | Scope review |
| `docs/DEv1/phase-4/phase4b-stage-b/change-inventory.md` | NEW | B-06 | Exact source paths, purpose/package/verification, scope exceptions and byte fingerprints. | Final Git/scope/link/content audit |
| `docs/DEv1/phase-4/phase4b-stage-b/evidence-index.md` | NEW | B-06 | Final public/fixture/memory/portability artifact index, exact counts/commands, limits and original hashes. | Inspected P07/P14/M15/T199/S21/T62/T2/PORT |
| `docs/DEv1/phase-4/phase4b-stage-b/execution-progress.md` | NEW | B-06 | Completed B01–B06 record with implemented/tested/limited scope. | All25 mandatory gates reconciled |
| `docs/DEv1/phase-4/phase4b-stage-b/functional-acceptance-result.md` | NEW | B-06 | All25 expected/observed PASS dispositions tied to actual physical/public/fixture scope. | Final evidence audit; no skip credited |
| `docs/DEv1/phase-4/phase4b-stage-b/implementation-plan.md` | MODIFIED | B-06 | Record authorization/current execution while retaining package spec. | Package reconciliation |
| `docs/DEv1/phase-4/phase4b-stage-b/portable-setup.md` | NEW | B-06 / owner portability | Fresh own-development DB/login/schema/ADMIN setup, standard env runtime, own registry, Java/Docker portability and limits. | PORT plus actual non-checkout-working-directory public runs |
| `docs/DEv1/phase-4/phase4b-stage-b/query-refresh-and-pagination.md` | MODIFIED | B-02/06 | Execution state alongside frozen selection/poll/session rules. | Selection/pagination fixtures |
| `docs/DEv1/phase-4/phase4b-stage-b/serving-architecture.md` | MODIFIED | B-03/06 | Update execution/dependency status; preserve bounded topology spec. | Source/scope review |
| `docs/DEv1/phase-4/phase4b-stage-b/source-audit.md` | MODIFIED | B-06 | Distinguish historical baseline audit from authorized implementation. | Final diff/scope audit |
| `docs/DEv1/phase-4/phase4b-stage-b/stage-c-handover.md` | MODIFIED | B-06 | Accepted isolated API/startup/Postman/state/token/quality contract, external configuration and honest limits. | Real public results, source/contract/PORT reconciliation |
| `scripts/configure_stage_b_retained.py` | NEW | B-05 | Discover approved allocation; write new private registry only. | Actual retained registry/metadata probe |
| `scripts/generate_stage_b_contracts.py` | NEW | B-01 | Strict frozen DTO-to-schema compilation; reject unknown notation. | Contract tests |
| `scripts/run_stage_b_retained_acceptance.py` | NEW | B-05/06 | Optional private-env override, existing read-only PG, owned portable Java/Spring port8081 launcher, temporary RO accounts, fixtures/restarts and fingerprints. | P07/P14 public physical PASS; JAVA_HOME/PATH, current/optional Docker context |
| `scripts/verify_stage_b_gold_serving.py` | NEW | B-05 | Independent all-window public/internal retained oracle, rank/direction/charts/persistence/source lineage and finite request samples. | P07 actual ADMIN public proof; earlier internal proof retained |
| `scripts/verify_stage_b_memory_cases.py` | NEW | B-05 | Five finite fresh-process public cold/warm cases, external read-only datasource and process/kernel high-water costs. | M15 all5 PASS; retained rows identical |
| `scripts/verify_stage_b_metadata.py` | NEW | B-05 | Actual retained metadata HTTP/schema/304 and before/after hashes. | Reviewed metadata probe PASS |
| `scripts/verify_stage_b_postgres.java` | NEW | B-05 | Read-only existing-config JDBC and pre-existing ADMIN-row SELECT preflight; sanitized statuses only. | Real PostgreSQL18.3 read-only/auth/ADMIN precheck PASS |
| `scripts/verify_stage_b_projection.py` | NEW | B-05 | Explicit durable-payload fixture projection/schema/size/KPI checks. | Reviewed projection fixture PASS; not physical |
| `scripts/verify_stage_b_public_cases.py` | NEW | B-05 | Unique disposable physical authority/database/proxy; real public navigation, size/deadline/admission/cancellation/cache/recovery cases. | P14 actual ADMIN/Spring PASS; originals fingerprinted |
| `server/.env.stage-b.example` | NEW | B-06 / owner portability | Credential-free standard external environment reference; not auto-loaded or tied to private JSON. | PORT static audit and actual externally configured Spring |
| `server/README.md` | MODIFIED | B-06 / owner portability | Link portable historical setup and remove a matching legacy README password literal. | Static doc/secret audit; no runtime code change |
| `server/src/main/java/com/traffic/server/analytics/serving/GoldServingAdvice.java` | NEW | B-04 | Scoped safe structured error and retry headers. | Spring security/client tests |
| `server/src/main/java/com/traffic/server/analytics/serving/GoldServingClient.java` | NEW | B-04 | Dedicated bounded internal HTTP, bearer-only auth, protocol validation. | Five client tests |
| `server/src/main/java/com/traffic/server/analytics/serving/GoldServingConfig.java` | NEW | B-04 | Flag false by default, loopback WebClient and connection/time/byte bounds. | Spring/legacy boot fixtures |
| `server/src/main/java/com/traffic/server/analytics/serving/GoldServingController.java` | NEW | B-04 | Six public routes, query allowlist and encoded ApiResponse budget. | Five security/controller tests |
| `server/src/main/java/com/traffic/server/analytics/serving/GoldServingCorrelationFilter.java` | NEW | B-04 | Correlate even pre-controller security failures within new namespace. | Spring anonymous rejection headers |
| `server/src/main/java/com/traffic/server/analytics/serving/GoldServingFailure.java` | NEW | B-04 | Typed transport-safe failure; no upstream secret/message leak. | Spring client/security tests |
| `server/src/main/java/com/traffic/server/analytics/serving/GoldServingService.java` | NEW | B-04 | Pure delegation and bounded-route Micrometer timings. | Spring controller/service wiring |
| `server/src/test/java/com/traffic/server/analytics/serving/GoldServingClientTest.java` | NEW | B-04 | Auth isolation,304, protocol/error and concurrent admission fixtures. | Final Maven run |
| `server/src/test/java/com/traffic/server/analytics/serving/GoldServingSecurityTest.java` | NEW | B-04 | Existing ADMIN/401/403 security, query guard and public envelope cap. | Final Maven run |

## Exact worktree fingerprints

Raw-byte SHA256 after final acceptance/report reconciliation. The inventory omits its own hash to avoid circularity. Local verification manifests and raw test/physical artifacts remain under ignored paths and are intentionally not part of this delivery; durable expected/observed outcomes and limits are recorded in the committed acceptance and evidence reports. Historical55/58/59-file snapshots remain local audit history.

| Path | SHA256 |
|---|---|
| `contracts/gold-serving-api-v1.openapi.yaml` | `dc74e67ab0538c51fd62df6915d2322c04b800d3a09350352efcf38d042d8b83` |
| `contracts/gold-serving-internal-v1.openapi.yaml` | `06044a6645d9cfade3f0289fb20507473fc4892fbe9b50b423eb3eb8a6ae05ae` |
| `de/gold_runtime/business_clickhouse.py` | `be38832ad17dffb2391a0ce5f9cc66efddcedd4c6396e335342d5f95e7457620` |
| `de/gold_runtime/business_reader.py` | `8419e9bd52ca00cb5b36155580c98d405ba11fc11dced4f399f651d7c1767c10` |
| `de/gold_runtime/business_selection.py` | `7ece1e90a28f552a070ac077daae900682fc5df8b4a835f775eb13e04c13a40d` |
| `de/gold_serving/__init__.py` | `7774fb7469fe2825a128a7c76ed176b71916554bd1ed21ea512a4e0256806827` |
| `de/gold_serving/admission.py` | `5f17cc76064a95fe09686c57c9aef08a00c7c083f1e8bbd0a38a88f99892878d` |
| `de/gold_serving/app.py` | `cbb5bdca60204684705ed7a9d9e9c12191d35a97e182867753133f086918747a` |
| `de/gold_serving/errors.py` | `26817e13aafbfa4a83b6441fba7490988e64e8b45e822710346ad238732b4045` |
| `de/gold_serving/main.py` | `ce951dc6856429e915df66ca0c4a98ea41a00d8dfc09809bce86d58161f7e79e` |
| `de/gold_serving/privileges.py` | `85fe557912ce9710b2c40ffcfa81589e939f683274b104a0ee0a93b2d64501fa` |
| `de/gold_serving/registry.py` | `53133f891ba032d965134d23f0a7d82cc12aec547ed5c219d109602600636533` |
| `de/gold_serving/requirements.txt` | `4feec9bc849917cf6f14b39ed28a2f8c02ad78726a9a1bceeb9d930c5ce5a653` |
| `de/gold_serving/selectors.py` | `f1553918e16bb4c8e77c116b7de53c9a569ad120bffdb1e92a2d2966656959f5` |
| `de/gold_serving/service.py` | `9c92261fe3be70a5e442372451a2b69f6c0c3d29ea091f19da0df76726383df7` |
| `de/gold_serving/sessions.py` | `9cd6089a52aa02e75ccf489cc61fc21f5d4cff2379ac327aa8f16f9a3dc9e386` |
| `de/tests/gold_runtime/test_business_serving_batch.py` | `f205c22ad011cd356d7217a25b82853f45359947fd7acddf22b175f482d229dd` |
| `de/tests/gold_runtime/test_business_serving_selection.py` | `2079ed1e73c4d66a5103887d190ec8d9f8dfa90e400775b0beeff8fc568386b2` |
| `de/tests/gold_serving/fixtures/retained-kpi-expectations.json` | `93be885b652b3de55a6e025be650ff98835bd2c6cfaab16c21842f3781c88b2e` |
| `de/tests/gold_serving/test_api.py` | `d0740e7cec38aee04fef5b131027d5c932e8ce7a21110f0586d5161d1fc820bf` |
| `de/tests/gold_serving/test_authority_faults.py` | `4ed3ef97f2cec1b910f47ffea2238abf1a1b504c2a17dc438cdb0b307cc65d8e` |
| `de/tests/gold_serving/test_contracts.py` | `1c5bd9dccf3d85dc639c314c27073fa34e1b19ed5239760cab3f0e37ce7037a6` |
| `de/tests/gold_serving/test_deduplication.py` | `b24d87b05b73e8f4e155e39f7048ff07750c68b31d7c2a1bda259111f6db9aa8` |
| `de/tests/gold_serving/test_errors.py` | `ff3f923f14ed33b26eb1b7970eb74487c9524df7c4100b453fd8a2e2c1746151` |
| `de/tests/gold_serving/test_pagination.py` | `d96e7fdd9d936033f677d9bab9c8d6c99bf1b12788e620bbde5f52906a4ad885` |
| `de/tests/gold_serving/test_physical.py` | `77ccc4d202cedceeab2c1c0957fb1976666924af394027f0708301da2a945296` |
| `de/tests/gold_serving/test_privileges.py` | `ebacd0f607477adf527dbabff0b4d572e6f449dce1fa53b360bd6c1c83b2772c` |
| `de/tests/gold_serving/test_registry.py` | `0c0be7d5511d82e7c618d7459213af82c20429e0d53a2fe34388c95cd1b9dc81` |
| `de/tests/gold_serving/test_selectors.py` | `c6e0caa2b979210a9b44a4c3ed3035d8dedf5aa4fa7a8978ed55b0c666450b5a` |
| `de/tests/gold_serving/test_sessions.py` | `ddd17120f705ca5d74914fe7b17137f7fb6fa5ef8f8dfe4b6a4aa926f78847c0` |
| `docs/DEv1/phase-4/phase4b-stage-b/README.md` | `9f4fc414e49f1d317d8ab5fd22f1ffa868c301223452537ae6f99cc6aa2b5d6f` |
| `docs/DEv1/phase-4/phase4b-stage-b/acceptance-and-verification.md` | `a21ab4e3fac5986181134b6c5d47289b5dd7282876fbb2b7110bc80bef3dfa9c` |
| `docs/DEv1/phase-4/phase4b-stage-b/api-contract.md` | `9a5a6cd1c3152fbe32bc963f0c04950ca7a69bd1201391b8b65180f1385c5606` |
| `docs/DEv1/phase-4/phase4b-stage-b/architecture-decision.md` | `79d3a87fd9628c9acace4b8dd1c6fab15d009f5a72d9ddb05bc39ffb8a2ccd0e` |
| `docs/DEv1/phase-4/phase4b-stage-b/evidence-index.md` | `3ebb784a4f6a8944b769c524a7c8a543c4b18c5da6402af3b27a254bb3c33443` |
| `docs/DEv1/phase-4/phase4b-stage-b/execution-progress.md` | `7249e9970e3015142b7222d238f4a053508b2d48bba86ddd70a955df699aed61` |
| `docs/DEv1/phase-4/phase4b-stage-b/functional-acceptance-result.md` | `d4300c465687d614b583e2370fa9ca605a33e185355d2c775910fa35eb6489c4` |
| `docs/DEv1/phase-4/phase4b-stage-b/implementation-plan.md` | `00a85760516d47a662932d4f191f8d612b425e5653822cf470d1ed221b317ec8` |
| `docs/DEv1/phase-4/phase4b-stage-b/portable-setup.md` | `a620df68aaad47e2ba356b5a752b49d8c5370c1504096c5da167cc3e63d19513` |
| `docs/DEv1/phase-4/phase4b-stage-b/query-refresh-and-pagination.md` | `e73e9aeb81c68702f203d4007b74fc5e8ad9bab10c246253a5878a8803e0b8bd` |
| `docs/DEv1/phase-4/phase4b-stage-b/serving-architecture.md` | `67debe3fd8db85c7b1e07bb0cad9258a444fe96cc3937f40f5a069627bc18d0c` |
| `docs/DEv1/phase-4/phase4b-stage-b/source-audit.md` | `b157a9125d186bfa16f3e34f09dc35f82ee4ee3d15921204addf2f9fb4e65293` |
| `docs/DEv1/phase-4/phase4b-stage-b/stage-c-handover.md` | `e9e018ba65c9924f4f20836da417246c2a8781e68f4b3aca856c36ffcfae8784` |
| `scripts/configure_stage_b_retained.py` | `9d87685badbb980bd9ab3c9b607f65b8f850ec67cff5ca173cb0ff5c1920d536` |
| `scripts/generate_stage_b_contracts.py` | `2b9d4f3b4f01dafa7fb7b9907315903dfb757e9f4b730a7968e7d124bdc7cd47` |
| `scripts/run_stage_b_retained_acceptance.py` | `8c8e581d2fb78e727e5ba0ebdb4424278237e7e7a77661dfe277886f133a4075` |
| `scripts/verify_stage_b_gold_serving.py` | `20840c078e9948e8b5d9a7edc14b75338a8d08e6a6e3692beee0b7872afc82da` |
| `scripts/verify_stage_b_memory_cases.py` | `24b6d8e419736532a714608a49c53e11d6ec8bf3d597a527fdb75f5db08bc42b` |
| `scripts/verify_stage_b_metadata.py` | `aa62840cdcd62b94241254f2d30281d51dcbea750b3ccbfbb261e3a0dde0f2d7` |
| `scripts/verify_stage_b_postgres.java` | `c02dde18533070053a29982285415cd88bdb54b7e7b720a6cde2d5b24f7555ff` |
| `scripts/verify_stage_b_projection.py` | `acf82fe641f8c75b299e537c514ec2fab60da8af324869577f97cc848ffa83ce` |
| `scripts/verify_stage_b_public_cases.py` | `016ab416bba7a4519148472f6e9b81ab192b528c0214753d6318b949b5b5dbcd` |
| `server/.env.stage-b.example` | `7a4b8e37420f18c5c087254e02cef5daacb332b5884ae9651d3b9c47f3a9d331` |
| `server/README.md` | `819a384759a0275348b248ee3dd58eb49a3335a406f05b4812d64618a005241e` |
| `server/src/main/java/com/traffic/server/analytics/serving/GoldServingAdvice.java` | `989c8a15284e942464827362602944bec1a93cacf2c76323e6e73d7f345f06f9` |
| `server/src/main/java/com/traffic/server/analytics/serving/GoldServingClient.java` | `83865b0cbaef027f9a595263000318c72ad7515c2c2fd22ebe9c907c4b97fe4c` |
| `server/src/main/java/com/traffic/server/analytics/serving/GoldServingConfig.java` | `28d50c8a3ed027960190ce2855587cd0bffbcbda7b3453f7d38c308bbd38dd24` |
| `server/src/main/java/com/traffic/server/analytics/serving/GoldServingController.java` | `4770c92518e9f32636f5177c6a81c199a3141a4933b4ad1b2cee880bdebbc67a` |
| `server/src/main/java/com/traffic/server/analytics/serving/GoldServingCorrelationFilter.java` | `cce0d797437e71472d4d51945bef5a65cdba59bc56a4ec5bb3dc2e53f1cf9805` |
| `server/src/main/java/com/traffic/server/analytics/serving/GoldServingFailure.java` | `6ed7cb6855db5b3723bedec53cb09cc3ad907a1df950640beec42004cf89017c` |
| `server/src/main/java/com/traffic/server/analytics/serving/GoldServingService.java` | `579561340a4506eac76fa4c79ec6cfa32ec18fac7af26623aeda0f40b640c9ba` |
| `server/src/test/java/com/traffic/server/analytics/serving/GoldServingClientTest.java` | `db706c0961715452a30619057992130631d08c7ef1e2e87875654850b83ea54c` |
| `server/src/test/java/com/traffic/server/analytics/serving/GoldServingSecurityTest.java` | `eec472101b40ed85ebef430a71d6ef53ece9cca7c58eef33a92c59d3ae6c5bdc` |
