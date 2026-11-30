"""Collective overflow and exact-result fallback regressions."""
import time

import pytest

from de.gold_runtime.business_clickhouse import IsolatedClickHouseRows
from de.gold_runtime.business_publication import DivergentResult, PhysicalRow
from de.gold_runtime.business_selection import QueryBudgetExceeded, QueryTimeout, read_many_exact
from de.tests.gold_runtime.test_stage_a_business_clickhouse import FixtureClient, _ROWS


@pytest.mark.parametrize('distribution', [(47, 0, 0), (30, 12, 5), (17, 5, 25)])
def test_collective_sentinel_detects_overflow_before_dedup(distribution):
    client = FixtureClient()
    target = IsolatedClickHouseRows(client, 'stage_a_probe_' + '0' * 16)
    rid = 'a' * 64
    target.insert(rid, _ROWS)
    for (grain, count) in zip(('direction', 'intersection', 'network'), distribution):
        name = target._name(grain)
        client.tables[name] = client.tables[name] * count
    with pytest.raises(DivergentResult, match='inspection cap'):
        target.read_many([rid])


def test_identical_duplicates_within_collective_limit():
    client = FixtureClient()
    target = IsolatedClickHouseRows(client, 'stage_a_probe_' + '0' * 16)
    rid = 'a' * 64
    target.insert(rid, _ROWS)
    for name in client.tables:
        client.tables[name] *= 15
    assert target.read_many([rid])[rid] == _ROWS
    assert len(target.read(rid, limit=47)) == 45  # Legacy read remains raw.


class Rows:
    def __init__(self, values):
        self.values = values
        self.calls = []

    def read(self, rid, *, limit):
        self.calls.append((rid, limit))
        return self.values[:limit]


def test_divergent_duplicate_and_bytes_fail():
    target = Rows([PhysicalRow('direction', 'a' * 64, b'a'), PhysicalRow('direction', 'a' * 64, b'b')])
    with pytest.raises(DivergentResult, match='Divergent'):
        read_many_exact(target, ['f' * 64])
    with pytest.raises(QueryBudgetExceeded):
        read_many_exact(Rows([PhysicalRow('direction', str(i), b'a' * 32768) for i in range(4)]), ['f' * 64])


@pytest.mark.parametrize('ids', [[], ['a' * 64] * 2, ['bad'], ['g' * 64], [f'{i:064x}' for i in range(13)]])
def test_batch_admission(ids):
    with pytest.raises(ValueError):
        read_many_exact(Rows([]), ids)


def test_deadline_and_twelve_id_boundary():
    target = Rows(_ROWS)
    ids = [f'{i:064x}' for i in range(12)]
    assert len(read_many_exact(target, ids)) == 12
    assert target.calls == [(rid, 47) for rid in ids]
    with pytest.raises(QueryTimeout):
        read_many_exact(target, ids, deadline=time.monotonic() - 1)


def test_truncated_query_payload_is_never_verified():
    class Truncated(FixtureClient):
        def query(self,*args,**kwargs):
            result=super().query(*args,**kwargs)
            result.result_rows=[(key,digest,length,body[:-1]) for key,digest,length,body in result.result_rows]
            return result
    client=Truncated()
    target=IsolatedClickHouseRows(client,'stage_a_probe_'+'0'*16)
    target.insert('a'*64,_ROWS)
    with pytest.raises(DivergentResult,match='length or hash'):
        target.read_many(['a'*64])
