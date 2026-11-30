import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import jsonschema
import pytest

from de.gold_serving.app import create_app
from de.tests.gold_runtime.test_business_serving_selection import published
from de.tests.gold_runtime.test_stage_a_business_state import staged_v1
from de.tests.gold_runtime.test_stage_a_business_clickhouse import FixtureClient
from de.gold_runtime.business_clickhouse import IsolatedClickHouseRows

SECRET='internal-fixture-token-'+'a'*32
KEY='cursor-fixture-key-'+'b'*32
PREFIX='/internal/gold/v1'


@pytest.mark.asyncio
async def test_authentication_precedes_catalog_health_docs_and_query_validation():
    app=create_app(SimpleNamespace(entries={},version='v1'),internal_token=SECRET,cursor_key=KEY)
    service=app.state.gold_service
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
            for path in ('/health','/runs','/overview?path=secret','/docs'):
                response=await client.get(PREFIX+path)
                assert response.status_code==401
            response=await client.get(PREFIX+'/runs',headers={'Authorization':'Bearer '+SECRET})
            assert response.status_code==200 and response.json()['items']==[]
            assert response.headers['cache-control']=='no-store'
    finally:
        app.state.close()


def validate(name,value):
    root=Path(__file__).resolve().parents[3]
    for filename in ('gold-serving-internal-v1.openapi.yaml','gold-serving-api-v1.openapi.yaml'):
        contract=json.loads((root/'contracts'/filename).read_text())
        jsonschema.Draft202012Validator(dict(contract,**{'$ref':'#/components/schemas/'+name})).validate(value)


def fixture_app(published,profile='VERIFIED'):
    query,key,target,state,rid=published
    class Client(FixtureClient):
        available=True
        def ping(self): return self.available
        def close(self): pass
    client=Client()
    database='stage_a_probe_'+'0'*16
    adapter=IsolatedClickHouseRows(client,database)
    for result_id,rows in target.rows.items(): adapter.insert(result_id,rows)
    from de.gold_serving.registry import APPROVED_PROFILE,APPROVED_PRESSURE
    runtime=state.store.conn.execute('SELECT identity FROM business_runtime_binding WHERE singleton=1').fetchone()
    digest=json.loads(runtime[0]).get('pressure_definition') if runtime else None
    entry=SimpleNamespace(run_key=key,checkpoint=query.reader.checkpoint,target={'database':database},pressure_digest=digest,
        validate_authority=lambda:None,qualification=lambda:dict(status=profile,digest=APPROVED_PROFILE if profile=='VERIFIED' else None,
            qualificationReference='Synthetic fixture only' if profile=='VERIFIED' else None),connect=lambda:client)
    app=create_app(SimpleNamespace(entries={key:entry},version='fixture-v1'),internal_token=SECRET,cursor_key=KEY)
    return app,client,entry,adapter


@pytest.mark.asyncio
async def test_real_reader_through_http_metadata_overview_and_detail(published):
    query,key,target,state,rid=published
    with state._tx() as db:
        db.execute("INSERT OR IGNORE INTO business_metadata_cursor SELECT run_key,'MEASUREMENT',schedule_id,0,NULL,-1,NULL "
                   "FROM business_observation_schedule WHERE run_key=?",(key,))
    class Client(FixtureClient):
        available=True
        def ping(self): return self.available
        def close(self): pass
    client=Client()
    physical_queries=[]
    original_query=client.query
    def counted(sql,**kwargs):
        physical_queries.append(sql)
        return original_query(sql,**kwargs)
    client.query=counted
    database='stage_a_probe_'+'0'*16
    IsolatedClickHouseRows(client,database).insert(rid,target.rows[rid])
    entry=SimpleNamespace(run_key=key,checkpoint=query.reader.checkpoint,target={'database':database},
        pressure_digest=None,
        validate_authority=lambda:None,
        qualification=lambda:dict(status='UNKNOWN',digest=None,qualificationReference=None),connect=lambda:client)
    app=create_app(SimpleNamespace(entries={key:entry},version='fixture-v1'),internal_token=SECRET,cursor_key=KEY)
    service=app.state.gold_service
    args={'runKey':key,'duration':'60','mode':'HISTORICAL','selectedStartSec':'0','range':'CUSTOM','fromSec':'0','toSec':'60'}
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
                headers={'Authorization':'Bearer '+SECRET}) as http:
            publication=await http.get(PREFIX+'/publication',params=args)
            assert publication.status_code==200,publication.text
            validate('Publication',publication.json())
            etag=publication.headers['etag']
            unchanged=await http.get(PREFIX+'/publication',params=args,headers={'If-None-Match':etag})
            assert unchanged.status_code==304 and not unchanged.content
            def unavailable(): raise FileNotFoundError('fixture authority unavailable')
            entry.validate_authority=unavailable
            unavailable_response=await http.get(PREFIX+'/publication',params=args,headers={'If-None-Match':etag})
            assert unavailable_response.status_code==503,unavailable_response.text
            entry.validate_authority=lambda:None
            overview=await http.get(PREFIX+'/overview',params=args)
            assert overview.status_code==200,overview.text
            data=overview.json()
            validate('OverviewPage',data)
            assert data['kpis']['movingSpeed']['value']==30
            assert data['kpis']['observedLoad']['value']==10
            assert data['kpis']['observedLoad']['unit']=='vehicles'
            assert data['kpis']['observedLoad']['delta']['absoluteUnit']=='vehicles'
            assert data['definition']['pressure']['state']=='INACTIVE'
            assert data['kpis']['highPressureCount']['value'] is None
            detail=await http.get(PREFIX+'/intersections/A',params={'selectionToken':data['selectionToken']})
            assert detail.status_code==200,detail.text
            validate('IntersectionDetailPage',detail.json())
            assert detail.json()['directions']==['East']
            client.available=False
            outage=await http.get(PREFIX+'/intersections/A',params={'selectionToken':data['selectionToken']})
            assert outage.status_code==503,outage.text
            assert outage.json()['error']['code']=='GOLD_CLICKHOUSE_UNAVAILABLE'
            client.available=True
            before=publication.json()['publicationToken']
            row_queries=len(physical_queries)
            with state._tx() as db:
                db.execute("UPDATE business_metadata_cursor SET sequence=sequence+1 WHERE stream='SCHEDULE'")
            changed=await http.get(PREFIX+'/publication',params=args,headers={'If-None-Match':etag})
            assert changed.status_code==200 and changed.headers['etag']!=etag
            assert changed.json()['publicationToken']==before
            with state._tx() as db:
                db.execute("UPDATE business_metadata_cursor SET sequence=sequence+1 WHERE stream='MEASUREMENT'")
            measurement=await http.get(PREFIX+'/publication',params=args,headers={'If-None-Match':changed.headers['etag']})
            assert measurement.status_code==200
            assert measurement.json()['publicationToken']==before
            assert measurement.headers['etag']!=changed.headers['etag']
            assert len(physical_queries)==row_queries
            with state._tx() as db:
                db.execute("UPDATE core_window SET generation=generation+1 WHERE start=0")
            stale=await http.get(PREFIX+'/intersections/A',params={'selectionToken':data['selectionToken']})
            assert stale.status_code==409,stale.text
            # Physical bytes without a published authority anchor must not leak.
            with state._tx() as db:
                db.execute("UPDATE business_publication SET state='PENDING'")
            for scope in ({'runKey':key,'duration':'60'},
                    {'runKey':key,'duration':'60','range':'CUSTOM','fromSec':'0','toSec':'60'}):
                empty=await http.get(PREFIX+'/overview',params=scope)
                assert empty.status_code==200,empty.text
                validate('OverviewPage',empty.json())
                assert empty.json()['selected'] is None
                load=empty.json()['kpis']['observedLoad']
                assert load['value'] is None and load['unit']=='vehicles' and load['status']=='UNAVAILABLE'
                assert load['delta']['absolute'] is None and load['delta']['relativePct'] is None
                assert load['delta']['absoluteUnit']=='vehicles'
                assert set(empty.json()['kpis'])==set(data['kpis'])
                assert all(k['value'] is None for k in empty.json()['kpis'].values())
    finally:
        app.state.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('published',[{'duration':60},{'duration':300}],indirect=True)
async def test_qualified_pressure_four_cards_ranking_and_persistence(published):
    query,key,target,state,rid=published
    duration=state.store.conn.execute("SELECT duration FROM core_window WHERE id='w1'").fetchone()[0]
    class Client(FixtureClient):
        def ping(self): return True
        def close(self): pass
    client=Client()
    database='stage_a_probe_'+'0'*16
    IsolatedClickHouseRows(client,database).insert(rid,target.rows[rid])
    from de.gold_serving.registry import APPROVED_PROFILE
    entry=SimpleNamespace(run_key=key,checkpoint=query.reader.checkpoint,target={'database':database},
        pressure_digest='6dc7c0aca64d8f1dfedff1c1132ad18c96f836298b3f556cbb1b91c57727f8de',
        validate_authority=lambda:None,qualification=lambda:dict(status='VERIFIED',digest=APPROVED_PROFILE,
            qualificationReference='Synthetic fixture attestation, not retained physical acceptance'),connect=lambda:client)
    app=create_app(SimpleNamespace(entries={key:entry},version='fixture-v1'),internal_token=SECRET,cursor_key=KEY)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
                headers={'Authorization':'Bearer '+SECRET}) as http:
            response=await http.get(PREFIX+'/overview',params=dict(runKey=key,duration=duration,range='CUSTOM',fromSec=0,toSec=duration))
            assert response.status_code==200,response.text
            data=response.json()
            validate('OverviewPage',data)
            assert data['definition']['pressure']['state']=='ACTIVE'
            assert data['kpis']['highPressureCount']['value']==1
            assert data['kpis']['highPressureCount']['highIntersectionIds']==['A']
            assert data['ranking']['rows'][0]['score']['value']==pytest.approx(27.6)
            assert data['definition']['pressure']['highThreshold']==(25 if duration==60 else 20.4)
            assert data['ranking']['rows'][0]['currentHighStreak']==dict(value=1,status='OK',fromSec=0,toSec=duration,lowerBound=False)
            assert data['persistence']['rows'][0]['highShare']==100
            assert data['persistence']['rows'][0]['segments']==[dict(fromSec=0,toSec=duration,
                status='OBSERVED_HIGH_WINDOWS',leftCensored=True,rightCensored=True)]
    finally:
        app.state.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('published,expected',[(dict(case,duration=duration),expected) for duration in (60,300) for case,expected in [
    ({'vehicles':0,'stopped':0,'speed':None,'queue':0,'occupancy':0},('NOT_APPLICABLE',None,'NOT_APPLICABLE',None,'OK',0)),
    ({'vehicles':10,'stopped':10,'speed':None,'queue':20,'occupancy':50},('NOT_APPLICABLE',None,'OK',100,'OK',1)),
    ({'speed':None},('UNAVAILABLE',None,'OK',20,'OK',1)),
    ({'occupancy':None},('OK',30,'OK',20,'UNAVAILABLE',None)),
]],indirect=['published'])
async def test_quality_cases_through_http(published,expected):
    app,_,_,_=fixture_app(published)
    key=published[1]
    duration=published[3].store.conn.execute("SELECT duration FROM core_window WHERE id='w1'").fetchone()[0]
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
                headers={'Authorization':'Bearer '+SECRET}) as http:
            response=await http.get(PREFIX+'/overview',params=dict(runKey=key,duration=duration,range='CUSTOM',fromSec=0,toSec=duration))
            assert response.status_code==200,response.text
            data=response.json()
            validate('OverviewPage',data)
            for name,status,value in zip(('movingSpeed','stoppedRatio','highPressureCount'),expected[::2],expected[1::2]):
                assert data['kpis'][name]['status']==status
                assert data['kpis'][name]['value']==value
            assert data['kpis']['queueP95']['status']=='OK'
            if 'UNAVAILABLE' in expected:
                assert data['quality']['status']=='COMPLETE'
    finally:
        app.state.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('published',[{'duration':60},{'duration':300}],indirect=True)
@pytest.mark.parametrize('profile',['UNKNOWN','UNQUALIFIED'])
async def test_inapplicable_pressure_withholds_family_only(published,profile):
    app,_,_,_=fixture_app(published,profile)
    duration=published[3].store.conn.execute("SELECT duration FROM core_window WHERE id='w1'").fetchone()[0]
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
                headers={'Authorization':'Bearer '+SECRET}) as http:
            response=await http.get(PREFIX+'/overview',params=dict(runKey=published[1],duration=duration,range='CUSTOM',fromSec=0,toSec=duration))
            assert response.status_code==200,response.text
            data=response.json()
            assert data['definition']['pressure']['state']=='UNAVAILABLE'
            assert data['definition']['pressure']['highThreshold'] is None
            assert data['kpis']['highPressureCount']['value'] is None
            assert data['ranking']['rows'][0]['rank'] is None
            assert data['persistence']['rows']==[]
            assert all(data['kpis'][name]['status']=='OK' for name in ('movingSpeed','stoppedRatio','queueP95'))
    finally:
        app.state.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('published',[{'duration':duration,'directions':('East','West')} for duration in (60,300)],indirect=True)
async def test_missing_required_approach_is_not_zero_or_known_subset_max(published):
    app,_,_,_=fixture_app(published)
    duration=published[3].store.conn.execute("SELECT duration FROM core_window WHERE id='w1'").fetchone()[0]
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
                headers={'Authorization':'Bearer '+SECRET}) as http:
            response=await http.get(PREFIX+'/overview',params=dict(runKey=published[1],duration=duration,range='CUSTOM',fromSec=0,toSec=duration))
            assert response.status_code==200,response.text
            data=response.json()
            validate('OverviewPage',data)
            assert data['kpis']['highPressureCount']['status']=='UNAVAILABLE'
            assert data['kpis']['highPressureCount']['value'] is None
            assert data['ranking']['rows'][0]['score']['value'] is None
            assert data['quality']['status']=='COMPLETE'
    finally:
        app.state.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('published',[{'cutoff':600}],indirect=True)
async def test_historical_stability_later_publication_and_same_window_revision(published):
    from de.gold_runtime.business_publication import BusinessPublisher
    from de.gold_runtime.processing_ledger import CoreWorkLedger
    from de.gold.business import VERIFIED_DEFINITION
    from de.silver.incremental_contract import canonical_bytes
    query,key,target,state,initial_id=published
    app,_,_,adapter=fixture_app(published)
    initial_payload=state.store.conn.execute('SELECT payload FROM business_result WHERE id=?',(initial_id,)).fetchone()[0]
    ledger=CoreWorkLedger(state.store,'live',state.lease_token)
    def publish_one(start):
        work=state.reserve_next()
        assert work is not None
        window=state.store.conn.execute('SELECT start FROM core_window WHERE id=?',(work['window_id'],)).fetchone()
        assert window[0]==start
        assert state.finish(ledger,work,'proof-'+str(start),60,canonical_bytes({}),definition_set=VERIFIED_DEFINITION,
            source_semantics='silver_observation_metadata_v1',coverage_policy='isolated_strict_v1',
            population_digest=original_population,metadata_digest='metadata-'+str(start))
        obligation=state.store.conn.execute("SELECT id,projection_hash FROM business_obligation WHERE state='PENDING'").fetchone()
        document=json.loads(initial_payload)
        document['start_us']=start*1_000_000
        publisher=BusinessPublisher(state,target)
        result_id=publisher.save_computed(obligation['id'],obligation['projection_hash'],canonical_bytes(document))
        assert publisher.publish_once()=='PUBLISHED'
        adapter.insert(result_id,target.rows[result_id])
    from de.gold_runtime.business_selection import Selection
    original_population=query.snapshot(Selection(key,60,0,0,60))['windows'][0]['identity']['population_digest']
    args=dict(runKey=key,duration=60,mode='HISTORICAL',selectedStartSec=0,range='CUSTOM',fromSec=0,toSec=60)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
                headers={'Authorization':'Bearer '+SECRET}) as http:
            before=await http.get(PREFIX+'/publication',params=args)
            assert before.status_code==200,before.text
            publish_one(60)
            after=await http.get(PREFIX+'/publication',params=args,headers={'If-None-Match':before.headers['etag']})
            assert after.status_code==200,after.text
            assert after.json()['publicationToken']==before.json()['publicationToken']
            assert after.json()['latest']['startSec']==60
            assert after.headers['etag']!=before.headers['etag']
            with state._tx() as db:
                ledger._advance_work(db,'w1','receipt')
            publish_one(0)
            replaced=await http.get(PREFIX+'/publication',params=args)
            assert replaced.status_code==200,replaced.text
            assert replaced.json()['publicationToken']!=after.json()['publicationToken']
            assert replaced.json()['selected']['publication']['revision']==2
            assert replaced.json()['latest']['startSec']==60
    finally:
        app.state.close()


@pytest.mark.asyncio
async def test_replaced_authority_marker_refuses_warm_session_and_matching_etag(published):
    app,_,_,_=fixture_app(published)
    query,key,_,_,_=published
    marker=query.reader.checkpoint.parent/'.stage-a-db-identity'
    original=marker.read_bytes()
    args=dict(runKey=key,duration=60,range='CUSTOM',fromSec=0,toSec=60)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
                headers={'Authorization':'Bearer '+SECRET}) as http:
            publication=await http.get(PREFIX+'/publication',params=args)
            data=await http.get(PREFIX+'/overview',params=args)
            assert publication.status_code==data.status_code==200
            marker.write_bytes(b'wrong disposable fixture identity\n')
            unavailable=await http.get(PREFIX+'/publication',params=args,headers={'If-None-Match':publication.headers['etag']})
            assert unavailable.status_code==502,unavailable.text
            cached=await http.get(PREFIX+'/intersections/A',params={'selectionToken':data.json()['selectionToken']})
            assert cached.status_code==502,cached.text
    finally:
        marker.write_bytes(original)
        app.state.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('fault',[None,'authority','physical','grants','schema'])
async def test_readiness_checks_grants_schema_dependencies_and_recovers_without_metric_reads(fault):
    key='a'*64
    database='stage_a_probe_'+'0'*16
    current=[fault]
    statements=[]
    closed=[]
    class Client:
        def ping(self): return current[0]!='physical'
        def close(self): closed.append(True)
        def query(self,sql):
            statements.append(sql)
            if sql=='SHOW GRANTS':
                grants=['GRANT SELECT ON '+database+'.gold_v1_'+grain+'_window TO serving'
                    for grain in ('direction','intersection','network')]
                if current[0]=='grants': grants.append('GRANT INSERT ON '+database+'.gold_v1_network_window TO serving')
                return SimpleNamespace(result_rows=[(grant,) for grant in grants])
            assert sql.startswith('SELECT result_id,row_key,row_hash,payload_json FROM '+database+'.gold_v1_')
            assert sql.endswith(' LIMIT 0')
            types=['FixedString(64)']*3+['String']
            if current[0]=='schema': types[0]='String'
            return SimpleNamespace(column_names=('result_id','row_key','row_hash','payload_json'),
                column_types=[SimpleNamespace(name=name) for name in types])
    client=Client()
    def authority():
        if current[0]=='authority': raise FileNotFoundError('private disposable authority path')
    entry=SimpleNamespace(run_key=key,target={'database':database},validate_authority=authority,
        qualification=lambda:{},connect=lambda:client)
    app=create_app(SimpleNamespace(entries={key:entry},version='readiness-fixture'),internal_token=SECRET,cursor_key=KEY)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
                headers={'Authorization':'Bearer '+SECRET}) as http:
            response=await http.get(PREFIX+'/ready')
            assert response.status_code==(200 if fault is None else 503),response.text
            validate('Readiness',response.json())
            assert response.json()['state']==('READY' if fault is None else 'NOT_READY')
            assert 'private disposable' not in response.text
            current[0]=None
            recovered=await http.get(PREFIX+'/ready')
            assert recovered.status_code==200,recovered.text
            assert recovered.json()['physicalCoverage']=='NOT_EVALUATED'
            assert recovered.json()['legacyMartReadiness']=='NOT_EVALUATED'
    finally:
        app.state.close()
    assert statements and closed


@pytest.mark.asyncio
@pytest.mark.parametrize('published',[{'duration':duration,'occupancy_method':'lane_percent_v2'} for duration in (60,300)],indirect=True)
async def test_unsupported_occupancy_method_withholds_pressure_but_preserves_native_metrics(published):
    app,_,_,_=fixture_app(published)
    duration=published[3].store.conn.execute("SELECT duration FROM core_window WHERE id='w1'").fetchone()[0]
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
                headers={'Authorization':'Bearer '+SECRET}) as http:
            response=await http.get(PREFIX+'/overview',params=dict(runKey=published[1],duration=duration,
                range='CUSTOM',fromSec=0,toSec=duration))
            assert response.status_code==200,response.text
            data=response.json()
            validate('OverviewPage',data)
            assert data['kpis']['highPressureCount']['value'] is None
            assert data['ranking']['rows'][0]['score']['value'] is None
            assert data['ranking']['rows'][0]['rank'] is None
            assert data['heatmap'][0]['pressure']['value'] is None
            assert data['heatmap'][0]['pressure']['severity'] is None
            assert data['quality']['status']=='COMPLETE'
            for metric in ('movingSpeed','stoppedRatio','queueP95'):
                assert data['kpis'][metric]['status']=='OK'
            detail=await http.get(PREFIX+'/intersections/A',params={'selectionToken':data['selectionToken']})
            assert detail.status_code==200,detail.text
            validate('IntersectionDetailPage',detail.json())
            metrics=detail.json()['selectedDirections'][0]['metrics']
            assert metrics['pressureScore']['value'] is None
            # An unsupported Pressure occupancy method does not erase a
            # separately measured queue or native speed/stopped population.
            assert metrics['queueP95']['status']=='OK'
    finally:
        app.state.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('published',[{'duration':d,'cutoff':3*d} for d in (60,300)],indirect=True)
async def test_alignment_no_anchor_quality_matches_gap_timeline(published):
    query,key,_,state,_=published
    duration=state.store.conn.execute("SELECT duration FROM core_window WHERE id='w1'").fetchone()[0]
    with state._tx() as db:
        db.execute("UPDATE business_publication SET state='PENDING'")
    app,_,_,_=fixture_app(published)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
                headers={'Authorization':'Bearer '+SECRET}) as http:
            response=await http.get(PREFIX+'/overview',params=dict(runKey=key,duration=duration,range='CUSTOM',fromSec=0,toSec=3*duration))
            assert response.status_code==200,response.text
            data=response.json()
            validate('OverviewPage',data)
            states=[w['state'] for w in data['timeline']]
            assert len(states)==3
            assert data['quality']['missingWindows']==sum(s not in ('PUBLISHED','REPROCESSING') for s in states)
            assert data['quality']['reprocessingWindows']==states.count('REPROCESSING')
            assert data['quality']['missingWindows']+data['quality']['reprocessingWindows']==3
            assert data['quality']['status']=='UNAVAILABLE'
            assert data['quality']['physicalVerification']=='NO_EFFECTIVE_ROWS'
            assert data['quality']['slotStates']==[]
    finally: app.state.close()
