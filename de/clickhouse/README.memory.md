# Gold query memory

The December 15 configuration reserves memory for the shared Kafka pipeline.
ClickHouse has a 4 GiB container limit and a 3 GiB server memory limit. Each
query has a 1 GiB limit, two threads and 1024-row blocks. Aggregation follows
table order where possible. Aggregation and sorting may spill after 128 MiB.

Migration 011 changes only the two Gold signature views. Result validation
first groups exact hash and JSON variants, then accepts a logical row only
when there is one variant and its SHA-256 matches. It retains physical duplicate,
conflict and invalidation semantics. Source signatures project only required
columns before joining. Gold metrics, identities and publication rules retain
their existing definitions. The logical rows view remains unchanged.

## Existing shared v0 stack

Run from the experiment checkout. Recreate only ClickHouse with the same
Compose project and original data volume. The SQL migration is idempotent.

```powershell
Set-Location D:\DO_AN_TTTN_v1\Smart_Data_Models
$env:AI_EXPERIMENT_ROOT = 'D:/DO_AN_TTTN_v1/Smart_Data_Models'
docker compose --project-directory D:\DO_AN_TTTN_v0 -p do_an_tttn_v0 -f D:\DO_AN_TTTN_v0\docker-compose.yml -f .\docker-compose.shared-ai.yml up -d --no-deps clickhouse
Get-Content -Raw .\de\migrations\011_bound_gold_signature_memory.sql | docker exec -i de-clickhouse clickhouse-client --multiquery
```

The shared Compose overlay also applies 011 after the original Gold migration
when the Gold migration service runs. The experiment checkout's `--v1-gold`
migration selection includes 011. Keep using the overlay for the shared stack
so a future ClickHouse recreation retains the resource limits.

## Validation and rollback

The local evidence directory is `D:\DO_AN_TTTN_v1\gold-memory-evidence-20261215`.
It contains the original view definitions, before/after results, and the Kafka
acceptance report. The comparison covers all source signatures, all result
signatures, all publication columns and physical Gold row totals.

The SQL regression test runs against the existing local ClickHouse engine
using inline data without writing production tables.

```powershell
Set-Location D:\DO_AN_TTTN_v1\Smart_Data_Models
$env:GOLD_MEMORY_SQL_TEST = '1'
python -m pytest --confcutdir=de/tests/gold de/tests/gold/test_signature_memory.py de/tests/gold/test_migration_profile.py -q
```

To roll back SQL, apply the saved `rollback-result-signatures.sql` and
`rollback-source-signatures.sql` with `clickhouse-client --multiquery` during
a Gold maintenance pause. Keep the resource limits while diagnosing regressions.
Changing limits requires editing the two XML files and, for container memory,
the Compose definition. No data volume removal or offset reset is needed.

The Kafka acceptance script uses a separate diagnostic topic and retains its
ten messages with automatic deletion disabled. Topic deletion on the
Windows Kafka bind mount caused a directory rename failure and broker shutdown
during the first acceptance cleanup. The broker was stopped and only the
diagnostic topic folder was moved to the evidence directory before recovery.
The script no longer deletes topics. Keep this Windows bind-mount limitation
in mind when planning Kafka storage maintenance.

Lower memory use can cost additional query time. The controlled signature
benchmark decreased peak memory from 705 MiB to 457 MiB, while runtime rose
from 2.6 to 3.8 seconds. A concurrent publication and metrics read took about
7 to 9 seconds. These are short checks on the existing dataset, without a new
SUMO simulation or a long-duration load test.

## Spring Analytics requests

Spring's catalog reads metadata from the publication record instead of joining
the published marts again. Legacy publications without metadata use a scoped
catalog lookup. Committed metadata matched the catalog for all 23 published
runs during verification.

Selected-run requests use `ResearchGoldSql` to put run and result predicates
directly on the physical scans before grouping or joins. The existing exact
duplicate checks, SHA-256 validation, source invalidations and publication
checks before and after a response are retained. Reads do not modify data.

`ClickHouseQueryExecutor` allows three concurrent Spring queries. Requests wait
for a slot within the existing query deadline. This leaves server capacity for
the ingestion pipeline while the Analytics page loads several datasets.

Run `python scripts/verify_analytics_concurrency.py` from the experiment checkout
with Vite and Spring running. The script uses the local development acceptance
account, or `ANALYTICS_TEST_USER` and `ANALYTICS_TEST_PASSWORD`. It logs in through
Vite, requests all six datasets concurrently, follows pagination and checks the
intersection/window filters. It does not write analytical data. The December 15
report contains 12 successful HTTP requests with a maximum duration of 7.516
seconds, under the unchanged 15-second client timeout.

The live Java parity checks are tagged `live` and compare the selected run with
the original Gold marts. The old nested lane/movement query exceeded the 1 GiB
query limit. Its filter oracle reads the two original marts separately and
applies the same membership rules in Java. All six dataset pages, selected-run
publication status and the lane geometry filter matched the optimized reads.

## Comparison and current catalog validation

The comparison endpoint also scopes status and evidence reads to each selected
run/result at the physical scan. It retains a second row per grain so duplicate
OFFICIAL windows still fail the existing cardinality checks. Successful cached
comparisons continue to require fresh publication signature checks before reuse.

The catalog's signature scan is limited to results referenced by current
publications. Historical results remain stored. Its status, result identity,
revision and reason matched the original publication view for every current run
in the live parity test. This avoids revalidating all historical result revisions
while serving the current catalog.

`python scripts/verify_comparison_concurrency.py` exercises the Fixed/Adaptive
pair from the reported failure through the Vite proxy, alongside the catalog
and both OFFICIAL evaluation/network datasets. The December 15 final report
records nine HTTP 200 responses. Concurrent comparisons took 4.266 and 4.391
seconds, a repeated request took 0.469 seconds, and the catalog took 4.079
seconds. Both runs were compatible and returned five comparison metrics.
An absent run returned NOT_MATERIALIZED with an incompatible comparison and
no invented values. The existing 15-second timeout and memory limits remain.
The report is `comparison-concurrent-acceptance.json` in the evidence directory.
