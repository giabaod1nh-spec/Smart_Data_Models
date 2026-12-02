"""Physical session checks are opt-in and never assume an endpoint is disposable."""

import os
from types import SimpleNamespace

import pytest

from de.gold_runtime.business_session import computation_session


def test_unique_pinned_sessions_cleanup_and_guards(monkeypatch):
    calls, closed, commands = [], [], []
    def factory(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(command=lambda sql: commands.append(sql),close=lambda: closed.append(True))
    monkeypatch.setattr('de.gold_runtime.business_session.clickhouse_connect.get_client',factory)
    db = 'stage_a_probe_' + '0'*16
    for _ in range(2):
        with computation_session(dict(host='127.0.0.1'),db):
            pass
    assert calls[0]['session_id'] != calls[1]['session_id']
    assert calls[0]['query_retries'] == 0
    assert calls[0]['settings']['max_memory_usage'] == 268435456
    assert calls[0]['settings']['result_overflow_mode'] == 'throw'
    assert len(closed) == 2 and len(commands) == 12
    with pytest.raises(ValueError):
        with computation_session(dict(session_id='shared'),db):
            pass
    with pytest.raises(ValueError):
        with computation_session({},'smart_traffic'):
            pass


def test_network_retry_keeps_sql_routing_and_existing_lane_backoff(monkeypatch):
    from de.gold_runtime.business_sql_engine import BusinessSqlEngine,SqlInputUnavailable
    engine=BusinessSqlEngine(None,{},'stage_a_probe_'+'0'*16)
    def unavailable(*args): raise ConnectionError('ambiguous session')
    monkeypatch.setattr(engine,'_compute',unavailable)
    with pytest.raises(SqlInputUnavailable) as failure:
        engine.compute({}, {})
    assert failure.value.retryable is True and failure.value.code=='SQL_INPUT_UNAVAILABLE'


@pytest.mark.skipif(os.environ.get('STAGE_A_CH_PROBE') != '1',
                    reason='requires an explicitly allocated isolated ClickHouse endpoint')
def test_physical_temporary_session_persistence_isolation_and_rebuild():
    connection = dict(host=os.environ['STAGE_A_CH_PROBE_HOST'],
        port=int(os.environ['STAGE_A_CH_PROBE_PORT']),username=os.environ['STAGE_A_CH_PROBE_USER'],
        password=os.environ.get('STAGE_A_CH_PROBE_PASSWORD',''),connect_timeout=2,send_receive_timeout=5)
    database = os.environ['STAGE_A_CH_PROBE_DATABASE']
    with computation_session(connection,database) as first:
        first.command('CREATE TEMPORARY TABLE tmp_expected_slot (value UInt64)')
        first.command('INSERT INTO tmp_expected_slot VALUES (42)')
        assert first.query('SELECT value FROM tmp_expected_slot').result_rows == [(42,)]
        with computation_session(connection,database) as second:
            assert second.query("EXISTS TABLE tmp_expected_slot").result_rows == [(0,)]
            second.command('CREATE TEMPORARY TABLE tmp_expected_slot (value UInt64)')
            second.command('INSERT INTO tmp_expected_slot VALUES (7)')
            assert second.query('SELECT value FROM tmp_expected_slot').result_rows == [(7,)]
        assert first.query('SELECT value FROM tmp_expected_slot').result_rows == [(42,)]
    with computation_session(connection,database) as rebuilt:
        assert rebuilt.query('EXISTS TABLE tmp_expected_slot').result_rows == [(0,)]
        rebuilt.command('CREATE TEMPORARY TABLE tmp_expected_slot (value UInt64)')
        rebuilt.command('INSERT INTO tmp_expected_slot VALUES (42)')
        assert rebuilt.query('SELECT value FROM tmp_expected_slot').result_rows == [(42,)]


@pytest.mark.skipif(os.environ.get('STAGE_A_CH_PROBE')!='1',reason='requires disposable physical ClickHouse')
def test_physical_runtime_grants_enforce_the_immutable_boundary():
    from de.tests.gold_runtime.test_business_sql_engine import connection,restricted_writer
    from de.gold_runtime.business_session import verify_append_only
    database=os.environ['STAGE_A_CH_PROBE_DATABASE']
    from clickhouse_connect.driver.exceptions import DatabaseError
    from uuid import uuid4
    table=database+'.permission_probe_'+uuid4().hex
    with computation_session(connection(),database) as admin, restricted_writer(admin,database) as roles:
        admin.command(f'CREATE TABLE {table} (id UInt64,value UInt64) ENGINE=MergeTree ORDER BY id')
        try:
            with computation_session(roles[0],database) as writer, computation_session(roles[1],database) as reader:
                verify_append_only(writer,database)
                verify_append_only(reader,database,writer=False)
                writer.command(f'INSERT INTO {table} SELECT toUInt64(0),toUInt64(0) WHERE 0')
                with pytest.raises(DatabaseError,match='ACCESS_DENIED'):
                    reader.command(f'INSERT INTO {table} SELECT toUInt64(0),toUInt64(0) WHERE 0')
                for sql in (f'ALTER TABLE {table} UPDATE value=1 WHERE 0',f'ALTER TABLE {table} DELETE WHERE 0',
                            f'TRUNCATE TABLE {table}',f'DROP TABLE {table}'):
                    with pytest.raises(DatabaseError,match='ACCESS_DENIED'): writer.command(sql)
                    with pytest.raises(DatabaseError,match='ACCESS_DENIED'): reader.command(sql)
        finally:
            admin.command(f'DROP TABLE IF EXISTS {table}')


@pytest.mark.skipif(os.environ.get('STAGE_A_CH_PROBE')!='1',reason='requires disposable physical ClickHouse')
def test_physical_query_row_byte_and_memory_guards():
    from de.tests.gold_runtime.test_business_sql_engine import connection
    from clickhouse_connect.driver.exceptions import DatabaseError
    with computation_session(connection(),os.environ['STAGE_A_CH_PROBE_DATABASE']) as client:
        with pytest.raises(DatabaseError,match='TOO_MANY_ROWS'):
            client.query('SELECT number FROM numbers(2)',settings={'max_result_rows':1,'result_overflow_mode':'throw'})
        with pytest.raises(DatabaseError,match='TOO_MANY_ROWS_OR_BYTES'):
            client.query("SELECT repeat(toString(number),32) FROM numbers(10000)",
                         settings={'max_result_bytes':1024,'max_block_size':128,'result_overflow_mode':'throw'})
        with pytest.raises(DatabaseError,match='MEMORY_LIMIT_EXCEEDED'):
            client.query('SELECT groupArray(number) FROM numbers(1000000)',settings={'max_memory_usage':1048576})
        with pytest.raises(DatabaseError,match='TIMEOUT_EXCEEDED'):
            client.query('SELECT sum(cityHash64(number)) FROM numbers(1000000000)',
                         settings={'max_execution_time':0.05,'timeout_overflow_mode':'throw'})
