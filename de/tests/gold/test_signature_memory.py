"""Exact duplicate/conflict semantics against the local ClickHouse SQL engine."""
import hashlib
import json
import os
from pathlib import Path

import pytest

from de.scripts.verify_gold_query_memory import query

pytestmark = pytest.mark.skipif(os.getenv('GOLD_MEMORY_SQL_TEST') != '1',
                                reason='requires local ClickHouse HTTP endpoint')


def test_result_signatures_preserve_duplicate_conflict_and_payload_hash_rules():
    migration = Path(__file__).resolve().parents[2] / 'migrations/011_bound_gold_signature_memory.sql'
    new_sql = migration.read_text(encoding='utf-8').split(' AS\n', 1)[1].split(';', 1)[0]
    old_sql = '''SELECT simulation_run_id,result_id,row_id,
        any(t.row_hash) AS row_hash,any(t.row_payload_json) AS row_payload_json
        FROM smart_traffic.gold_analytics_rows_v1 t
        GROUP BY simulation_run_id,result_id,row_id
        HAVING uniqExact(tuple(t.row_hash,t.row_payload_json))=1
        AND lower(hex(SHA256(any(t.row_payload_json))))=toString(any(t.row_hash))'''
    payload = '{"metric":1}'
    digest = hashlib.sha256(payload.encode()).hexdigest()
    records = [
        ('valid', digest, payload), ('duplicate', digest, payload), ('duplicate', digest, payload),
        ('payload_conflict', digest, payload), ('payload_conflict', digest, '{"metric":2}'),
        ('hash_conflict', digest, payload), ('hash_conflict', '0'*64, payload),
        ('bad_hash', '0'*64, payload),
        ('empty', hashlib.sha256(b'').hexdigest(), ''),
        ('unicode', hashlib.sha256('đèn 🚦'.encode()).hexdigest(), 'đèn 🚦'),
    ]
    # JSONEachRow input is converted into a typed inline table, never persisted.
    data = '\n'.join(json.dumps(dict(row_id=k,row_hash=h,row_payload_json=p), ensure_ascii=False)
                     for k,h,p in records)
    quoted = data.replace('\\', '\\\\').replace("'", "\\'")
    fixture = '''WITH fixture AS (SELECT 'run' AS simulation_run_id,
        toFixedString(repeat('a',64),64) AS result_id,row_id,
        toFixedString(row_hash,64) AS row_hash,row_payload_json
        FROM format(JSONEachRow,'row_id String,row_hash String,row_payload_json String','%s')) ''' % quoted
    result_signature = '''SELECT simulation_run_id,result_id,count() AS row_count,
        lower(hex(SHA256(arrayStringConcat(arraySort(groupArray(
        concat(toString(row_id),':',toString(row_hash)))),',')))) AS rows_signature FROM (
        %s) GROUP BY simulation_run_id,result_id'''
    outputs = []
    for sql in (result_signature % old_sql, new_sql):
        sql = sql.replace('smart_traffic.gold_analytics_rows_v1', 'fixture')
        result, _ = query(fixture + 'SELECT * FROM (' + sql + ') ORDER BY simulation_run_id,result_id FORMAT JSONEachRow')
        outputs.append([json.loads(line) for line in result.splitlines()])
    assert outputs[0] == outputs[1]
    assert outputs[1][0]['row_count'] == '4'


def test_v1_gold_applies_memory_migration_after_publication_views():
    from de.scripts.migrate_clickhouse import select_migrations
    paths = select_migrations(Path('de/migrations'), v1_gold=True)
    assert [p.name for p in paths][-3:] == [
        '010_create_gold_analytics_v1.sql', '011_bound_gold_signature_memory.sql', '012_los23_studies.sql']
