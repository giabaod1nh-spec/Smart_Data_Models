from types import SimpleNamespace
import sqlite3

import httpx
import pytest

from de.gold_runtime.business_publication import DivergentResult
from de.gold_runtime.business_reader import IncompleteGoldResult,StaleGoldSelection
from de.gold_runtime.business_selection import QueryBudgetExceeded,QueryTimeout
from de.gold_runtime.checkpoint_store import CoreStateFault
from de.gold.business import ResourceLimit
from de.gold_serving.admission import ServingBusy
from de.gold_serving.app import create_app
from de.gold_serving.sessions import InvalidCursor,SelectionExpired
from de.tests.gold_serving.test_api import SECRET,KEY,PREFIX
from de.tests.gold_serving.test_api import fixture_app
from de.tests.gold_runtime.test_business_serving_selection import published
from de.tests.gold_runtime.test_stage_a_business_state import staged_v1


@pytest.mark.asyncio
@pytest.mark.parametrize('error,status,code',[
    (QueryBudgetExceeded('private-path'),422,'QUERY_BUDGET_EXCEEDED'),
    (ResourceLimit('private-path'),422,'QUERY_BUDGET_EXCEEDED'),
    (QueryTimeout('private-path'),504,'QUERY_TIMEOUT'),
    (ServingBusy('private-path'),429,'GOLD_SERVING_BUSY'),
    (IncompleteGoldResult('private-path'),502,'GOLD_MANIFEST_INCOMPLETE'),
    (DivergentResult('private-path'),502,'GOLD_MANIFEST_DIVERGENT'),
    (CoreStateFault('private-path'),502,'GOLD_AUTHORITY_INTEGRITY'),
    (FileNotFoundError('private-path'),503,'GOLD_AUTHORITY_UNAVAILABLE'),
    (sqlite3.OperationalError('database is locked'),503,'GOLD_AUTHORITY_LOCKED'),
    (InvalidCursor('private-path'),400,'INVALID_CURSOR'),
    (SelectionExpired('private-path'),410,'SELECTION_EXPIRED'),
    (StaleGoldSelection('private-path'),409,'SELECTION_CHANGED'),
])
async def test_typed_transport_failures_never_serialize_raw_exception(error,status,code):
    app=create_app(SimpleNamespace(entries={},version='fixture'),internal_token=SECRET,cursor_key=KEY)
    def fail(*args): raise error
    app.state.gold_service._overview=fail
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
                headers={'Authorization':'Bearer '+SECRET}) as http:
            response=await http.get(PREFIX+'/overview',params={'runKey':'a'*64,'duration':60})
            assert response.status_code==status,response.text
            assert response.json()['error']['code']==code
            assert response.json()['data'] is None
            assert 'private-path' not in response.text
    finally:
        app.state.close()


@pytest.mark.asyncio
async def test_unknown_run_and_unsupported_duration():
    app=create_app(SimpleNamespace(entries={},version='fixture'),internal_token=SECRET,cursor_key=KEY)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
                headers={'Authorization':'Bearer '+SECRET}) as http:
            response=await http.get(PREFIX+'/runs/'+'a'*64)
            assert response.status_code==404 and response.json()['error']['code']=='RUN_NOT_FOUND'
            response=await http.get(PREFIX+'/overview',params={'runKey':'a'*64,'duration':120})
            assert response.status_code==422 and response.json()['error']['code']=='UNSUPPORTED_DURATION'
    finally:
        app.state.close()


@pytest.mark.asyncio
async def test_actual_wire_bytes_cannot_exceed_page_budget():
    app=create_app(SimpleNamespace(entries={},version='fixture'),internal_token=SECRET,cursor_key=KEY)
    app.state.gold_service._overview=lambda *args:dict(oversized='x'*(512*1024))
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
                headers={'Authorization':'Bearer '+SECRET}) as http:
            response=await http.get(PREFIX+'/overview',params={'runKey':'a'*64,'duration':60})
            assert response.status_code==422
            assert response.json()['error']['code']=='QUERY_BUDGET_EXCEEDED'
    finally:
        app.state.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('fault',['read-timeout','connect-timeout','wrapped-timeout','server-timeout',
    'server-socket-timeout','server-row-budget','server-timeout-wrapped','refused','unknown'])
@pytest.mark.parametrize('phase',['connect','query'])
async def test_real_driver_exception_shapes_map_safely_and_release_client(published,fault,phase):
    from clickhouse_connect.driver.exceptions import DatabaseError,OperationalError
    from urllib3.exceptions import ReadTimeoutError,ConnectTimeoutError,NewConnectionError,MaxRetryError
    errors={
        'read-timeout':ReadTimeoutError(None,'private-url','private timeout'),
        'connect-timeout':ConnectTimeoutError('private timeout'),
        'wrapped-timeout':MaxRetryError(None,'private-url',ReadTimeoutError(None,'private-url','private timeout')),
        'server-timeout':DatabaseError('private SQL',code=159,name='TIMEOUT_EXCEEDED'),
        'server-socket-timeout':DatabaseError('private SQL',code=209,name='SOCKET_TIMEOUT'),
        'server-row-budget':DatabaseError('private SQL',code=158,name='TOO_MANY_ROWS'),
        'server-timeout-wrapped':OperationalError('private SQL',code=159,name='TIMEOUT_EXCEEDED'),
        'refused':NewConnectionError(None,'private refused'),
        'unknown':DatabaseError('private SQL',code=9999,name='UNKNOWN_ERROR'),
    }
    raw=errors[fault]
    if fault in ('read-timeout','connect-timeout','wrapped-timeout','refused'):
        error=OperationalError('private SQL and endpoint')
        error.__cause__=raw
    else:
        error=raw
    if fault=='server-timeout-wrapped':
        error=ConnectionError('private physical read endpoint')
        error.__cause__=raw
    app,client,entry,_=fixture_app(published)
    closed=[]
    client.close=lambda:closed.append(True)
    original=client.query
    connect=entry.connect
    def fail(*args,**kwargs): raise error
    if phase=='connect': entry.connect=fail
    else: client.query=fail
    expected=(422,'QUERY_BUDGET_EXCEEDED') if fault=='server-row-budget' else (
        (503,'GOLD_CLICKHOUSE_UNAVAILABLE') if fault in ('refused','unknown') else (504,'QUERY_TIMEOUT'))
    args=dict(runKey=published[1],duration=60,range='CUSTOM',fromSec=0,toSec=60)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
                headers={'Authorization':'Bearer '+SECRET}) as http:
            response=await http.get(PREFIX+'/overview',params=args)
            assert response.status_code==expected[0],response.text
            assert response.json()['error']['code']==expected[1]
            assert 'private' not in response.text
            assert app.state.gold_service.clients.busy==set()
            assert all(value==(None,None) for value in app.state.gold_service.clients.slots)
            if phase=='query': assert closed
            client.query=original
            entry.connect=connect
            recovered=await http.get(PREFIX+'/overview',params=args)
            assert recovered.status_code==200,recovered.text
    finally:
        app.state.close()


@pytest.mark.asyncio
async def test_installed_driver_real_loopback_read_timeout_maps_504_and_recovers(published,monkeypatch):
    from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
    import threading
    from de.gold_serving.registry import Entry
    release=threading.Event()
    received=threading.Event()
    class SilentEndpoint(BaseHTTPRequestHandler):
        def do_GET(self):
            received.set()
            release.wait(3)
        do_POST=do_GET
        def log_message(self,*args): pass
    server=ThreadingHTTPServer(('127.0.0.1',0),SilentEndpoint)
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    app,_,entry,_=fixture_app(published)
    original=entry.connect
    monkeypatch.setenv('STAGE_B_TEST_CH_USER','fixture')
    monkeypatch.setenv('STAGE_B_TEST_CH_PASSWORD','fixture-only')
    config=SimpleNamespace(target=dict(host='127.0.0.1',port=server.server_port,secure=False,database='fixture',
        usernameEnv='STAGE_B_TEST_CH_USER',passwordEnv='STAGE_B_TEST_CH_PASSWORD'))
    entry.connect=lambda:Entry.connect(config)
    args=dict(runKey=published[1],duration=60,range='CUSTOM',fromSec=0,toSec=60)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
                headers={'Authorization':'Bearer '+SECRET}) as http:
            response=await http.get(PREFIX+'/overview',params=args)
            assert response.status_code==504,response.text
            assert received.is_set()
            assert response.json()['error']['code']=='QUERY_TIMEOUT'
            assert 'fixture-only' not in response.text
            assert app.state.gold_service.clients.busy==set()
            entry.connect=original
            recovered=await http.get(PREFIX+'/overview',params=args)
            assert recovered.status_code==200,recovered.text
    finally:
        release.set()
        server.shutdown()
        server.server_close()
        thread.join(2)
        app.state.close()
