"""Physical v2 fact→SQL→immutable Gold→SQLite pointer→Reader acceptance."""

import os
import secrets
from contextlib import contextmanager
from dataclasses import asdict

import pytest

from de.gold.business import Claim,DirectionSample,WindowSpec,compute_fixture_window,VERIFIED_DEFINITION
from de.gold_runtime.business_input import qualify_input
from de.gold_runtime.business_materialization import _encode_projection
from de.gold_runtime.business_publication import BusinessPublisher
from de.gold_runtime.business_reader import GoldReader
from de.gold_runtime.business_session import computation_session
from de.gold_runtime.business_sql_engine import BusinessSqlEngine
from de.gold_runtime.business_clickhouse import IsolatedClickHouseRows
from de.gold_runtime.business_state import BusinessState,IsolatedBusinessStore
from de.gold_runtime.business_verified_input import initialize_verified_tables
from de.silver.incremental_contract import canonical_hash
from de.tests.gold_runtime.test_stage_a_business_state import staged_v1,opened


def connection():
    return dict(host=os.environ['STAGE_A_CH_PROBE_HOST'],port=int(os.environ['STAGE_A_CH_PROBE_PORT']),
        username=os.environ['STAGE_A_CH_PROBE_USER'],password=os.environ.get('STAGE_A_CH_PROBE_PASSWORD',''),
        connect_timeout=2,send_receive_timeout=10)


@contextmanager
def restricted_writer(client,database):
    username='gold_sql_test_'+secrets.token_hex(8)
    password=secrets.token_hex(32)
    reader=username+'_reader'
    reader_password=secrets.token_hex(32)
    try:
        client.command(f"CREATE USER {username} IDENTIFIED WITH sha256_password BY '{password}'")
        client.command(f'GRANT SELECT, INSERT ON {database}.* TO {username}')
        client.command(f'GRANT CREATE TEMPORARY TABLE ON *.* TO {username}')
        client.command(f"CREATE USER {reader} IDENTIFIED WITH sha256_password BY '{reader_password}'")
        client.command(f'GRANT SELECT ON {database}.* TO {reader}')
        client.command(f'GRANT CREATE TEMPORARY TABLE ON *.* TO {reader}')
    except Exception:
        raise RuntimeError('Cannot provision the isolated append-only test account') from None
    try:
        yield (dict(connection(),username=username,password=password),
               dict(connection(),username=reader,password=reader_password))
    finally:
        client.command(f'DROP USER IF EXISTS {username}')
        client.command(f'DROP USER IF EXISTS {reader}')


@pytest.mark.skipif(os.environ.get('STAGE_A_CH_PROBE')!='1',reason='requires disposable physical ClickHouse')
@pytest.mark.parametrize('duration',[60,300])
@pytest.mark.parametrize('fault',[None,'pressure_threshold','duplicate_fact','duplicate_member','wrong_due',
                                  'wrong_namespace','wrong_revision','wrong_direction','missing_member','missing_fact','mode_mismatch',
                                  'measured_zero','unavailable','conflict_slot','missing_slot','invalid_time',
                                  'stale_generation','dirty_metadata','ambiguous_gold','crash_before_cas'])
def test_physical_verified_input_sql_publication_reader(staged_v1,duration,fault):
    population=(('A',('East','North')),('B',('West',)))
    slots=tuple(t*1_000_000 for t in range(0,duration,30))
    spec=WindowSpec(0,duration,slots,population,slots[-1])
    facts,claims=[],[]
    # Isolated verified-source test vectors; real canonical-source acceptance is separate.
    salt=secrets.token_hex(8)
    for node,dirs in population:
        for due in slots:
            event=canonical_hash([salt,node,due])
            claims.append(Claim(due,due,node,event,tuple(DirectionSample(d,10,2,30.5,7.25,12.5) for d in dirs)))
            for direction in dirs:
                facts.append(dict(namespace='live',binding_id='binding',run_key='a'*64,
                    topology_digest='topology',source_manifest_identity='b'*64,fact_schema_version='gold_direction_v1',
                    event_id=event,event_revision=1,source_transition_hash='c'*64,source_bundle_hash='d'*64,
                    event_time_us=due,cycle=1,intersection_id=node,direction_id=direction,
                    vehicle_count=10,stopped_count=2,moving_speed_kmh=30.5,
                    measurement_run_key=None,measurement_revision=None,measurement_digest=None,
                    queue_measurement_id=None,queue_method=None,queue_scope_digest=None,queue_value_m=7.25,
                    occupancy_measurement_id=None,occupancy_method=None,occupancy_scope_digest=None,occupancy_value_pct=12.5))
    if fault=='conflict_slot':
        from dataclasses import replace
        spec=replace(spec,conflicted_slots=(('A',slots[0]),))
    if fault in ('missing_slot','invalid_time'):
        from dataclasses import replace
        event=next(c.event_id for c in claims if c.intersection=='A' and c.due_us==slots[0])
        if fault=='missing_slot':
            claims=[c for c in claims if c.event_id!=event]
            facts=[f for f in facts if f['event_id']!=event]
        else:
            claims=[replace(c,actual_us=c.actual_us+1) if c.event_id==event else c for c in claims]
            facts=[dict(f,event_time_us=f['event_time_us']+1) if f['event_id']==event else f for f in facts]
    definition=None
    methods=[]
    if fault in ('pressure_threshold','measured_zero','unavailable'):
        from de.gold.pressure import PressureDefinition
        from dataclasses import replace
        definition=PressureDefinition('physical_policy_v1',80,20,25,'MEASURED_ZERO','isolated-test','a'*64,20.4,'e2_percent_v2')
        occupancy=(26.25 if duration==60 else 20.5) if fault=='pressure_threshold' else 0 if fault=='measured_zero' else None
        facts=[dict(f,occupancy_value_pct=occupancy) for f in facts]
        claims=[replace(c,directions=tuple(replace(s,occupancy_pct=occupancy) for s in c.directions)) for c in claims]
        if fault=='measured_zero':
            facts=[dict(f,vehicle_count=0,stopped_count=0,moving_speed_kmh=None,queue_value_m=0) for f in facts]
            claims=[replace(c,directions=tuple(replace(s,vehicles=0,stopped=0,moving_speed_kmh=None,queue_m=0) for s in c.directions)) for c in claims]
        if fault=='unavailable':
            facts=[dict(f,queue_value_m=None) for f in facts]
            claims=[replace(c,directions=tuple(replace(s,queue_m=None) for s in c.directions)) for c in claims]
        methods=[[n,d,{'occupancy':[['e2_percent_v2',None]] if occupancy is not None else [],'queue':[]}] for n,ds in population for d in ds]
    computation=qualify_input(spec,claims,facts,methods,definition,'python_decimal_v1' if definition else 'disabled_v1')
    if fault=='missing_fact':
        computation['facts']=computation['facts'][1:]
    value=dict(version=2,start=0,duration=duration,slots=slots,population=population,through=slots[-1],
        claims=[],measurement_methods=methods if definition else None,verified_input=computation)
    database=os.environ['STAGE_A_CH_PROBE_DATABASE']
    with opened(staged_v1,IsolatedBusinessStore) as (store,ledger):
        state=BusinessState(store,'live',ledger.token)
        with state._tx() as db:
            db.execute('INSERT INTO core_run(id,identity) VALUES (?,?)',('a'*64,b'{}'))
            db.execute('UPDATE core_window SET duration=?,end=?,run_key=? WHERE id=?',(duration,duration,'a'*64,'w1'))
        work=state.reserve_next()
        assert state.finish(ledger,work,canonical_hash(['proof']),0,_encode_projection(value),definition_set=VERIFIED_DEFINITION,
            source_semantics='silver_observation_metadata_v1',coverage_policy='isolated_strict_v1',
            population_digest=canonical_hash(population),metadata_digest=canonical_hash([]),computation=computation)
        row=store.conn.execute('SELECT * FROM business_obligation').fetchone()
        with computation_session(connection(),database) as client, restricted_writer(client,database) as runtime_connection:
            target=IsolatedClickHouseRows(client,database)
            target.initialize()
            initialize_verified_tables(client,database)
            engine=BusinessSqlEngine(state,runtime_connection[0],database,runtime_connection[1])
            if fault=='missing_member':
                from de.gold_runtime.business_verified_input import analytical_object
                _,_,expected_members,_,_=engine.objects(row,value)
                object_id,digest,_=analytical_object('MEMBER',expected_members[0])
                # Model a missing physical row after a durable attestation without
                # deleting any existing ClickHouse data.
                with state._tx() as db:
                    db.execute("INSERT INTO business_materialization "
                        "(idempotency_key,object_kind,object_id,content_hash,state,updated_at,verified_at) "
                        "VALUES (?,'MEMBER',?,?,'VERIFIED',1,1)",
                        (canonical_hash(['gold-materialization-v1','MEMBER',object_id]),object_id,digest))
                from de.gold_runtime.business_publication import DivergentResult
                with pytest.raises(DivergentResult,match='population differs'): engine.compute(row,value)
                return
            if fault=='mode_mismatch':
                from de.gold_runtime.business_publication import DivergentResult
                altered=dict(row,pressure_compute_mode='python_decimal_v1')
                with pytest.raises((DivergentResult,ValueError)):
                    engine.compute(altered,value)
                return
            if fault=='missing_fact':
                from de.gold_runtime.business_publication import DivergentResult
                with pytest.raises(DivergentResult,match='population differs'):
                    engine.compute(row,value)
                return
            payload=engine.compute(row,value)
            oracle=compute_fixture_window(spec,claims,definition_set=VERIFIED_DEFINITION).encode(
                measurement_methods=methods if definition else None,pressure_definition=definition)
            assert payload==oracle
            assert engine.compute(row,value)==payload
            if fault in ('duplicate_fact','duplicate_member','wrong_due','wrong_namespace','wrong_revision','wrong_direction'):
                from de.gold_runtime.business_verified_input import analytical_object
                from de.gold_runtime.business_identity import verified_input_identity
                from de.gold_runtime.business_publication import DivergentResult
                if fault=='duplicate_fact':
                    physical=analytical_object('FACT',facts[0])[2]
                    table='gold_verified_direction_fact_v1'
                else:
                    physical=analytical_object('MEMBER',dict(computation['attestations']['members'][0],
                        verified_input_id=verified_input_identity(row['id'],row['sealed_input_hash'])))[2]
                    table='gold_verified_window_member_v1'
                    if fault=='wrong_due': physical['due_us']+=1
                    if fault=='wrong_namespace': physical['namespace']='other'
                    if fault=='wrong_revision': physical['event_revision']+=1
                    if fault=='wrong_direction': physical['direction_id']='Other'
                client.insert(database+'.'+table,[list(physical.values())],column_names=list(physical))
                with pytest.raises(DivergentResult,match='population differs'):
                    engine.compute(row,value)
                assert not store.conn.execute('SELECT 1 FROM business_result').fetchone()
                return
            publisher=BusinessPublisher(state,target)
            if fault in ('stale_generation','dirty_metadata'):
                from de.gold_runtime.checkpoint_store import CoreStateFault
                with state._tx() as db:
                    if fault=='stale_generation':
                        db.execute("UPDATE core_window SET generation=generation+1 WHERE id='w1'")
                    else:
                        db.execute('INSERT INTO business_metadata_receipt VALUES (?,?,?)',('dirty','a'*64,b'{}'))
                        db.execute("INSERT INTO business_metadata_dirty VALUES ('w1','dirty')")
                with pytest.raises(CoreStateFault):
                    publisher.save_computed(row['id'],row['projection_hash'],payload)
                return
            result=publisher.save_computed(row['id'],row['projection_hash'],payload)
            if fault=='ambiguous_gold':
                original=target.insert
                def ambiguous(result_id,rows):
                    original(result_id,rows)
                    raise ConnectionError('outcome unknown')
                target.insert=ambiguous
                assert publisher.publish_once()=='PENDING'
                target.insert=original
                publisher=BusinessPublisher(state,target,clock=lambda:10**12)
            if fault=='crash_before_cas':
                def crash(): raise RuntimeError('crash before CAS')
                with pytest.raises(RuntimeError,match='before CAS'):
                    publisher.publish_once(after_verify=crash)
                assert publisher.effective_pointer(row['scope_id']) is None
                publisher=BusinessPublisher(state,target)
                publisher.recover()
            assert publisher.publish_once()=='PUBLISHED'
            assert publisher.effective_pointer(row['scope_id'])[0]==result
            windows=GoldReader(store.db_path,target).windows('a'*64,duration,0,duration)
            assert len(windows['windows'])==1
            assert len(windows['windows'][0]['rows'])==6
