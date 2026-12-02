"""First-write physical attestation for append-only isolated analytical input.

No window aggregation uses this readback path after an object is VERIFIED.
The caller supplies canonical values from a durable, verified SQLite seal.
"""

import re
import time
from pathlib import Path
from functools import lru_cache
from math import isfinite
from uuid import uuid4

from de.gold_runtime.business_publication import DivergentResult
from de.silver.incremental_contract import canonical_bytes, canonical_hash

TABLES = {
    "FACT": ("gold_verified_direction_fact_v1", "fact_version_id", "fact_content_hash", "gold-direction-content-v1"),
    "MANIFEST": ("gold_verified_window_manifest_v1", "verified_input_id", "manifest_content_hash", "gold-window-manifest-v1"),
    "MEMBER": ("gold_verified_window_member_v1", None, "member_content_hash", "gold-window-member-v1"),
}


@lru_cache(maxsize=1)
def analytical_schema():
    migration=Path(__file__).resolve().parents[1]/'migrations'/'009_create_gold_verified_analytics_v1.sql'
    sql=migration.read_text(encoding='utf-8-sig')
    return {table:(tuple(re.findall(r'(\w+)\s+((?:LowCardinality|Nullable|FixedString)\([^\n,]*?\)|(?:String|UInt\d+|Float64))(?=\s*[,\n]|$)',body)),key)
            for table,body,key in re.findall(r'CREATE TABLE smart_traffic\.(\w+)\s*\((.*?)\)\s*ENGINE = MergeTree\s*ORDER BY \((.*?)\)',sql,re.S)}


def initialize_verified_tables(client,database):
    """Explicit migration entry point for a caller-allocated disposable database."""
    if not re.fullmatch(r'stage_a_probe_[0-9a-f]{16}',database):
        raise ValueError('Analytical schema requires an isolated database')
    migration=Path(__file__).resolve().parents[1]/'migrations'/'009_create_gold_verified_analytics_v1.sql'
    for statement in migration.read_text(encoding='utf-8-sig').split(';'):
        statement=statement.strip()
        if not statement or statement.startswith('CREATE DATABASE'):
            continue
        statement=statement.replace('smart_traffic.',database+'.').replace('CREATE TABLE ','CREATE TABLE IF NOT EXISTS ',1)
        client.command(statement)
    verify_analytical_schema(client,database)


def verify_analytical_schema(client,database):
    if not re.fullmatch(r'stage_a_probe_[0-9a-f]{16}',database):
        raise ValueError('Analytical schema requires an isolated database')
    for table,(expected,key) in analytical_schema().items():
        actual=client.query('SELECT name,type FROM system.columns WHERE database={db:String} AND table={table:String} ORDER BY position',
            parameters={'db':database,'table':table}).result_rows
        if tuple(actual)!=expected:
            raise DivergentResult('Verified analytical schema columns differ from migration 009')
        metadata=client.query('SELECT engine,sorting_key FROM system.tables WHERE database={db:String} AND name={table:String}',
            parameters={'db':database,'table':table}).result_rows
        if len(metadata)!=1 or metadata[0][0]!='MergeTree' or metadata[0][1].replace(' ','')!=key.replace(' ',''):
            raise DivergentResult('Verified analytical MergeTree ordering differs from migration 009')


def analytical_object(kind, content):
    """Bind canonical physical values; derived ID/hash columns are excluded."""
    table, identity_column, hash_column, domain = TABLES[kind]
    if hash_column in content or (kind == "FACT" and identity_column in content):
        raise ValueError("Content must exclude its derived identity/hash")
    row = dict(content)
    digest = canonical_hash([domain, row])
    row[hash_column] = digest
    if kind == "FACT":
        row[identity_column] = canonical_hash(["gold-direction-fact-id-v1", digest])
    expected_columns=analytical_schema()[table][0]
    if set(row)!={name for name,_ in expected_columns}:
        raise ValueError('Analytical object must cover every migration-009 physical column')
    for name,datatype in expected_columns:
        value=row[name]
        if value is None and not datatype.startswith('Nullable('):
            raise ValueError('Non-null analytical column is missing')
        if datatype.startswith('UInt') and (type(value) is not int or not 0<=value<2**int(datatype[4:])):
            raise ValueError('Analytical integer column is out of range')
        if 'FixedString(64)' in datatype and value is not None:
            if not isinstance(value,str) or not re.fullmatch('[0-9a-f]{64}',value):
                raise ValueError('Analytical hash identity must be 64 lowercase hexadecimal characters')
    if kind=='FACT':
        for name in ('vehicle_count','stopped_count'):
            value=row[name]
            if value is not None and (type(value) is not int or not 0<=value<2**32):
                raise ValueError('Analytical counts must be nullable UInt32 integers')
        for name in ('moving_speed_kmh','queue_value_m','occupancy_value_pct'):
            value=row[name]
            maximum=100 if name=='occupancy_value_pct' else 2**53-1
            if value is not None and (type(value) not in (int,float) or not isfinite(value) or not 0<=value<=maximum):
                raise ValueError('Analytical numeric measurement is not normalized')
    if kind=='MANIFEST':
        from de.gold_runtime.business_identity import validate_mode
        validate_mode(row['pressure_compute_mode'],row['pressure_definition_digest'] is not None)
        if row['identity_version']!=2 or row['computation_version']!='clickhouse_gold_v1':
            raise ValueError('Analytical manifest requires the pinned v2 computation version')
    if kind=='MEMBER' and any(row[name] not in (0,1) for name in ('claim_eligible','queue_eligible','occupancy_eligible')):
        raise ValueError('Analytical eligibility mask is not a bit')
    if kind == "MEMBER":
        identity = canonical_hash([row["verified_input_id"], row["event_id"],
                                   row["intersection_id"], row["direction_id"]])
    else:
        identity = row[identity_column]
    return identity, digest, row


class VerifiedInputMaterializer:
    def __init__(self, state, client, database):
        if not re.fullmatch(r"stage_a_probe_[0-9a-f]{16}", database):
            raise ValueError("Verified input requires an isolated Stage A database")
        self.state, self.client, self.database = state, client, database
        self.settings = dict(max_execution_time=5, max_threads=1, max_memory_usage=268435456)

    def ensure(self, kind, content):
        object_id, content_hash, expected = analytical_object(kind, content)
        table, identity_column, _, _ = TABLES[kind]
        key = canonical_hash(["gold-materialization-v1", kind, object_id])
        claim = uuid4().hex
        now = time.time()
        with self.state._tx() as db:
            db.execute("INSERT OR IGNORE INTO business_materialization "
                       "(idempotency_key,object_kind,object_id,content_hash,state,updated_at) "
                       "VALUES (?,?,?,?,'PENDING',?)", (key, kind, object_id, content_hash, now))
            receipt = db.execute("SELECT * FROM business_materialization WHERE idempotency_key=?", (key,)).fetchone()
            if receipt["content_hash"] != content_hash or receipt["state"] == "BLOCKED":
                raise DivergentResult("Analytical materialization identity diverged or is blocked")
            if receipt["state"] == "VERIFIED":
                return object_id
            if receipt['state']=='WRITING':
                # The namespace OS lock and fenced SQLite transaction establish
                # the sole current writer. Reconcile before any repeated INSERT.
                db.execute("UPDATE business_materialization SET state='PENDING',claim_lease_token=NULL,"
                           "claim_token=NULL,verified_at=NULL,updated_at=? WHERE idempotency_key=?",
                           (now,key))
            db.execute("UPDATE business_materialization SET state='WRITING',attempts=attempts+1,"
                       "claim_lease_token=?,claim_token=?,verified_at=NULL,updated_at=? WHERE idempotency_key=?",
                       (self.state.lease_token, claim, now, key))
        columns = list(expected)
        if any(not re.fullmatch(r"[a-z_][a-z0-9_]*", column) for column in columns):
            raise ValueError("Invalid analytical column")
        predicates = [identity_column] if identity_column else ["verified_input_id", "event_id", "intersection_id", "direction_id"]
        predicates = ["namespace", *predicates]
        where = " AND ".join(column + "={" + column + ":String}" for column in predicates)
        parameters = {column: expected[column] for column in predicates}
        query = f"SELECT {','.join(columns)} FROM {self.database}.{table} WHERE {where} LIMIT 2"

        def read():
            return self.client.query(query, parameters=parameters, settings=self.settings).result_rows

        try:
            rows = read()
            if not rows:
                self.client.insert(f"{self.database}.{table}", [[expected[column] for column in columns]],
                                   column_names=columns, settings=self.settings)
                rows = read()
            normalized = []
            for physical in rows:
                normalized.append({column: value.decode('utf-8') if isinstance(value, bytes) else value
                                   for column, value in zip(columns, physical)})
            # Full physical values participate in comparison; stored hashes alone are insufficient.
            if len(normalized) != 1 or canonical_bytes(normalized[0]) != canonical_bytes(expected):
                raise DivergentResult("Physical analytical values or occurrence count differ")
        except (DivergentResult,ValueError,TypeError,OverflowError,UnicodeError) as failure:
            with self.state._tx() as db:
                db.execute("UPDATE business_materialization SET state='BLOCKED',error_code='PHYSICAL_DIVERGENCE',"
                           "claim_token=NULL,claim_lease_token=NULL,verified_at=NULL WHERE idempotency_key=? AND claim_token=?",
                           (key, claim))
            if isinstance(failure,DivergentResult):
                raise
            raise DivergentResult('Physical analytical columns cannot be canonicalized') from None
        # An ambiguous network error deliberately leaves WRITING: retry reads before inserting.
        with self.state._tx() as db:
            changed = db.execute("UPDATE business_materialization SET state='VERIFIED',verified_at=?,updated_at=?,"
                                "claim_token=NULL,claim_lease_token=NULL,error_code=NULL "
                                "WHERE idempotency_key=? AND claim_token=? AND claim_lease_token=?",
                                (time.time(),time.time(),key,claim,self.state.lease_token)).rowcount
            if changed != 1:
                raise DivergentResult("Materialization claim changed during readback")
        return object_id
