"""Save and compare Gold results around migration 011 on an existing database.

Only the apply phase changes the server, replacing two views without modifying tables.
The saved original DDL is a rollback artifact. Run baseline with Gold stopped
so publication writes cannot invalidate the comparison.
"""
import argparse
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path


def query(sql, *, settings=None, query_id=None):
    params = dict(max_threads=2, max_block_size=1024,
                  optimize_aggregation_in_order=1, max_memory_usage=1073741824,
                  max_execution_time=45)
    params.update(settings or {})
    if query_id:
        params['query_id'] = query_id
    url = 'http://localhost:8123/?' + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, data=sql.encode()), timeout=60) as response:
        result = response.read().decode()
        summary = json.loads(response.headers.get('X-ClickHouse-Summary', '{}'))
    return result, summary


QUERIES = {
    'source_signatures': 'SELECT * FROM smart_traffic.gold_analytics_source_signatures_v1 ORDER BY simulation_run_id',
    'result_signatures': 'SELECT * FROM smart_traffic.gold_analytics_result_signatures_v1 ORDER BY simulation_run_id,result_id',
    'publication': 'SELECT * FROM smart_traffic.gold_analytics_publication_status_v1 ORDER BY simulation_run_id',
    'physical_gold': '''SELECT table,sum(rows) FROM system.parts
        WHERE active AND database='smart_traffic'
        AND table IN ('gold_analytics_rows_v1','gold_analytics_publications_v1')
        GROUP BY table ORDER BY table''',
}


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('phase', choices=['before', 'apply', 'after'])
    parser.add_argument('--evidence', type=Path, required=True)
    args = parser.parse_args()
    args.evidence.mkdir(parents=True, exist_ok=True)
    baseline = args.evidence / 'before.json'
    if args.phase == 'apply':
        assert baseline.exists(), 'Capture baseline before applying migration'
        migration = Path(__file__).resolve().parents[1] / 'migrations/011_bound_gold_signature_memory.sql'
        for statement in migration.read_text(encoding='utf-8').split(';'):
            if statement.strip():
                query(statement)
        print('Applied migration 011. No data table changed.', flush=True)
        return
    if args.phase == 'before':
        for name in ('source_signatures', 'result_signatures', 'logical_rows'):
            rollback = args.evidence / ('rollback-' + name.replace('_', '-') + '.sql')
            if not rollback.exists():
                original, _ = query(f'SHOW CREATE TABLE smart_traffic.gold_analytics_{name}_v1 FORMAT TSVRaw')
                rollback.write_text(original.replace('CREATE VIEW ', 'CREATE OR REPLACE VIEW ', 1) + ';\n', encoding='utf-8')
    results = {}
    for name, sql in QUERIES.items():
        start = time.monotonic()
        rows, summary = query(sql + ' FORMAT JSONEachRow',
            settings={'max_memory_usage': 2684354560} if args.phase == 'before' else None,
            query_id=f'gold-memory-{args.phase}-{name}-{int(time.time())}')
        results[name] = dict(rows=rows, elapsed_sec=round(time.monotonic()-start, 3), summary=summary)
        print(name, results[name]['elapsed_sec'], summary, flush=True)
    target = args.evidence / (args.phase + '.json')
    target.write_text(json.dumps(results, indent=2), encoding='utf-8')
    if args.phase == 'after':
        before = json.loads(baseline.read_text(encoding='utf-8'))
        for name in QUERIES:
            assert results[name]['rows'] == before[name]['rows'], f'{name} changed. Inspect evidence before restarting Gold.'
        print('PASS: all source signatures, result signatures, publication rows and physical Gold totals unchanged.', flush=True)


if __name__ == '__main__':
    main()
