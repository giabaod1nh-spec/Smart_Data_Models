import concurrent.futures
import datetime
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import urllib.request

ROOT = Path(__file__).resolve().parent
SHARED = Path('D:/DO_AN_TTTN_v0')
LEDGER = SHARED / 'de/artifacts/kafka_raw_v1/ledger.sqlite3'
RUN = '0d9d4495-4744-41d5-87f6-c44b6e2784a7'
NAMES = ['do_an_tttn_v0-de-kafka-raw-v1-1', 'smart-traffic-kafka',
         'orion-projector-v1', 'do_an_tttn_v0-de-bronze-v1-1',
         'de-silver-processor', 'de-gold-runtime', 'de-clickhouse']


def db(path):
    return sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)


def get_health(port):
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=10) as r:
            return json.load(r)
    except Exception as exc:
        return {'error': str(exc)}


def snapshot():
    result = dict(run_id=RUN, at=datetime.datetime.now(datetime.timezone.utc).isoformat())
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        result['health'] = dict(zip(map(str, [8097, 8098, 8095, 8096, 8094]),
            pool.map(get_health, [8097, 8098, 8095, 8096, 8094])))
    inspected = json.loads(subprocess.check_output(['docker', 'inspect', *NAMES], text=True))
    result['containers'] = {i['Name']: {'id': i['Id'], 'started_at': i['State']['StartedAt'],
        'restarts': i['RestartCount'], 'status': i['State'].get('Health', {}).get('Status'),
        'image': i['Image']} for i in inspected}
    with db(LEDGER) as source:
        result['raw_progress'] = source.execute('SELECT * FROM partition_progress ORDER BY partition_id').fetchall()
        result['boundaries'] = source.execute('SELECT * FROM initial_source_boundaries ORDER BY partition_id').fetchall()
        result['raw_states'] = source.execute('SELECT state,count(*) FROM deliveries GROUP BY state').fetchall()
        result['integrity_faults'] = source.execute('SELECT * FROM integrity_faults').fetchall()
    for name, table in [('bronze', 'v1_identity'), ('silver', 'silver_v1_event_validity')]:
        with db(SHARED / f'de/artifacts/{name}_v1/checkpoint.sqlite3') as source:
            result[name + '_run'] = source.execute(
                f'SELECT state,count(*),min(simulation_time_seconds),max(simulation_time_seconds) '
                f'FROM {table} WHERE simulation_run_id=? GROUP BY state', (RUN,)).fetchall()
    with db(SHARED / 'Visualize/artifacts/kafka_outbox/v1-outbox.sqlite3') as source:
        result['outbox_run'] = source.execute(
            'SELECT status,count(*) FROM kafka_outbox WHERE simulation_run_id=? GROUP BY status', (RUN,)).fetchall()
    return result


if sys.argv[1] == 'before':
    backup = ROOT / 'ledger-before.sqlite3'
    if backup.exists():
        raise RuntimeError('Refuse to overwrite the original backup')
    with db(LEDGER) as source, sqlite3.connect(backup) as target:
        source.backup(target, pages=1024)
        integrity = target.execute('PRAGMA integrity_check').fetchone()[0]
        assert integrity == 'ok', integrity
    result = snapshot()
    result['backup'] = dict(path=str(backup), bytes=backup.stat().st_size, integrity_check=integrity)
    (ROOT / 'before.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(dict(backup=result['backup'], progress=result['raw_progress'],
        states=result['raw_states'], faults=result['integrity_faults'],
        raw=result['health']['8097']['state']), indent=2), flush=True)
elif sys.argv[1] == 'after':
    before = json.loads((ROOT / 'before.json').read_text(encoding='utf-8'))
    checked = 0
    with db(ROOT / 'ledger-before.sqlite3') as old, db(LEDGER) as live:
        cursor = old.execute('SELECT * FROM deliveries ORDER BY topic,partition_id,offset_value')
        while True:
            page = cursor.fetchmany(64)
            if not page:
                break
            ids = [row[3] for row in page]
            actual = {row[3]: row for row in live.execute(
                'SELECT * FROM deliveries WHERE raw_ingestion_id IN (' + ','.join('?' for _ in ids) + ')', ids)}
            assert all(actual.get(row[3]) == row for row in page), 'Pre-existing delivery changed or missing'
            checked += len(page)
    result = snapshot()
    assert [list(row) for row in result['boundaries']] == before['boundaries'], 'Initial boundaries changed'
    assert not result['integrity_faults'], result['integrity_faults']
    unchanged = []
    for name, old in before['containers'].items():
        if name == '/do_an_tttn_v0-de-kafka-raw-v1-1':
            continue
        current = result['containers'][name]
        assert current['id'] == old['id'] and current['started_at'] == old['started_at'], name
        unchanged.append(name)
    result['preservation'] = dict(old_delivery_rows_compared_exactly=checked,
        old_delivery_rows_unchanged=True, initial_boundaries_unchanged=True,
        other_containers_unchanged=unchanged)
    (ROOT / 'after.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(dict(preservation=result['preservation'], raw_progress=result['raw_progress'],
        bronze_run=result['bronze_run'], silver_run=result['silver_run']), indent=2), flush=True)
else:
    result = snapshot()
    (ROOT / 'progress.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    raw = result['health']['8097']
    silver = result['health']['8095']
    gold = result['health']['8096']
    print(json.dumps(dict(at=result['at'], raw_state=raw.get('state'),
        raw_offsets=raw.get('partition_offsets'), bronze_run=result['bronze_run'],
        silver_run=result['silver_run'], silver_state=silver.get('status'),
        silver_lag=silver.get('metrics', {}).get('source_lag'),
        silver_processed=silver.get('metrics', {}).get('records_processed_total'),
        gold_job=gold.get('analytics_job')), indent=2), flush=True)
