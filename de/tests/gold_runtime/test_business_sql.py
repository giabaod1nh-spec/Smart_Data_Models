"""SQL arithmetic tests use real ClickHouse; v1 remains an independent oracle."""

import os
from dataclasses import asdict
import math

import pytest

from de.gold.business import Claim,DirectionSample,WindowSpec,compute_fixture_window,VERIFIED_DEFINITION
from de.gold_runtime.business_session import computation_session
from de.gold_runtime.business_sql import compute_snapshot,direction_statistics_sql,gold_rows_sql


def test_ordered_reduction_and_safe_arithmetic_are_in_sql():
    sql = direction_statistics_sql()+gold_rows_sql()
    assert 'arrayFold' in sql and 'arraySort' in sql
    assert 'sumKahan' not in sql
    assert 'toInt64(vehicle)-toInt64(stopped)' in sql


@pytest.mark.skipif(os.environ.get('STAGE_A_CH_PROBE')!='1',reason='requires disposable physical ClickHouse')
@pytest.mark.parametrize('duration',[60,300])
@pytest.mark.parametrize('profile',['complete','zero','stopped','partial','invalid_stopped','fractional','missing','precision','different_directions'])
def test_physical_sql_three_grains_match_oracle(duration,profile):
    connection=dict(host=os.environ['STAGE_A_CH_PROBE_HOST'],port=int(os.environ['STAGE_A_CH_PROBE_PORT']),
        username=os.environ['STAGE_A_CH_PROBE_USER'],password=os.environ.get('STAGE_A_CH_PROBE_PASSWORD',''),
        connect_timeout=2,send_receive_timeout=10)
    population=(('A',('East','North')),('B',('West',)))
    slots=tuple(i*duration*50_000 for i in range(20))
    spec=WindowSpec(0,duration,slots,population,slots[-1])
    def sample(direction,index):
        values={'zero':(0,0,None,0,0),'stopped':(10,10,None,8,10),
            'partial':(None,2,None,None,None) if index==0 else (10,2,30.5,7.25,12.5),
            'invalid_stopped':(2,5,30.5,7.25,12.5),
            'precision':(2**32-1,2**32-2,0.1,2**53-1,100),
            'different_directions':(10,2,30.5,index+{'East':0,'North':100,'West':200}[direction],10),
            'fractional':(10,2,[0.1,1e12,2.25][index%3],index*0.1,index*0.3)}
        return DirectionSample(direction,*values.get(profile,(10,2,30.5,7.25,12.5)))
    claims=[Claim(t,t,n,n+str(t),tuple(sample(d,i) for d in ds))
            for n,ds in population for i,t in enumerate(slots) if not (profile=='missing' and i==0)]
    oracle=compute_fixture_window(spec,claims,definition_set=VERIFIED_DEFINITION)
    value=dict(start=0,duration=duration,slots=slots,population=population,
        verified_input=dict(attestations=dict(slot_states=oracle.slot_states)))
    with computation_session(connection,os.environ['STAGE_A_CH_PROBE_DATABASE']) as client:
        client.command('SET prefer_column_name_to_alias=1')
        client.command('CREATE TEMPORARY TABLE tmp_window_rows (intersection_id String,direction_id String,'
            'due_us UInt64,claim_eligible UInt8,queue_eligible UInt8,occupancy_eligible UInt8,'
            'vehicle_count Nullable(UInt32),stopped_count Nullable(UInt32),moving_speed_kmh Nullable(Float64),'
            'queue_value_m Nullable(Float64),occupancy_value_pct Nullable(Float64))')
        inputs=[]
        for n,ds in population:
            for d in ds:
                for i,t in enumerate(slots):
                    missing=profile=='missing' and i==0
                    s=sample(d,i)
                    inputs.append((n,d,t,int(not missing),int(not missing and s.queue_m is not None),
                        int(not missing and s.occupancy_pct is not None),
                        *([None]*5 if missing else [s.vehicles,s.stopped,s.moving_speed_kmh,s.queue_m,s.occupancy_pct])))
        client.insert('tmp_window_rows',list(reversed(inputs)))
        result=compute_snapshot(client,value,VERIFIED_DEFINITION)
        def compare(actual,expected):
            if isinstance(expected,float):
                # Positive bounded ordered sums have at most ~300 rounding operations;
                # 1e-12 exceeds gamma_300 but still rejects business formula errors.
                assert math.isclose(actual,expected,rel_tol=1e-12,abs_tol=1e-12)
            elif isinstance(expected,dict):
                assert actual.keys()==expected.keys()
                for key in expected: compare(actual[key],expected[key])
            elif isinstance(expected,(tuple,list)):
                assert len(actual)==len(expected)
                for left,right in zip(actual,expected): compare(left,right)
            else: assert actual==expected
        compare(asdict(result),asdict(oracle))
        canonical=result.encode()
        client.command('DROP TEMPORARY TABLE tmp_direction_stats')
        client.command('TRUNCATE TABLE tmp_window_rows')
        client.insert('tmp_window_rows',inputs)
        client.command('SET max_threads=2')
        assert compute_snapshot(client,value,VERIFIED_DEFINITION).encode()==canonical
