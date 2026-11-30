"""Finite real public API negatives/navigation using a disposable Gold fixture.

Imports test builders only for newly allocated authorities/rows. Never mutates
retained Gold or PostgreSQL. The proxy is a loopback transport fault fixture.
"""
from contextlib import ExitStack,contextmanager
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import sys
import threading
import time
from types import SimpleNamespace

import httpx

from de.gold_runtime.business_clickhouse import IsolatedClickHouseRows
from de.gold_runtime.business_selection import Selection
from de.gold_serving.registry import APPROVED_PRESSURE
from de.silver.incremental_contract import canonical_hash
from de.tests.gold_runtime.test_business_serving_selection import published
from de.tests.gold_runtime.test_stage_a_business_state import staged_v1
from de.tests.gold_serving.test_physical import publish_range


def write(path,value):
    path.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n',encoding='utf-8')


@contextmanager
def fixture(output,*,duration=60,count=24,directions=None,cutoff=10800):
    import clickhouse_connect
    with ExitStack() as stack:
        writer=clickhouse_connect.get_client(host='127.0.0.1',port=18125,username='default',password='',
            connect_timeout=1,send_receive_timeout=2,query_retries=0)
        stack.callback(writer.close)
        database='stage_a_probe_'+secrets.token_hex(8)
        writer.command('CREATE DATABASE '+database)
        stack.callback(writer.command,'DROP DATABASE '+database+' SYNC')
        target=IsolatedClickHouseRows(writer,database)
        target.initialize()
        user='stage_b_public_'+secrets.token_hex(6)
        password=secrets.token_hex(32)
        writer.command("CREATE USER "+user+" IDENTIFIED WITH sha256_password BY '"+password+"'")
        stack.callback(writer.command,'DROP USER '+user)
        for grain in ('direction','intersection','network'):
            writer.command('GRANT SELECT ON '+database+'.gold_v1_'+grain+'_window TO '+user)
        state=SimpleNamespace(lock=threading.Lock(),mode='normal',release=threading.Event(),entered=0,data_queries=0,events=[])
        class Proxy(BaseHTTPRequestHandler):
            protocol_version='HTTP/1.1'
            def setup(self):
                super().setup()
                self.upstream=httpx.Client(timeout=4)
            def finish(self):
                try: self.upstream.close()
                finally: super().finish()
            def log_message(self,*args): pass
            def exchange(self):
                body=self.rfile.read(int(self.headers.get('Content-Length','0')))
                metric=b'row_key,row_hash,length(payload_json)' in body
                with state.lock:
                    if metric: state.data_queries+=1
                    slow=metric and state.mode=='slow'
                    if slow: state.entered+=1
                    down=state.mode=='down'
                if down:
                    payload=b'Owned fixture endpoint unavailable\n'
                    self.send_response(503)
                    self.send_header('Content-Length',str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return
                if slow:
                    state.release.wait(4)
                headers={k:v for k,v in self.headers.items() if k.lower() not in ('host','connection','transfer-encoding','content-length')}
                try:
                    with self.upstream.stream(self.command,'http://127.0.0.1:18125'+self.path,headers=headers,content=body) as response:
                        payload=bytearray()
                        for block in response.iter_raw():
                            payload.extend(block)
                            if len(payload)>2*1024*1024: raise OSError('Fixture response bound exceeded')
                    with state.lock:
                        state.events.append(dict(method=self.command,bodyBytes=len(body),chunked=bool(self.headers.get('Transfer-Encoding')),
                            status=response.status_code,responseBytes=len(payload)))
                    self.send_response(response.status_code)
                    for key,value in response.headers.items():
                        if key.lower() not in ('content-length','transfer-encoding','connection'):
                            self.send_header(key,value)
                    self.send_header('Content-Length',str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                except (OSError,httpx.HTTPError) as error:
                    with state.lock: state.events.append(dict(errorType=type(error).__name__))
                    self.close_connection=True
            do_GET=exchange
            do_POST=exchange
        class QuietServer(ThreadingHTTPServer):
            def handle_error(self,request,address):
                if not isinstance(sys.exc_info()[1],(ConnectionResetError,BrokenPipeError)):
                    super().handle_error(request,address)
        server=QuietServer(('127.0.0.1',0),Proxy)
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        def close_proxy():
            state.release.set()
            server.shutdown()
            server.server_close()
            thread.join(2)
        stack.callback(close_proxy)
        suffix=secrets.token_hex(4).upper()
        config=dict(host='127.0.0.1',port=server.server_port,secure=False,database=database,
            usernameEnv='STAGE_B_PUBLIC_CH_USER_'+suffix,passwordEnv='STAGE_B_PUBLIC_CH_PASSWORD_'+suffix)
        from de.gold_serving.registry import bounded_http_pool,OwnedClient
        from de.gold_serving.privileges import verify_read_only
        pool=bounded_http_pool()
        try:
            raw=clickhouse_connect.get_client(host=config['host'],port=config['port'],database=database,
                username=user,password=password,pool_mgr=pool,connect_timeout=1,send_receive_timeout=2,
                query_retries=0,settings={'readonly':1})
            probe=OwnedClient(raw,pool)
            try:
                verify_read_only(probe,database)
                assert probe.ping()
                for grain in ('direction','intersection','network'):
                    result=probe.query('SELECT result_id,row_key,row_hash,payload_json FROM '+database+'.gold_v1_'+grain+'_window LIMIT 0')
                    assert tuple(result.column_names)==('result_id','row_key','row_hash','payload_json')
            finally: probe.close()
        except Exception as error:
            pool.clear()
            write(output/'proxy-preflight.json',dict(status='FAILED',errorType=type(error).__name__,code=getattr(error,'code',None),events=state.events))
            raise RuntimeError('Disposable proxy preflight failed; inspect sanitized diagnostics') from None
        write(output/'proxy-preflight.json',dict(status='PASS',events=state.events))
        target_hash=canonical_hash([config['host'],config['port'],config['database'],False])
        parent=output/'disposable-authority'
        parent.mkdir()
        root=staged_v1.__wrapped__(parent)
        request=SimpleNamespace(param=dict(run_id='public-acceptance-fixture-'+suffix,single_run=True,cutoff=cutoff,duration=duration,
            directions=directions or tuple(sorted(('East',)+tuple('Approach'+str(i) for i in range(1,17)))),complete_approaches=True,
            publish_target=target_hash))
        built=stack.enter_context(contextmanager(published.__wrapped__)(root,request))
        query,key,rows,business,rid=built
        for result_id,physical in rows.rows.items(): target.insert(result_id,physical)
        physical=(query,key,target,business,rid,None,SimpleNamespace(target=config))
        publish_range(physical,count)
        identity=json.loads(business.store.conn.execute('SELECT identity FROM core_run WHERE id=?',(key,)).fetchone()[0])
        entry=dict(entryId='public-disposable-'+suffix,checkpoint=str(query.reader.checkpoint),expectedRunKey=key,
            expectedRunIdentity=identity,namespace='live',clickhouseTarget=config,expectedPublishTarget=target_hash,
            expectedPressureDefinitionDigest=APPROVED_PRESSURE,sourceApplicability=None)
        yield SimpleNamespace(entry=entry,key=key,physical=physical,proxy=state,
            environment={config['usernameEnv']:user,config['passwordEnv']:password})


def verify(context,environment,output):
    records=[]
    base='http://127.0.0.1:8081'
    key=context.key
    prefix='/api/analytics/v1'
    with httpx.Client(base_url=base,timeout=12) as http:
        anonymous=http.get(prefix+'/runs')
        assert anonymous.status_code==401
        login=http.post('/api/auth/login',json=dict(username=environment['STAGE_B_ADMIN_USERNAME'],password=environment['STAGE_B_ADMIN_PASSWORD']))
        assert login.status_code==200
        def get(path,params,expected,code=None):
            response=http.get(prefix+path,params=params)
            assert response.status_code==expected,(path,response.status_code,response.text[:1000])
            body=response.json()
            if code: assert body['error']['code']==code,body
            records.append(dict(path=path,status=response.status_code,code=code))
            assert response.headers.get('x-request-id') and response.headers.get('cache-control')=='no-store'
            return body['data'] if expected==200 else body
        historical=dict(runKey=key,duration=60,mode='HISTORICAL',selectedStartSec=1320,
            range='CUSTOM',fromSec=0,toSec=600,pageSize=1)
        old=get('/publication',{k:v for k,v in historical.items() if k!='pageSize'},200)
        data=get('/overview',historical,200)
        assert data['selected']['startSec']==1320 and data['analysis']['fromSec']==0 and data['analysis']['toSec']==600
        assert data['kpis']['movingSpeed']['value']==30
        publish_range(context.physical,25,first=24)
        new=get('/publication',{k:v for k,v in historical.items() if k!='pageSize'},200)
        assert new['publicationToken']==old['publicationToken'] and new['latest']['startSec']==1440
        latest=get('/overview',dict(runKey=key,duration=60,range='LAST_5M',pageSize=1),200)
        assert latest['selected']['startSec']==1440
        mapped=get('/overview',dict(runKey=key,duration=300,mode='HISTORICAL',selectedStartSec=1200,
            range='CUSTOM',fromSec=1200,toSec=1500,pageSize=1),200)
        assert mapped['selected']['startSec']==1200 and mapped['selected']['publication'] is None
        assert all(metric['value'] is None for metric in mapped['kpis'].values())
        get('/overview',dict(runKey=key,duration=300,mode='HISTORICAL',selectedStartSec=1320),400)
        get('/overview',[('runKey',key),('duration','60'),('duration','60')],400)
        get('/overview',dict(runKey=key,duration=60,path='arbitrary'),400)
        get('/overview',dict(runKey='f'*64,duration=60),404,'RUN_NOT_FOUND')
        get('/overview',dict(runKey=key,duration=120),422,'UNSUPPORTED_DURATION')
        get('/overview',dict(runKey=key,duration=60,range='CUSTOM',fromSec=0,toSec=7260),422,'RANGE_TOO_LARGE')
        get('/overview',dict(runKey=key,duration=60,mode='HISTORICAL',selectedStartSec=10800),404,'WINDOW_NOT_FOUND')
        get('/overview',dict(historical,publicationToken='invalid'),409,'SELECTION_CHANGED')
        # The two-entry session cache has legitimately evicted the first
        # handle after independent latest/300s queries. Prove410, reopen the
        # same intended Historical selector, then test unknown topology.
        get('/intersections/unknown',{'selectionToken':data['selectionToken']},410,'SELECTION_EXPIRED')
        reopened=get('/overview',historical,200)
        assert reopened['selected']['startSec']==1320
        get('/intersections/unknown',{'selectionToken':reopened['selectionToken']},404,'INTERSECTION_NOT_FOUND')
        # Valid selector, actual verified data, dense detail exceeds wire cap.
        dense=get('/overview',dict(runKey=key,duration=60,range='CUSTOM',fromSec=0,toSec=720,pageSize=12),200)
        get('/intersections/A',{'selectionToken':dense['selectionToken']},422,'QUERY_BUDGET_EXCEEDED')
        before=context.proxy.data_queries
        metadata=get('/publication',{k:v for k,v in historical.items() if k!='pageSize'},200)
        assert context.proxy.data_queries==before
        with context.proxy.lock:
            context.proxy.mode='slow'
            context.proxy.entered=0
            context.proxy.release.clear()
        try:
            def slow(start):
                return http.get(prefix+'/overview',params=dict(runKey=key,duration=60,mode='HISTORICAL',
                    selectedStartSec=start,range='CUSTOM',fromSec=0,toSec=60,pageSize=1))
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures=[pool.submit(slow,start) for start in (0,60)]
                until=time.monotonic()+2
                while context.proxy.entered<2 and time.monotonic()<until: time.sleep(0.01)
                assert context.proxy.entered==2
                busy=http.get(prefix+'/overview',params=historical)
                assert busy.status_code==429,busy.text
                records.append(dict(path='/overview',status=429,code=busy.json()['error']['code']))
                for future in futures:
                    timeout=future.result()
                    assert timeout.status_code==504,timeout.text
                    assert timeout.json()['error']['code']=='QUERY_TIMEOUT'
                    records.append(dict(path='/overview',status=504,code='QUERY_TIMEOUT'))
        finally:
            with context.proxy.lock: context.proxy.mode='normal'
            context.proxy.release.set()
        recovered=get('/overview',historical,200)
        assert recovered['kpis']['movingSpeed']['value']==30
        before=context.proxy.data_queries
        with context.proxy.lock: context.proxy.mode='down'
        try:
            get('/intersections/A',{'selectionToken':recovered['selectionToken']},503,'GOLD_CLICKHOUSE_UNAVAILABLE')
        finally:
            with context.proxy.lock: context.proxy.mode='normal'
        restored=get('/intersections/A',{'selectionToken':recovered['selectionToken']},200)
        assert restored['selectedDirections'][0]['metrics']['movingSpeed']['value']==30
        assert context.proxy.data_queries==before
        with context.proxy.lock:
            context.proxy.mode='slow'
            context.proxy.entered=0
            context.proxy.release.clear()
        cancelled=False
        try:
            try:
                http.get(prefix+'/overview',params=dict(runKey=key,duration=60,mode='HISTORICAL',
                    selectedStartSec=120,range='CUSTOM',fromSec=0,toSec=60,pageSize=1),timeout=0.2)
            except httpx.TimeoutException:
                cancelled=True
            assert cancelled and context.proxy.entered==1
            with ThreadPoolExecutor(max_workers=1) as pool:
                pending=pool.submit(slow,180)
                until=time.monotonic()+1
                while context.proxy.entered<2 and time.monotonic()<until: time.sleep(0.01)
                assert context.proxy.entered==2
                still_busy=http.get(prefix+'/overview',params=historical)
                assert still_busy.status_code==429,still_busy.text
                timed_out=pending.result()
                assert timed_out.status_code==504,timed_out.text
        finally:
            with context.proxy.lock: context.proxy.mode='normal'
            context.proxy.release.set()
        recovered=get('/overview',historical,200)
        write(output/'public-cases.json',dict(status='PASS',anonymousStatus=anonymous.status_code,
            historicalStartPreserved=True,unrelatedPublicationTokenStable=True,explicitDurationTarget=1200,
            unpublishedTargetState=mapped['selected']['state'],metadataPhysicalRowQueries=0,
            cachePhysicalOutageStatus=503,cacheRecoveredStatus=200,cacheReusePhysicalRowQueries=0,
            cancelledHttpRequestObserved=cancelled,cancelledWorkRetainedAdmissionStatus=still_busy.status_code,
            remainingSlowRequestStatus=timed_out.status_code,cancellationRecoveryStatus=200,
            readOnlyFixtureScope='New authority/database only; retained data and PostgreSQL unchanged',cases=records,
            restartSelectionToken=recovered['selectionToken']))
        return recovered['selectionToken']
