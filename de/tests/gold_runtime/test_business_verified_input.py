"""Unit fault tests; physical acceptance is a separate opt-in gate."""

from types import SimpleNamespace

import pytest

from de.gold_runtime.business_publication import DivergentResult
from de.gold_runtime.business_state import BusinessState, IsolatedBusinessStore
from de.gold_runtime.business_verified_input import VerifiedInputMaterializer, analytical_object
from de.tests.gold_runtime.test_stage_a_business_state import staged_v1, opened


class Rows:
    def __init__(self):
        self.rows = []
        self.reads = 0
        self.ambiguous = False

    def query(self, *args, **kwargs):
        self.reads += 1
        return SimpleNamespace(result_rows=self.rows)

    def insert(self, table, data, **kwargs):
        self.rows.extend(data)
        if self.ambiguous:
            self.ambiguous = False
            raise ConnectionError('outcome unknown')


def fact():
    return dict(namespace='live',binding_id='binding',run_key='a'*64,topology_digest='topology',
        source_manifest_identity='b'*64,fact_schema_version='gold_direction_v1',event_id='a'*64,event_revision=1,
        source_transition_hash='c'*64,source_bundle_hash='d'*64,event_time_us=0,cycle=1,
        intersection_id='A',direction_id='East',vehicle_count=0,stopped_count=None,moving_speed_kmh=None,
        measurement_run_key=None,measurement_revision=None,measurement_digest=None,
        queue_measurement_id=None,queue_method=None,queue_scope_digest=None,queue_value_m=None,
        occupancy_measurement_id=None,occupancy_method=None,occupancy_scope_digest=None,occupancy_value_pct=None)


def test_first_write_readback_and_reuse_without_full_reads(staged_v1):
    client = Rows()
    with opened(staged_v1, IsolatedBusinessStore) as (store, ledger):
        target = VerifiedInputMaterializer(BusinessState(store,'live',ledger.token),client,'stage_a_probe_'+'0'*16)
        identity = target.ensure('FACT',fact())
        reads = client.reads
        assert target.ensure('FACT',fact()) == identity
        assert client.reads == reads
        assert store.conn.execute('SELECT state FROM business_materialization').fetchone()[0] == 'VERIFIED'
        assert analytical_object('FACT',dict(fact(),vehicle_count=None))[0] != identity


def test_ambiguous_insert_reconciles_before_retry(staged_v1):
    client = Rows()
    client.ambiguous = True
    with opened(staged_v1, IsolatedBusinessStore) as (store, ledger):
        target = VerifiedInputMaterializer(BusinessState(store,'live',ledger.token),client,'stage_a_probe_'+'0'*16)
        with pytest.raises(ConnectionError):
            target.ensure('FACT',fact())
        assert store.conn.execute('SELECT state FROM business_materialization').fetchone()[0] == 'WRITING'
        target.ensure('FACT',fact())
        assert len(client.rows) == 1


@pytest.mark.parametrize('duplicate', [False,True])
def test_physical_values_and_duplicate_rows_rejected_before_verified(staged_v1,duplicate):
    client = Rows()
    _, _, expected = analytical_object('FACT',fact())
    values = list(expected.values())
    if duplicate:
        client.rows = [values,values]
    else:
        values[list(expected).index('vehicle_count')] = 123
        client.rows = [values]
    with opened(staged_v1, IsolatedBusinessStore) as (store, ledger):
        target = VerifiedInputMaterializer(BusinessState(store,'live',ledger.token),client,'stage_a_probe_'+'0'*16)
        with pytest.raises(DivergentResult):
            target.ensure('FACT',fact())
        assert store.conn.execute('SELECT state FROM business_materialization').fetchone()[0] == 'BLOCKED'


@pytest.mark.parametrize('changes',[{'vehicle_count':1.5},{'vehicle_count':2**32},
    {'moving_speed_kmh':float('inf')},{'occupancy_value_pct':101},{'event_id':'short'}])
def test_invalid_unattested_fact_values_fail_closed(changes):
    with pytest.raises((ValueError,OverflowError)):
        analytical_object('FACT',dict(fact(),**changes))


def test_every_physical_fact_column_is_required():
    content=fact()
    del content['queue_scope_digest']
    with pytest.raises(ValueError,match='every migration-009'):
        analytical_object('FACT',content)
