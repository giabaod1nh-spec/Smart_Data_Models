import json
import time
from types import SimpleNamespace

import httpx
import pytest

from contracts.observation_schedule import ObservationSchedule
from de.gold_runtime.business_metadata import BusinessMetadata
from de.gold_runtime.business_state import BusinessState,IsolatedBusinessStore
from de.gold_runtime.processing_ledger import canonical_run_identity
from de.gold_serving.app import create_app
from de.silver.incremental_contract import canonical_bytes,canonical_hash
from de.silver.observation_contract import ObservationMetadataCursor
from de.tests.gold_runtime.test_stage_a_business_state import opened,staged_v1,_schedule_fixture_receipt
from de.tests.gold_serving.test_api import SECRET,KEY,PREFIX,validate


@pytest.fixture
def long_run(staged_v1):
    schedule=ObservationSchedule('long-serving-fixture',1,'b'*64,'c'*64,'v1:sha256:'+'a'*64,
        (('A',('East',)),),10_000,1_000_000,10_000,1)
    identity=canonical_run_identity(schedule.run_id,1,schedule.topology_digest,schedule.manifest_digest)
    key=canonical_hash(identity)
    with opened(staged_v1,IsolatedBusinessStore) as (store,ledger):
        state=BusinessState(store,'live',ledger.token)
        with state._tx() as db:
            db.execute('INSERT INTO core_run(id,identity) VALUES (?,?)',(key,canonical_bytes(identity)))
            db.execute('UPDATE core_window SET run_key=?,eligible=0',(key,))
            db.execute("UPDATE core_work SET state='OPEN',eligible_at=NULL")
        metadata=BusinessMetadata(state)
        started=_schedule_fixture_receipt(schedule,ObservationMetadataCursor(stream='SCHEDULE'))
        metadata.apply(started)
        cursor=started.after
        for first in range(0,1800,16):
            page=_schedule_fixture_receipt(schedule,cursor,[dict(ordinal=i,outcome='MISSED_TICK',events=[])
                for i in range(first,min(first+16,1800))])
            assert metadata.apply(page)=='APPLIED'
            cursor=page.after
        metadata.apply(_schedule_fixture_receipt(schedule,cursor,lifecycle='ENDED',tick=1_800_000_000,cutoff=1_800_000_000))
        class Client:
            def ping(self): return True
            def close(self): pass
        entry=SimpleNamespace(run_key=key,checkpoint=store.db_path,target={'database':'stage_a_probe_'+'0'*16},
            pressure_digest=None,
            validate_authority=lambda:None,qualification=lambda:dict(status='UNKNOWN',digest=None,qualificationReference=None),
            connect=lambda:Client())
        yield state,schedule,key,entry


@pytest.mark.asyncio
async def test_whole_range_pagination_and_early_gap_transition_invalidate_all_pages(long_run):
    state,schedule,key,entry=long_run
    app=create_app(SimpleNamespace(entries={key:entry},version='fixture-v1'),internal_token=SECRET,cursor_key=KEY)
    service=app.state.gold_service
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
                headers={'Authorization':'Bearer '+SECRET}) as http:
            args=dict(runKey=key,duration='60',mode='HISTORICAL',selectedStartSec='0',range='CUSTOM',fromSec='0',toSec='1800')
            first=await http.get(PREFIX+'/overview',params=args)
            assert first.status_code==200,first.text
            first=first.json()
            validate('OverviewPage',first)
            assert len(first['timeline'])==12 and first['analysis']['expectedWindows']==30
            second=await http.get(PREFIX+'/overview',params={'cursor':first['analysis']['nextCursor']})
            assert second.status_code==200,second.text
            second=second.json()
            assert len(second['timeline'])==12
            third=await http.get(PREFIX+'/overview',params={'cursor':second['analysis']['nextCursor']})
            assert third.status_code==200,third.text
            assert len(third.json()['timeline'])==6 and third.json()['analysis']['nextCursor'] is None
            assert first['selectionToken']==second['selectionToken']==third.json()['selectionToken']
            # Change an early analysis gap in the disposable authority only.
            outcome=dict(outcome='DELIVERED',events=[dict(eventId=schedule.event_ids(0)[0],disposition='BUNDLE_VALID')])
            with state._tx() as db:
                db.execute('UPDATE business_observation_slot SET outcome=? WHERE run_key=? AND ordinal=0',
                    (canonical_bytes(outcome),key))
                db.execute("UPDATE business_metadata_cursor SET sequence=sequence+1 WHERE stream='SCHEDULE'")
            stale=await http.get(PREFIX+'/overview',params={'cursor':first['analysis']['nextCursor']})
            assert stale.status_code==409,stale.text
    finally:
        app.state.close()
