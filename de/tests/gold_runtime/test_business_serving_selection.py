"""Composite authority, physical integrity and comparison fixtures."""
import json

import pytest

from contracts.observation_schedule import ObservationSchedule
from de.gold.business import Claim, DirectionSample, VERIFIED_DEFINITION, WindowSpec, compute_fixture_window
from de.gold_runtime.business_metadata import BusinessMetadata
from de.gold_runtime.business_publication import BusinessPublisher, DivergentResult
from de.gold_runtime.business_reader import GoldReader, StaleGoldSelection, compare_adjacent, historical_trend
from de.gold_runtime.business_selection import CompositeGoldQuery, QueryBudgetExceeded, Selection
from de.gold_runtime.business_state import BusinessState, IsolatedBusinessStore
from de.gold_runtime.processing_ledger import canonical_run_identity
from de.silver.incremental_contract import canonical_bytes, canonical_hash
from de.silver.observation_contract import ObservationMetadataCursor
from de.tests.gold_runtime.test_stage_a_business_state import DisposableRows, _schedule_fixture_receipt, opened, staged_v1


@pytest.fixture
def published(staged_v1,request):
    options=getattr(request,'param',False)
    options=options if isinstance(options,dict) else {'calibrated':bool(options)}
    duration=options.get('duration',60)
    schedule = ObservationSchedule(options.get('run_id','serving-fixture'), 1, 'b' * 64, 'c' * 64, 'v1:sha256:' + 'a' * 64,
                                  (('A', tuple(options.get('directions',('East',)))),), 10_000, 1_000_000, 10_000, 1)
    identity = canonical_run_identity(schedule.run_id, 1, schedule.topology_digest, schedule.manifest_digest)
    key = canonical_hash(identity)
    target = DisposableRows()
    first_id,second_id=options.get('window_ids',('w1','w2'))
    with opened(staged_v1, IsolatedBusinessStore) as (store, ledger):
        state = BusinessState(store, 'live', ledger.token)
        with state._tx() as db:
            db.execute('INSERT INTO core_run(id,identity) VALUES (?,?)', (key, canonical_bytes(identity)))
            db.execute("UPDATE core_window SET run_key=?,eligible=0", (key,))
            if options.get('single_run'):
                db.execute("DELETE FROM core_run WHERE id='r'")
            if (first_id,second_id)!=('w1','w2'):
                db.execute('PRAGMA defer_foreign_keys=ON')
                for old,new in (('w1',first_id),('w2',second_id)):
                    db.execute('UPDATE core_work SET window_id=? WHERE window_id=?',(new,old))
                    db.execute('UPDATE core_window SET id=? WHERE id=?',(new,old))
            if duration!=60:
                db.execute("UPDATE core_window SET duration=?,start=CASE id WHEN ? THEN 0 ELSE ? END,"
                           "end=CASE id WHEN ? THEN ? ELSE ? END",(duration,first_id,duration,first_id,duration,2*duration))
            db.execute("UPDATE core_work SET state='OPEN',eligible_at=NULL")
            db.execute("INSERT INTO core_event VALUES ('event',?,1,1,'transition','bundle','normal','A',1,0.01)", (key,))
            db.executemany("INSERT INTO core_membership VALUES (?,'event')",[(first_id,),(second_id,)])
        metadata = BusinessMetadata(state)
        started = _schedule_fixture_receipt(schedule, ObservationMetadataCursor(stream='SCHEDULE'))
        metadata.apply(started)
        cutoff=options.get('cutoff',duration)*1_000_000
        metadata.apply(_schedule_fixture_receipt(schedule, started.after, lifecycle='ENDED',tick=cutoff,cutoff=cutoff))
        state.promote_terminal_windows(key, limit=10)
        work = state.reserve_next()
        assert state.finish(ledger, work, 'proof', duration, canonical_bytes({}), definition_set=VERIFIED_DEFINITION,
            source_semantics='silver_observation_metadata_v1', coverage_policy='isolated_strict_v1',
            population_digest=canonical_hash(schedule.participants), metadata_digest='metadata')
        publisher = BusinessPublisher(state, target)
        obligation = store.conn.execute('SELECT id,projection_hash FROM business_obligation').fetchone()
        spec = WindowSpec(0, duration, tuple(schedule.due_tick(i) for i in range(duration)), schedule.participants, schedule.due_tick(duration-1))
        measured=schedule.participants[0][1] if options.get('complete_approaches') else ('East',)
        claims = [Claim(tick, tick, 'A', str(i), tuple(DirectionSample(direction, options.get('vehicles',10),
                  options.get('stopped',2),options.get('speed',30),options.get('queue',8),options.get('occupancy',i%60)) for direction in measured))
                  for i, tick in enumerate(spec.slots_us)]
        calibrated=options.get('calibrated',True)
        definition=None
        if calibrated:
            from pathlib import Path
            from de.gold_runtime.stage_a import load_pressure_definition
            root=Path(__file__).resolve().parents[2]/'gold/pressure_definitions'
            definition=load_pressure_definition(root/'traffic_pressure_e2_stage_a_v1.json',
                                                root/'traffic_pressure_e2_stage_a_v1.holdout.json')
            state.bind_runtime(dict(run_key=key,namespace='live',archive_head=None,publish_target=options.get('publish_target','a'*64),
                                    pressure_definition=definition.digest))
        payload = compute_fixture_window(spec, claims, definition_set=VERIFIED_DEFINITION).encode(
            context={'A': {'scenario_samples': {'normal': duration}, 'control_samples': {'FIXED': duration}}},
            measurement_methods=[('A','East',{'occupancy':[[options.get('occupancy_method','e2_percent_v2'),None]],
                'queue':[['fixture_queue_m_v1',None]]})] if calibrated else None,
            pressure_definition=definition)
        rid = publisher.save_computed(obligation['id'], obligation['projection_hash'], payload)
        assert publisher.publish_once() == 'PUBLISHED'
        target.read_count = 0
        yield CompositeGoldQuery(GoldReader(store.db_path, target)), key, target, state, rid


def test_independent_selection_header_only_and_whole_union(published):
    query, key, target, _, _ = published
    selector = Selection(key, 60, 0, 60, 180)
    before = target.read_count
    metadata = query.snapshot(selector)
    assert target.read_count == before
    assert all('payload' not in (w['row'] or {}) for w in metadata['windows'])
    result = query.read(selector)
    assert [w['start'] for w in result['windows']] == [0, 60, 120]
    assert result['windows'][0]['state'] == 'PUBLISHED'
    assert result['fingerprint'] == metadata['fingerprint']


def test_raw_cursor_progress_does_not_change_selection(published):
    query, key, target, state, _ = published
    selector = Selection(key, 60, 0, 0, 60)
    before = query.snapshot(selector)
    with state._tx() as db:
        db.execute("UPDATE business_metadata_cursor SET sequence=sequence+1 WHERE stream='SCHEDULE'")
    after = query.snapshot(selector)
    assert after['fingerprint'] == before['fingerprint']
    assert after['metadata']['auditFence'] != before['metadata']['auditFence']
    assert target.read_count == 0


def test_pointer_clear_invalidates_condition_and_no_latest_fallback(published):
    query, key, _, state, _ = published
    selector = Selection(key, 60, 0, 0, 60)
    before = query.snapshot(selector)
    with state._tx() as db:
        db.execute("UPDATE core_window SET generation=generation+1 WHERE start=0")
    after = query.snapshot(selector)
    assert after['fingerprint'] != before['fingerprint']
    assert after['metadata']['latest'] == {'start': 0, 'state': 'REPROCESSING'}
    with pytest.raises(StaleGoldSelection):
        query.read(selector, expected_fingerprint=before['fingerprint'])


def test_pointer_clear_alone_cannot_lose_former_publication_identity(published):
    query,key,_,state,_=published
    selector=Selection(key,60,0,0,60)
    before=query.snapshot(selector)
    with state._tx() as db:
        db.execute('UPDATE business_scope SET result_id=NULL,epoch=epoch+1')
    after=query.snapshot(selector)
    assert after['fingerprint']!=before['fingerprint']
    assert after['windows'][0]['state']=='REPROCESSING'
    assert after['metadata']['latest']==dict(start=0,state='REPROCESSING')
    assert query.reader.windows(key,60)['state']=='REPROCESSING'


def test_missing_unexpected_and_divergent_physical_rows(published):
    query, key, target, _, rid = published
    selector = Selection(key, 60, 0, 0, 60)
    original = target.rows[rid][:]
    target.rows[rid] = original[:-1]
    with pytest.raises(DivergentResult, match='incomplete'):
        query.read(selector)
    from de.gold_runtime.business_publication import PhysicalRow
    target.rows[rid] = original + [PhysicalRow('network', 'f' * 64, b'{}')]
    with pytest.raises(DivergentResult):
        query.read(selector)
    target.rows[rid] = original + [PhysicalRow(original[0].grain, original[0].key, b'{}')]
    with pytest.raises(DivergentResult):
        query.read(selector)


def test_revision_change_during_physical_read_never_returns_old_current(published):
    query, key, target, state, _ = published
    selector = Selection(key, 60, 0, 0, 60)
    original = target.read
    def invalidate(rid, *, limit):
        result = original(rid, limit=limit)
        with state._tx() as db:
            db.execute("UPDATE core_window SET generation=generation+1 WHERE start=0")
        target.read = original
        return result
    target.read = invalidate
    result = query.read(selector)
    assert not any(w['state'] == 'PUBLISHED' for w in result['windows'])


def test_enriched_context_and_definition_are_known(published):
    query, key, _, _, _ = published
    plan = query.read(Selection(key, 60, 0, 0, 60))
    selection = dict(plan, duration=60)
    point = historical_trend(selection, metric='moving_speed', with_identity=True)[0]
    assert point['definition'] and point['context_key'] == (('A', 'normal', 'FIXED'),)
    assert point['publication']['revision'] == 1


@pytest.mark.parametrize('missing', ['definition', 'context_key'])
def test_unknown_comparison_is_not_compatible(missing):
    left = dict(start=0, value=20, status='OK', definition='known', context_key=('normal', 'FIXED'))
    right = dict(left, start=60, value=25)
    left.pop(missing)
    right.pop(missing)
    delta = compare_adjacent([left, right], 60)[0]
    assert delta['absolute'] is None
    assert delta['status'] in ('DEFINITION_UNKNOWN', 'CONTEXT_UNKNOWN')


def test_percentage_point_and_zero_baseline():
    left = dict(start=0, value=20, status='OK', definition='known', context_key=('normal', 'FIXED'))
    assert compare_adjacent([left, dict(left, start=60, value=25)], 60)[0]['absolute'] == 5
    zero = dict(left, value=0)
    result = compare_adjacent([zero, dict(left, start=60, value=25)], 60)[0]
    assert result['absolute'] == 25 and result['relative_pct'] is None


def test_union_and_range_guards():
    selector = Selection('a' * 64, 60, 18000, 0, 7200)
    assert len(selector.starts) == 122
    with pytest.raises(QueryBudgetExceeded):
        Selection('a' * 64, 60, 0, 0, 7260)


def test_gold_dto_projection_has_independent_selected_values(published):
    from de.gold_runtime.business_selection import (run_snapshot,run_summary_dto,pressure_metadata,overview_dto)
    query,key,_,_,_=published
    summary=run_summary_dto(run_snapshot(query.reader,key),dict(status='UNKNOWN',digest=None,qualificationReference=None))
    plan=query.read(Selection(key,60,0,60,180))
    pressure=pressure_metadata(60,None,summary['sourceProfile'])
    dto=overview_dto(plan,summary,pressure)
    assert dto['selectedOutsideAnalysisRange']
    assert dto['kpis']['movingSpeed']['value']==30
    assert [w['startSec'] for w in dto['timeline']]==[60,120]
    assert dto['ranking']['rows'][0]['currentHighStreak']['status']=='OUTSIDE_ANALYSIS_RANGE'


@pytest.mark.parametrize('duration,high',[(60,25),(300,20.4)])
def test_pressure_metadata_only_active_when_both_definition_and_profile_verified(duration,high):
    from de.gold_runtime.business_selection import pressure_metadata
    from de.gold_serving.registry import APPROVED_PRESSURE
    verified=dict(status='VERIFIED',digest='approved-source-fixture',qualificationReference='fixture')
    active=pressure_metadata(duration,APPROVED_PRESSURE,verified)
    assert active['state']=='ACTIVE' and active['highThreshold']==high
    for digest,profile in [(None,verified),(APPROVED_PRESSURE,dict(verified,status='UNKNOWN'))]:
        unavailable=pressure_metadata(duration,digest,profile)
        assert unavailable['state']!='ACTIVE'
        assert unavailable['highThreshold'] is None and unavailable['version'] is None


@pytest.mark.parametrize('published',[True],indirect=True)
def test_exact_predecessor_outside_range_and_percentage_points(published):
    from copy import deepcopy
    from de.gold_runtime.business_selection import run_snapshot,run_summary_dto,pressure_metadata,overview_dto
    from de.gold_runtime.stage_a import load_pressure_definition
    from pathlib import Path
    query,key,_,_,_=published
    summary=run_summary_dto(run_snapshot(query.reader,key),dict(status='VERIFIED',digest='fixture',qualificationReference='fixture'))
    root=Path(__file__).resolve().parents[2]/'gold/pressure_definitions'
    definition=load_pressure_definition(root/'traffic_pressure_e2_stage_a_v1.json',root/'traffic_pressure_e2_stage_a_v1.holdout.json')
    original=query.read(Selection(key,60,0,0,60))
    template=original['windows'][0]
    windows=[]
    for start in (60,120,180,300,360,420,480,540):
        speed,stopped,occupancy,queue=(20,4,20,0) if start==120 else (25,5,25,10)
        spec=WindowSpec(start*1_000_000,60,tuple((start+i)*1_000_000 for i in range(60)),(('A',('East',)),),(start+59)*1_000_000)
        claims=[Claim(t,t,'A',str(i),(DirectionSample('East',20,stopped,speed,queue,occupancy),)) for i,t in enumerate(spec.slots_us)]
        document=json.loads(compute_fixture_window(spec,claims,definition_set=VERIFIED_DEFINITION).encode(
            context={'A':dict(scenario_samples={'normal':60},control_samples={'FIXED':60})},
            measurement_methods=[('A','East',{'occupancy':[['e2_percent_v2',None]],'queue':[['fixture_queue_m_v1',None]]})],pressure_definition=definition))
        windows.append(dict(deepcopy(template),start=start,rows=document['rows'],slot_states=document['slot_states']))
    selector=Selection(key,60,180,300,600)
    plan=dict(original,selector=selector,windows=windows)
    pressure=pressure_metadata(60,definition.digest,summary['sourceProfile'])
    dto=overview_dto(plan,summary,pressure)
    assert dto['selected']['startSec']==180
    assert dto['timeline'][0]['startSec']==300
    assert dto['kpis']['movingSpeed']['value']==25
    assert dto['kpis']['observedLoad']['value']==20
    assert dto['kpis']['observedLoad']['delta']['absolute']==0
    assert dto['kpis']['observedLoad']['delta']['absoluteUnit']=='vehicles'
    assert dto['kpis']['observedLoad']['delta']['relativePct']==0
    ratio=dto['kpis']['stoppedRatio']['delta']
    assert ratio['absolute']==5 and ratio['absoluteUnit']=='pp' and ratio['relativePct']==25
    assert dto['ranking']['rows'][0]['pressureDelta']['absolute']==5
    assert dto['kpis']['queueP95']['delta']['relativeStatus']=='ZERO_BASELINE'
    next(w for w in plan['windows'] if w['start']==120).update(state='MISSING_WINDOW',rows=[])
    dto=overview_dto(plan,summary,pressure)
    assert dto['kpis']['movingSpeed']['delta']['status']=='PREVIOUS_UNAVAILABLE'
    assert dto['kpis']['movingSpeed']['delta']['absolute'] is None
    assert dto['kpis']['observedLoad']['delta']['absolute'] is None
    assert dto['kpis']['observedLoad']['delta']['status']=='PREVIOUS_UNAVAILABLE'


def test_persistence_breaks_at_gap_without_fabricating_full_range_share():
    from de.gold_runtime.business_reader import summarize_persistence
    cells=[dict(start=i*60,value=25 if high else 10,status='OK',severity='HIGH' if high else 'LOW',
        definition='frozen',context_key=('normal','FIXED')) for i,high in enumerate((True,True,False,True,False))]
    cells[2].update(value=None,status='MISSING_WINDOW',severity=None)
    result=summarize_persistence(cells,60)
    assert (result['observed_high'],result['valid'],result['expected'],result['longest_streak'])==(3,4,5,2)
    assert result['high_share'] is None


@pytest.mark.parametrize('samples',[{}, {'normal':30,'incident':30}, {'normal':59}])
def test_missing_mixed_or_incomplete_context_never_compares_as_known(samples):
    from de.gold_runtime.business_reader import _known_context
    window=dict(rows=[dict(grain='intersection',intersection='A',time_slots=60,
        traffic_context=dict(scenario_samples=samples,control_samples={'FIXED':60}))])
    assert _known_context(window,'A') is None


def test_network_context_includes_every_intersection():
    from de.gold_runtime.business_reader import _known_context
    def node(name,mode):
        return dict(grain='intersection',intersection=name,time_slots=60,
                    traffic_context=dict(scenario_samples={'normal':60},control_samples={mode:60}))
    left=dict(rows=[node('A','FIXED'),node('B','FIXED')])
    right=dict(rows=[node('A','FIXED'),node('B','ADAPTIVE')])
    assert _known_context(left)!=_known_context(right)
    points=[dict(start=0,value=20,status='OK',definition='frozen',context_key=_known_context(left)),
            dict(start=60,value=25,status='OK',definition='frozen',context_key=_known_context(right))]
    assert compare_adjacent(points,60)[0]['status']=='CONTEXT_CHANGED'


def test_second_work_group_failure_never_returns_partial_composite(published):
    query,key,target,_,_=published
    selector=Selection(key,60,0,0,780)
    original=query.snapshot(Selection(key,60,0,0,60),payload=True)
    verified=query.read(Selection(key,60,0,0,60))['windows'][0]
    template=original['windows'][0]
    windows=[]
    for i in range(13):
        row=dict(template['row'],result_id=f'{i:064x}')
        windows.append(dict(template,start=i*60,row=row))
    query.snapshot=lambda *args,**kwargs:dict(original,selector=selector,windows=windows)
    # This test isolates orchestration after successful per-result verification;
    # the other tests exercise the real identity/manifest verifier.
    query.reader._physical_window=lambda row,**kwargs:verified
    source=target.read
    first_id=template['row']['result_id']
    calls=[]
    def fail_second(rid,*,limit):
        calls.append(rid)
        if len(calls)==13:
            raise ConnectionError('second work group unavailable')
        return source(first_id,limit=limit)
    target.read=fail_second
    with pytest.raises(ConnectionError,match='second work group'):
        query.read(selector)
    assert len(calls)==13


@pytest.mark.parametrize('duration',[60,300])
@pytest.mark.parametrize('labels,share,intervals',[
    (['H','L'],50,[(0,1,True,False)]),
    (['L','L'],0,[]),
    (['H','H'],100,[(0,2,True,True)]),
    (['H','H','gap','H','L'],None,[(0,2,True,True),(3,4,True,False)]),
    (['L','H','L'],100/3,[(1,2,False,False)]),
    (['gap','gap'],None,[]),
])
def test_alignment_persistence_independent_window_oracle(duration,labels,share,intervals):
    from de.gold_runtime.business_reader import summarize_persistence
    cells=[dict(start=i*duration,value=None if label=='gap' else 30 if label=='H' else 10,
        status='MISSING_WINDOW' if label=='gap' else 'OK',severity='HIGH' if label=='H' else 'LOW',
        definition=None if label=='gap' else 'v1',context_key=None if label=='gap' else ('normal','FIXED'))
        for i,label in enumerate(labels)]
    result=summarize_persistence(cells,duration)
    assert result['expected']==len(labels)
    assert result['valid']==sum(x!='gap' for x in labels)
    assert result['observed_high']==labels.count('H')
    assert result['high_share']==pytest.approx(share) if share is not None else result['high_share'] is None
    assert result['segments']==[dict(fromSec=a*duration,toSec=b*duration,status='OBSERVED_HIGH_WINDOWS',
        leftCensored=left,rightCensored=right) for a,b,left,right in intervals]


@pytest.mark.parametrize('duration',[60,300])
@pytest.mark.parametrize('change,status',[('definition','INCOMPATIBLE_DEFINITION'),('context_key','CONTEXT_CHANGED'),
                                        ('unknown','INCOMPLETE_COVERAGE'),('unknown_definition','INCOMPLETE_COVERAGE')])
def test_alignment_incompatible_summary_preserves_observed_counts(duration,change,status):
    from de.gold_runtime.business_reader import summarize_persistence
    cells=[dict(start=i*duration,value=30,status='OK',severity='HIGH',definition='v1',context_key=('normal','FIXED'))
           for i in range(2)]
    if change=='unknown': cells[1]['context_key']=None
    elif change=='unknown_definition': cells[1]['definition']=None
    else: cells[1][change]='other'
    result=summarize_persistence(cells,duration)
    assert result['status']==status
    assert (result['expected'],result['valid'],result['observed_high'])==(2,2,2)
    assert result['high_share'] is None and result['segments']==[]


@pytest.mark.parametrize('published',[{'duration':d} for d in (60,300)],indirect=True)
def test_alignment_quality_excludes_selected_and_previous_support(published):
    from copy import deepcopy
    from de.gold_runtime.business_selection import run_snapshot,run_summary_dto,pressure_metadata,overview_dto
    query,key,_,state,_=published
    duration=state.store.conn.execute("SELECT duration FROM core_window WHERE id='w1'").fetchone()[0]
    summary=run_summary_dto(run_snapshot(query.reader,key),dict(status='UNKNOWN',digest=None,qualificationReference=None))
    pressure=pressure_metadata(duration,None,summary['sourceProfile'])
    plan=query.read(Selection(key,duration,0,0,duration))
    template=deepcopy(plan['windows'][0])
    plan['selector']=Selection(key,duration,0,duration,3*duration)
    for range_states,expected in [(('PUBLISHED','PUBLISHED'),'COMPLETE'),(('PUBLISHED','REPROCESSING'),'PARTIAL'),
                                  (('MISSING_WINDOW','REPROCESSING'),'UNAVAILABLE')]:
        plan['windows']=[deepcopy(template)]+[dict(deepcopy(template),start=(i+1)*duration,state=status,
            rows=template['rows'] if status=='PUBLISHED' else [],slot_states=[]) for i,status in enumerate(range_states)]
        dto=overview_dto(plan,summary,pressure)
        assert dto['kpis']['observedLoad']['value']==10
        assert dto['selectedOutsideAnalysisRange']
        assert dto['quality']['status']==expected
        assert dto['quality']['missingWindows']==range_states.count('MISSING_WINDOW')
        assert dto['quality']['reprocessingWindows']==range_states.count('REPROCESSING')
        assert dto['quality']['slotStates']==[]
        assert dto['quality']['physicalVerification']==('NO_EFFECTIVE_ROWS' if expected=='UNAVAILABLE' else 'VERIFIED')


def test_alignment_zero_length_selection_rejected():
    with pytest.raises(ValueError): Selection('a'*64,60,0,0,0)
