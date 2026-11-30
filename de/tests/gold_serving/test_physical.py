"""Opt-in physical cases on unique, owned disposable CH databases only.

No retained rows or checkpoints are mutated. This is deterministic serving
verification, not source ingestion or a sustained performance benchmark.
"""
import os
from contextlib import ExitStack,contextmanager
import json
import secrets
import time
from types import SimpleNamespace

import httpx
import pytest

from de.gold_runtime.business_clickhouse import IsolatedClickHouseRows
from de.gold_runtime.business_publication import BusinessPublisher,PhysicalRow,DivergentResult
from de.gold_runtime.business_selection import Selection
from de.gold_serving.app import create_app
from de.gold_serving.registry import Entry,APPROVED_PROFILE
from de.silver.incremental_contract import canonical_bytes,canonical_hash
from de.tests.gold_runtime.test_business_serving_selection import published
from de.tests.gold_runtime.test_stage_a_business_state import staged_v1
from de.tests.gold_serving.test_api import SECRET,KEY,PREFIX,validate

pytestmark=pytest.mark.skipif(os.environ.get('STAGE_B_PHYSICAL_FIXTURES')!='1',
    reason='Requires explicitly enabled disposable physical CH serving fixtures')


@pytest.fixture
def physical(published,monkeypatch):
    import clickhouse_connect
    import psutil
    assert psutil.virtual_memory().available>=2_500_000_000,'Approved startup reserve unavailable'
    database='stage_a_probe_'+secrets.token_hex(8)
    user='stage_b_fixture_'+secrets.token_hex(6)
    password=secrets.token_hex(32)
    writer=clickhouse_connect.get_client(host='127.0.0.1',port=18125,username='default',password='',
        connect_timeout=1,send_receive_timeout=2,query_retries=0)
    created=account=False
    client=None
    try:
        writer.command('CREATE DATABASE '+database)
        created=True
        target=IsolatedClickHouseRows(writer,database)
        target.initialize()
        writer.command("CREATE USER "+user+" IDENTIFIED WITH sha256_password BY '"+password+"'")
        account=True
        for grain in ('direction','intersection','network'):
            writer.command('GRANT SELECT ON '+database+'.gold_v1_'+grain+'_window TO '+user)
        monkeypatch.setenv('STAGE_B_PHYSICAL_USER',user)
        monkeypatch.setenv('STAGE_B_PHYSICAL_PASSWORD',password)
        config=SimpleNamespace(target=dict(host='127.0.0.1',port=18125,database=database,secure=False,
            usernameEnv='STAGE_B_PHYSICAL_USER',passwordEnv='STAGE_B_PHYSICAL_PASSWORD'))
        client=Entry.connect(config)
        query,key,original,state,rid=published
        for result_id,rows in original.rows.items(): target.insert(result_id,rows)
        query.reader.physical_rows=IsolatedClickHouseRows(client,database)
        yield query,key,target,state,rid,client,config
    finally:
        if client: client.close()
        if account: writer.command('DROP USER '+user)
        if created: writer.command('DROP DATABASE '+database+' SYNC')
        writer.close()


@pytest.mark.parametrize('fault',['missing','unexpected','divergent','identical','direction-overflow','distributed-overflow'])
def test_actual_physical_manifest_and_duplicate_limits(physical,fault):
    query,key,target,_,rid,_,_=physical
    selector=Selection(key,60,0,0,60)
    original=target.read(rid,limit=47)
    assert len(original)==3
    if fault=='missing':
        target.client.command('ALTER TABLE '+target._name('network')+' DELETE WHERE result_id={rid:FixedString(64)}',
            parameters={'rid':rid},settings={'mutations_sync':2})
    elif fault=='unexpected':
        row=next(r for r in original if r.grain=='network')
        target.insert(rid,[PhysicalRow('network','f'*64,row.payload)])
    elif fault=='divergent':
        row=original[0]
        target.insert(rid,[PhysicalRow(row.grain,row.key,b'{}')])
    elif fault=='identical':
        target.insert(rid,original)
    elif fault=='direction-overflow':
        row=next(r for r in original if r.grain=='direction')
        for _ in range(3): target.insert(rid,[row]*16)
    else:
        for _ in range(16): target.insert(rid,original)
    if fault=='identical':
        plan=query.read(selector)
        assert len(plan['windows'][0]['rows'])==3
    else:
        with pytest.raises(DivergentResult): query.read(selector)


def test_actual_readonly_account_cannot_write_even_directly(physical):
    from clickhouse_connect.driver.exceptions import DatabaseError
    _,_,target,_,_,client,_=physical
    table=target._name('network')
    before=target.client.query('SELECT count() FROM '+table).result_rows
    with pytest.raises(DatabaseError):
        client.client.command('INSERT INTO '+table+' (result_id,row_key,row_hash,payload_json) VALUES '
            "('"+'0'*64+"','"+'0'*64+"','"+'0'*64+"','{}')")
    assert target.client.query('SELECT count() FROM '+table).result_rows==before


@pytest.mark.parametrize('published',[{'cutoff':120}],indirect=True)
def test_actual_later_publication_pointer_clear_and_same_window_revision(physical):
    from de.gold_runtime.processing_ledger import CoreWorkLedger
    from de.gold_runtime.business_reader import StaleGoldSelection
    from de.gold.business import VERIFIED_DEFINITION
    query,key,target,state,_,_,_=physical
    historical=Selection(key,60,0,0,60,'HISTORICAL')
    before=query.snapshot(historical)
    publish_range(physical,2)
    later=query.snapshot(historical)
    assert later['fingerprint']==before['fingerprint']
    assert later['metadata']['latest']['start']==60
    latest=Selection(key,60,60,0,120,'FOLLOW_LATEST')
    first=query.read(latest)
    identity=next(w for w in query.snapshot(latest,payload=True)['windows'] if w['start']==60)['row']
    with state._tx() as db:
        db.execute('UPDATE business_scope SET result_id=NULL,epoch=epoch+1 WHERE id=?',(identity['scope_id'],))
    cleared=query.snapshot(latest)
    assert cleared['metadata']['latest']==dict(start=60,state='REPROCESSING')
    assert query.read(latest)['windows'][-1]['state']=='REPROCESSING'
    with pytest.raises(StaleGoldSelection): query.read(latest,expected_fingerprint=first['fingerprint'])
    ledger=CoreWorkLedger(state.store,'live',state.lease_token)
    with state._tx() as db: ledger._advance_work(db,'w2','receipt')
    work=state.reserve_next()
    assert work['window_id']=='w2'
    assert state.finish(ledger,work,'physical-replacement',60,canonical_bytes({}),
        definition_set=VERIFIED_DEFINITION,source_semantics='silver_observation_metadata_v1',
        coverage_policy='isolated_strict_v1',population_digest=identity['population_digest'],metadata_digest='physical-replacement')
    obligation=state.store.conn.execute("SELECT id,projection_hash FROM business_obligation WHERE state='PENDING'").fetchone()
    publisher=BusinessPublisher(state,target)
    publisher.save_computed(obligation['id'],obligation['projection_hash'],identity['payload'])
    assert publisher.publish_once()=='PUBLISHED'
    replacement=query.read(latest)
    assert replacement['fingerprint']!=first['fingerprint']
    assert replacement['windows'][-1]['lineage']['revision']==2
    assert replacement['windows'][-1]['lineage']['result_id']!=first['windows'][-1]['lineage']['result_id']


def publish_range(physical,count,*,first=1):
    from de.gold.business import Claim,DirectionSample,WindowSpec,compute_fixture_window,VERIFIED_DEFINITION
    from de.gold_runtime.stage_a import load_pressure_definition
    from pathlib import Path
    query,key,target,state,_,_,_=physical
    duration=state.store.conn.execute("SELECT duration FROM core_window WHERE id='w1'").fetchone()[0]
    definition_root=Path(__file__).resolve().parents[2]/'gold/pressure_definitions'
    definition=load_pressure_definition(definition_root/'traffic_pressure_e2_stage_a_v1.json',
        definition_root/'traffic_pressure_e2_stage_a_v1.holdout.json')
    population=query.snapshot(Selection(key,duration,0,0,duration))['windows'][0]['identity']['population_digest']
    archived=json.loads(state.store.conn.execute('SELECT schedule FROM business_observation_schedule WHERE run_key=?',(key,)).fetchone()[0])
    participants=tuple((p['intersectionId'],tuple(p['directions'])) for p in archived['participants'])
    with state._tx() as db:
        if first==1:
            db.execute("UPDATE core_window SET eligible=1 WHERE id='w2'")
            db.execute("UPDATE core_work SET state='PENDING',eligible_at=? WHERE window_id='w2'",(duration,))
        for i in range(max(2,first),count):
            start=i*duration
            db.execute("INSERT INTO core_window(id,run_key,spec,duration,start,end,eligible,generation) VALUES (?,?,'tumbling',?,?,?,1,1)",
                ('physical-'+str(start),key,duration,start,start+duration))
            db.execute("INSERT INTO core_work(window_id,generation,state,source_receipt,created_at,eligible_at) VALUES (?,1,'PENDING','receipt',0,?)",
                ('physical-'+str(start),start))
            db.execute('INSERT INTO core_membership VALUES (?,?)',('physical-'+str(start),'event'))
    publisher=BusinessPublisher(state,target)
    for i in range(first,count):
        start=i*duration
        work=state.reserve_next()
        assert work is not None
        actual=state.store.conn.execute('SELECT start FROM core_window WHERE id=?',(work['window_id'],)).fetchone()[0]
        assert actual==start
        from de.gold_runtime.processing_ledger import CoreWorkLedger
        ledger=CoreWorkLedger(state.store,'live',state.lease_token)
        assert state.finish(ledger,work,'physical-proof-'+str(start),duration,canonical_bytes({}),
            definition_set=VERIFIED_DEFINITION,source_semantics='silver_observation_metadata_v1',
            coverage_policy='isolated_strict_v1',population_digest=population,metadata_digest='physical-'+str(start))
        obligation=state.store.conn.execute("SELECT id,projection_hash FROM business_obligation WHERE state='PENDING'").fetchone()
        ticks=tuple((start+j)*1_000_000+10_000 for j in range(duration))
        spec=WindowSpec(start*1_000_000,duration,ticks,participants,ticks[-1])
        claims=[Claim(t,t,node,str(j),tuple(DirectionSample(direction,10,2,30,8,j%60) for direction in directions))
            for j,t in enumerate(ticks) for node,directions in participants]
        payload=compute_fixture_window(spec,claims,definition_set=VERIFIED_DEFINITION).encode(
            context={node:dict(scenario_samples={'normal':duration},control_samples={'FIXED':duration}) for node,_ in participants},
            measurement_methods=[(node,direction,{'occupancy':[['e2_percent_v2',None]],'queue':[['fixture_queue_m_v1',None]]})
                for node,directions in participants for direction in directions],
            pressure_definition=definition)
        publisher.save_computed(obligation['id'],obligation['projection_hash'],payload)
        assert publisher.publish_once()=='PUBLISHED'


@pytest.mark.asyncio
@pytest.mark.parametrize('published',[{'cutoff':1800,'duration':60},{'cutoff':36000,'duration':300}],indirect=True)
async def test_actual_physical_full_union_pages_revision_and_finite_ranges(physical,record_property,caplog):
    query,key,target,state,rid,client,config=physical
    duration=state.store.conn.execute("SELECT duration FROM core_window WHERE id='w1'").fetchone()[0]
    count=30 if duration==60 else 120
    publish_range(physical,count)
    entry=SimpleNamespace(run_key=key,checkpoint=query.reader.checkpoint,target=config.target,
        pressure_digest='6dc7c0aca64d8f1dfedff1c1132ad18c96f836298b3f556cbb1b91c57727f8de',
        validate_authority=lambda:None,qualification=lambda:dict(status='VERIFIED',digest=APPROVED_PROFILE,qualificationReference='Synthetic physical fixture'),
        connect=lambda:Entry.connect(config))
    app=create_app(SimpleNamespace(entries={key:entry},version='physical-fixture'),internal_token=SECRET,cursor_key=KEY)
    caplog.set_level('INFO',logger='gold_serving')
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
                headers={'Authorization':'Bearer '+SECRET}) as http:
            for range_name in ('SELECTED','LAST_5M','LAST_15M','LAST_30M','FULL_RUN'):
                started=time.perf_counter()
                args=dict(runKey=key,duration=duration,range=range_name) if range_name!='SELECTED' else dict(
                    runKey=key,duration=duration,range='CUSTOM',fromSec=(count-1)*duration,toSec=count*duration)
                first=await http.get(PREFIX+'/overview',params=args)
                assert first.status_code==200,first.text
                validate('OverviewPage',first.json())
                record_property(str(duration)+'-'+range_name+'-seconds',time.perf_counter()-started)
                record_property(str(duration)+'-'+range_name+'-cold-cost',next(
                    record.args for record in reversed(caplog.records) if record.msg=='gold_query %s'))
                started=time.perf_counter()
                warm=await http.get(PREFIX+'/overview',params=args)
                assert warm.status_code==200,warm.text
                record_property(str(duration)+'-'+range_name+'-warm-seconds',time.perf_counter()-started)
                record_property(str(duration)+'-'+range_name+'-warm-cost',next(
                    record.args for record in reversed(caplog.records) if record.msg=='gold_query %s'))
                if range_name=='FULL_RUN':
                    pages=[len(first.json()['timeline'])]
                    cursor=first.json()['analysis']['nextCursor']
                    while cursor:
                        page=await http.get(PREFIX+'/overview',params={'cursor':cursor})
                        assert page.status_code==200,page.text
                        assert page.json()['selectionToken']==first.json()['selectionToken']
                        pages.append(len(page.json()['timeline']))
                        cursor=page.json()['analysis']['nextCursor']
                    assert sum(pages)==count
                    assert pages==([12,12,6] if count==30 else [12]*10)
                    with state._tx() as db:
                        db.execute("UPDATE business_scope SET result_id=NULL,epoch=epoch+1 WHERE id=(SELECT scope_id FROM business_result WHERE id=?)",(rid,))
                    stale=await http.get(PREFIX+'/overview',params={'cursor':first.json()['analysis']['nextCursor']})
                    assert stale.status_code==409,stale.text
    finally:
        app.state.close()


@pytest.mark.asyncio
async def test_actual_registry_routes_two_authorities_targets_and_invalidates_only_one(tmp_path,monkeypatch):
    import clickhouse_connect
    import psutil
    from de.gold_serving.registry import Registry,APPROVED_PRESSURE
    assert psutil.virtual_memory().available>=2_500_000_000
    writer=clickhouse_connect.get_client(host='127.0.0.1',port=18125,username='default',password='',
        connect_timeout=1,send_receive_timeout=2,query_retries=0)
    entries=[]
    runs=[]
    with ExitStack() as stack:
        stack.callback(writer.close)
        for index,speed in enumerate((30,50)):
            database='stage_a_probe_'+secrets.token_hex(8)
            user='stage_b_multirun_'+secrets.token_hex(6)
            password=secrets.token_hex(32)
            writer.command('CREATE DATABASE '+database)
            stack.callback(writer.command,'DROP DATABASE '+database+' SYNC')
            target=IsolatedClickHouseRows(writer,database)
            target.initialize()
            writer.command("CREATE USER "+user+" IDENTIFIED WITH sha256_password BY '"+password+"'")
            stack.callback(writer.command,'DROP USER '+user)
            for grain in ('direction','intersection','network'):
                writer.command('GRANT SELECT ON '+database+'.gold_v1_'+grain+'_window TO '+user)
            username_env='STAGE_B_MULTI_USER_'+str(index)
            password_env='STAGE_B_MULTI_PASSWORD_'+str(index)
            monkeypatch.setenv(username_env,user)
            monkeypatch.setenv(password_env,password)
            config=dict(host='127.0.0.1',port=18125,secure=False,database=database,
                usernameEnv=username_env,passwordEnv=password_env)
            digest=canonical_hash([config['host'],config['port'],config['database'],config['secure']])
            parent=tmp_path/('authority-'+str(index))
            parent.mkdir()
            root=staged_v1.__wrapped__(parent)
            request=SimpleNamespace(param=dict(run_id='physical-multirun-'+str(index),single_run=True,speed=speed,
                window_ids=tuple(canonical_hash(['physical-multirun-window',index,start]) for start in (0,60)),
                publish_target=digest))
            fixture=stack.enter_context(contextmanager(published.__wrapped__)(root,request))
            query,key,rows,state,_=fixture
            for result_id,physical_rows in rows.rows.items(): target.insert(result_id,physical_rows)
            identity=json.loads(state.store.conn.execute('SELECT identity FROM core_run WHERE id=?',(key,)).fetchone()[0])
            entries.append(dict(entryId='physical-multirun-'+str(index),checkpoint=str(query.reader.checkpoint),
                expectedRunKey=key,expectedRunIdentity=identity,namespace='live',clickhouseTarget=config,
                expectedPublishTarget=digest,expectedPressureDefinitionDigest=APPROVED_PRESSURE,sourceApplicability=None))
            runs.append((key,speed,state))
        path=tmp_path/'private-multirun-registry.json'
        path.write_text(json.dumps(dict(version=1,entries=entries)))
        registry=Registry(path)
        app=create_app(registry,internal_token=SECRET,cursor_key=KEY)
        stack.callback(app.state.close)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
                headers={'Authorization':'Bearer '+SECRET}) as http:
            catalog=await http.get(PREFIX+'/runs',params={'limit':1})
            assert catalog.status_code==200,catalog.text
            validate('RunPage',catalog.json())
            page2=await http.get(PREFIX+'/runs',params={'limit':1,'cursor':catalog.json()['nextCursor']})
            assert page2.status_code==200,page2.text
            assert {r['runKey'] for r in catalog.json()['items']+page2.json()['items']}=={r[0] for r in runs}
            handles=[]
            publications=[]
            for key,speed,_ in runs:
                args=dict(runKey=key,duration=60,range='CUSTOM',fromSec=0,toSec=60)
                publication=await http.get(PREFIX+'/publication',params=args)
                assert publication.status_code==200,publication.text
                publications.append(publication.json()['publicationToken'])
                response=await http.get(PREFIX+'/overview',params=args)
                assert response.status_code==200,response.text
                data=response.json()
                validate('OverviewPage',data)
                assert data['run']['runKey']==key and data['kpis']['movingSpeed']['value']==speed
                assert data['definition']['pressure']['state']=='UNAVAILABLE'
                handles.append(data['selectionToken'])
            assert publications[0]!=publications[1]
            cross=await http.get(PREFIX+'/overview',params=dict(runKey=runs[1][0],duration=60,
                range='CUSTOM',fromSec=0,toSec=60,publicationToken=publications[0]))
            assert cross.status_code==409,cross.text
            with runs[0][2]._tx() as db:
                db.execute('UPDATE business_scope SET result_id=NULL,epoch=epoch+1')
            stale=await http.get(PREFIX+'/intersections/A',params={'selectionToken':handles[0]})
            assert stale.status_code==409,stale.text
            unaffected=await http.get(PREFIX+'/intersections/A',params={'selectionToken':handles[1]})
            assert unaffected.status_code==200,unaffected.text
            assert unaffected.json()['run']['runKey']==runs[1][0]
            assert unaffected.json()['selectedDirections'][0]['metrics']['movingSpeed']['value']==50
