"""Actual SQLite lock failures on disposable authority copies, never retained data."""
from contextlib import closing
import sqlite3

import httpx
import pytest

from de.gold_runtime.business_state import IsolatedBusinessStore
from de.tests.gold_runtime.test_business_serving_selection import published
from de.tests.gold_runtime.test_stage_a_business_state import staged_v1
from de.tests.gold_serving.test_api import fixture_app,SECRET,PREFIX


@pytest.fixture
def locked_authority(published,tmp_path):
    query,_,_,state,_=published
    checkpoint=IsolatedBusinessStore.allocate_checkpoint(tmp_path)
    with closing(sqlite3.connect(checkpoint)) as copy:
        state.store.conn.backup(copy)
        # Rollback journaling permits an actual exclusive reader-blocking lock.
        # WAL writers normally allow concurrent readers and would not exercise
        # the locked-authority failure path required by this fixture.
        assert copy.execute('PRAGMA journal_mode=DELETE').fetchone()[0]=='delete'
    app,client,entry,_=fixture_app(published)
    entry.checkpoint=checkpoint
    locker=sqlite3.connect(checkpoint,isolation_level=None,check_same_thread=False)
    try:
        yield app,client,locker,published[1]
    finally:
        locker.rollback()
        locker.close()
        app.state.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('route',['conditional','cold','warm'])
async def test_actual_lock_refuses_conditional_cold_and_warm_reads_then_recovers(locked_authority,route):
    app,_,locker,key=locked_authority
    args=dict(runKey=key,duration=60,range='CUSTOM',fromSec=0,toSec=60)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
            headers={'Authorization':'Bearer '+SECRET}) as http:
        publication=await http.get(PREFIX+'/publication',params=args)
        assert publication.status_code==200,publication.text
        overview=await http.get(PREFIX+'/overview',params=args)
        assert overview.status_code==200,overview.text
        path=PREFIX+('/publication' if route=='conditional' else '/overview' if route=='cold' else '/intersections/A')
        params={'selectionToken':overview.json()['selectionToken']} if route=='warm' else args
        locker.execute('BEGIN EXCLUSIVE')
        try:
            response=await http.get(path,params=params,
                headers={'If-None-Match':publication.headers['etag']} if route=='conditional' else {})
            assert response.status_code==503,response.text
            assert response.json()['error']['code']=='GOLD_AUTHORITY_LOCKED'
            assert response.json()['data'] is None
        finally:
            locker.rollback()
        recovered=await http.get(path,params=params)
        assert recovered.status_code==200,recovered.text
        # A leaked read transaction would prevent this real exclusive lock.
        locker.execute('BEGIN EXCLUSIVE')
        locker.rollback()


@pytest.mark.asyncio
async def test_actual_lock_after_physical_read_cannot_serve_pinned_result(locked_authority):
    app,client,locker,key=locked_authority
    original=client.query
    locked=False
    def lock_after_query(*args,**kwargs):
        nonlocal locked
        result=original(*args,**kwargs)
        if not locked:
            locker.execute('BEGIN EXCLUSIVE')
            locked=True
        return result
    client.query=lock_after_query
    args=dict(runKey=key,duration=60,range='CUSTOM',fromSec=0,toSec=60)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
            headers={'Authorization':'Bearer '+SECRET}) as http:
        try:
            response=await http.get(PREFIX+'/overview',params=args)
            assert locked
            assert response.status_code==503,response.text
            assert response.json()['error']['code']=='GOLD_AUTHORITY_LOCKED'
            assert response.json()['data'] is None
        finally:
            locker.rollback()
            client.query=original
        recovered=await http.get(PREFIX+'/overview',params=args)
        assert recovered.status_code==200,recovered.text
