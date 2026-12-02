# Java Gold serving configuration

The public `/api/analytics/v1` routes execute Java inside the existing Spring application. Python Gold HTTP serving and port 18095 are not required. Existing `/api/analytics/...` mart routes keep their original data source and DTOs; this change does not connect those React routes to the new immutable Gold output.

Export these values before starting Spring:

- `APP_GOLD_SERVING_ENABLED=true`
- `GOLD_SERVING_AUTHORITY_REGISTRY=<absolute operator registry JSON>`
- `GOLD_SERVING_CURSOR_SIGNING_SECRET=<private random secret, at least 32 UTF-8 bytes>`
- The ClickHouse username/password environment variables named by each registry entry.

There is no default signing secret and no internal FastAPI transport token. Restart Spring when rotating the signing secret; prior handles become invalid or expired and clients reopen their selectors. ADMIN authentication still uses the existing Spring session.

The operator registry retains the validated v1 routing/attestation shape used by Python. It binds run identity, an allocated `stage-a-gold-*/checkpoint.sqlite3` authority, the ClickHouse target identity, and optional source qualification manifest. It is configuration, not a publication database. Never copy a live authority to make it readable. Each entry needs a separate SELECT-only ClickHouse credential with the three explicit grants on `gold_v1_direction_window`, `gold_v1_intersection_window`, and `gold_v1_network_window`. No wildcard grants, roles, write privileges, or access to `gold_verified_*` inputs are accepted.

Spring uses SQLite JDBC `mode=ro`, `query_only=ON`, short snapshots, schema v2/v3 checks, and the Python isolation marker. On Windows it verifies the native file volume/128-bit ID and rejects reparse points and multiply-linked files. On POSIX it verifies device/inode and link count. Give the Spring account read access to the actual DB, identity marker, WAL and SHM files. Validate concurrent reader/writer access on the deployed local filesystem; network filesystems with uncertain SQLite locking are unsupported.

Host Spring must use host-visible paths. A future container deployment needs the same writer-owned directory visible at an explicit container path; the Python mount stays writable. Do not substitute Compose's ordinary `gold_v1/checkpoint.sqlite3` unless it has the compatible Business authority schema and isolation marker. The accepted current Gold environment uses isolated `stage_a_probe_*` databases; this release does not migrate production Gold.

Focused tests use the generated Python contract vectors under `src/test/resources/gold-reader`. To run actual physical acceptance:

```powershell
$env:JAVA_HOME='C:\Program Files\Java\jdk-21'
python -m scripts.run_java_gold_physical_acceptance --output server/target/java-gold-physical --docker-admin-container de-clickhouse
```

Run this from the repository root against your local isolated ClickHouse. The runner creates a fresh database/account, runs real Spring ADMIN, read-only grants, integrity, and concurrent Python-writer/Java-reader checks, and removes only its own database/accounts. Without Docker administrator setup, inject `GOLD_TEST_CH_ADMIN_USER` and `GOLD_TEST_CH_ADMIN_PASSWORD` privately. Never run negative write tests against production.

For read-only verification of retained canonical-source publications, use `scripts.run_java_gold_retained_acceptance --registry <registry> --output <new evidence directory> --container <isolated container>`. Optional `--reader-port` is only a test port alias to the same retained physical database; it does not rewrite the authority target.

The old Python serving package remains an explicit regression/equivalence reference because Gold tests and fixture exporters import its selectors, registry, and serializers. Its launcher refuses ordinary startup. The historical runner requires `--python-reference`; normal retained acceptance dispatches to Java. No DE writer, publication CAS, Simulation Control FastAPI dependency, Realtime component, or shared canonical/hash code was removed.
