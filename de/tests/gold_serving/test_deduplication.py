from concurrent.futures import ThreadPoolExecutor,Future
import threading
from types import SimpleNamespace

from de.gold_serving.service import GoldService
from de.gold_serving.selectors import selection_query


def test_identical_concurrent_cold_requests_share_one_query(monkeypatch):
    import de.gold_serving.service as module
    waiting=threading.Event()
    class WaitingFuture(Future):
        def result(self,*args,**kwargs):
            waiting.set()
            return super().result(*args,**kwargs)
    monkeypatch.setattr(module,'Future',WaitingFuture)
    service=GoldService(SimpleNamespace(entries={},version='fixture'),'k'*32)
    started,release=threading.Event(),threading.Event()
    calls=[]
    def query_once(query,request_id):
        calls.append(request_id)
        started.set()
        assert release.wait(3)
        return dict(requestId=request_id,selectionToken='same-session',verifiedAt='same-validation')
    service._overview=query_once
    query=selection_query([('runKey','a'*64),('duration','60')])
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first=pool.submit(service.overview,query,'first')
            assert started.wait(1)
            second=pool.submit(service.overview,query,'second')
            assert waiting.wait(1)
            release.set()
            a,b=first.result(),second.result()
            assert calls==['first']
            assert a['requestId']=='first' and b['requestId']=='second'
            assert a['selectionToken']==b['selectionToken']
            assert not service.inflight
    finally:
        release.set()
        service.close()
