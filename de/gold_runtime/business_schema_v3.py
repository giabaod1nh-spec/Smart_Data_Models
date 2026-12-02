"""Transactional, isolated-only migration of the immutable Business FK chain."""

import re
import sqlite3

from de.gold_runtime.checkpoint_store import CoreStateFault

CHAIN = ("business_obligation", "business_result", "business_publication",
         "business_publication_verification")

_IDENTITY_FIELDS=('id','window_id','generation','work_id','input_hash','binding_id','scope_id',
    'definition_set','source_semantics','coverage_policy','population_digest','metadata_digest','codec',
    'projection','projection_hash','identity_version','computation_version','sealed_input_hash','pressure_compute_mode')
IDENTITY_GUARD=("CREATE TRIGGER IF NOT EXISTS business_obligation_identity_immutable BEFORE UPDATE OF "
    +','.join(_IDENTITY_FIELDS)+" ON business_obligation WHEN "
    +' OR '.join('NEW.'+name+' IS NOT OLD.'+name for name in _IDENTITY_FIELDS)
    +" BEGIN SELECT RAISE(ABORT,'Business obligation identity is immutable'); END")

LEDGER = """CREATE TABLE business_materialization (
 idempotency_key TEXT PRIMARY KEY,
 object_kind TEXT NOT NULL CHECK(object_kind IN ('FACT','MANIFEST','MEMBER')),
 object_id TEXT NOT NULL, content_hash TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('PENDING','WRITING','VERIFIED','BLOCKED')),
 attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts>=0),
 claim_lease_token TEXT, claim_token TEXT, updated_at REAL NOT NULL,
 verified_at REAL, error_code TEXT,
 UNIQUE(object_kind,object_id),
 CHECK((state='PENDING' AND claim_lease_token IS NULL AND claim_token IS NULL AND verified_at IS NULL)
 OR (state='WRITING' AND claim_lease_token IS NOT NULL AND claim_token IS NOT NULL AND verified_at IS NULL)
 OR (state='VERIFIED' AND claim_lease_token IS NULL AND claim_token IS NULL AND verified_at IS NOT NULL AND error_code IS NULL)
 OR (state='BLOCKED' AND claim_lease_token IS NULL AND claim_token IS NULL AND verified_at IS NULL AND error_code IS NOT NULL))
)"""

V3_COLUMNS = """
 identity_version INTEGER NOT NULL DEFAULT 1 CHECK(identity_version IN (1,2)),
 computation_version TEXT NOT NULL DEFAULT 'python_v1',
 sealed_input_hash TEXT,
 pressure_compute_mode TEXT,
 CHECK((identity_version=1 AND computation_version='python_v1'
        AND sealed_input_hash IS NULL AND pressure_compute_mode IS NULL)
 OR (identity_version=2 AND computation_version='clickhouse_gold_v1'
     AND sealed_input_hash IS NOT NULL AND length(sealed_input_hash)=64
     AND pressure_compute_mode IS NOT NULL
     AND pressure_compute_mode IN ('sql_decimal_v1','python_decimal_v1','disabled_v1'))),
"""


def migrate(db, checkpoint, *, barrier=None):
    """Caller has verified the disposable marker; no production opener calls this.

    A pre-migration online backup is retained beside this disposable checkpoint.
    A failed transaction preserves schema v2, all legacy bytes and pointer values.
    """
    if db.in_transaction or db.execute("PRAGMA user_version").fetchone()[0] != 2:
        raise CoreStateFault("Expected idle isolated Business schema v2")
    if db.execute("PRAGMA foreign_key_check").fetchall():
        raise CoreStateFault("Pre-migration Business foreign keys differ")
    backup = sqlite3.connect(str(checkpoint) + ".pre-v3.sqlite3")
    try:
        db.backup(backup)
    finally:
        backup.close()
    columns = {name: [r[1] for r in db.execute(f"PRAGMA table_info({name})")] for name in CHAIN}
    before = {name: sorted(tuple(r) for r in db.execute(f"SELECT * FROM {name}")) for name in CHAIN}
    scope_before = [tuple(r) for r in db.execute("SELECT * FROM business_scope ORDER BY id")]
    trigger = db.execute("SELECT sql FROM sqlite_master WHERE name='business_core_generation_fence'").fetchone()[0]
    definitions = {name: db.execute("SELECT sql FROM sqlite_master WHERE name=?", (name,)).fetchone()[0]
                   for name in CHAIN}
    db.execute("PRAGMA foreign_keys=OFF")
    try:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DROP TRIGGER business_core_generation_fence")
        for name in CHAIN:
            sql = definitions[name]
            if name == "business_obligation":
                sql, count = re.subn(r"UNIQUE\(window_id,generation,scope_id,population_digest,metadata_digest,codec\),",
                                     V3_COLUMNS, sql)
                if count != 1:
                    raise CoreStateFault("Unexpected Business obligation v2 schema")
            for original in sorted(CHAIN, key=len, reverse=True):
                sql = re.sub(r"\b" + original + r"\b", original + "_v3", sql)
            db.execute(sql)
            names = ",".join(columns[name])
            db.execute(f"INSERT INTO {name}_v3 ({names}) SELECT {names} FROM {name}")
        for name in reversed(CHAIN):
            db.execute(f"DROP TABLE {name}")
        for name in CHAIN:
            db.execute(f"ALTER TABLE {name}_v3 RENAME TO {name}")
        for version, extra in ((1, ""), (2, ",computation_version,sealed_input_hash")):
            db.execute(f"CREATE UNIQUE INDEX business_obligation_v{version}_key ON business_obligation"
                       f"(window_id,generation,scope_id,population_digest,metadata_digest,codec{extra}) "
                       f"WHERE identity_version={version}")
        db.execute("CREATE INDEX business_obligation_queue ON business_obligation(state,created_at,id)")
        db.execute("CREATE INDEX business_publication_queue ON business_publication(state,retry_at,result_id)")
        db.execute(LEDGER)
        db.execute(trigger)
        if barrier:
            barrier(db)
        for name in CHAIN:
            names = ",".join(columns[name])
            after = sorted(tuple(r) for r in db.execute(f"SELECT {names} FROM {name}"))
            if before[name] != after:
                raise CoreStateFault("Migration changed legacy Business bytes")
        if scope_before != [tuple(r) for r in db.execute("SELECT * FROM business_scope ORDER BY id")]:
            raise CoreStateFault("Migration changed effective pointers")
        if db.execute("PRAGMA foreign_key_check").fetchall():
            raise CoreStateFault("Migration broke Business foreign keys")
        db.execute(IDENTITY_GUARD)
        db.execute("PRAGMA user_version=3")
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.execute("PRAGMA foreign_keys=ON")
