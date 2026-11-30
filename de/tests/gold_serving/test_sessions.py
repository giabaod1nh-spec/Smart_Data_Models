import asyncio
import threading

import pytest

from de.gold_serving.sessions import InvalidCursor, SelectionExpired, Sessions, Tokens
from de.gold_serving.admission import BoundedWorkers, ServingBusy


def test_tokens_are_authenticated_and_scope_bound():
    tokens = Tokens('k' * 32)
    store = Sessions(tokens)
    token = store.put({'value': None}, scope='runA', fingerprint='f' * 64)
    assert store.get(token, scope='runA')[1] == {'value': None}
    with pytest.raises(InvalidCursor):
        store.get(token, scope='runB')
    with pytest.raises(InvalidCursor):
        tokens.verify(token[:-5] + '12345')
    cursor = store.page_token(token, 12)
    assert store.get(cursor, kind='page')[0]['offset'] == 12
    with pytest.raises(InvalidCursor):
        store.get(cursor)


def test_expiry_eviction_restart():
    now = [0]
    tokens = Tokens('k' * 32)
    store = Sessions(tokens, clock=lambda: now[0])
    token = store.put({}, scope='a', fingerprint='f')
    now[0] = 60
    with pytest.raises(SelectionExpired):
        store.get(token)
    token = store.put({}, scope='a', fingerprint='f')
    for _ in range(2):
        store.put({}, scope='a', fingerprint='f')
    with pytest.raises(SelectionExpired):
        store.get(token)
    with pytest.raises(SelectionExpired):
        Sessions(tokens).get(token)


def test_publication_token_is_stable_and_selection_specific():
    tokens = Tokens('k' * 32)
    assert tokens.fingerprint_token('a', 'f') == tokens.fingerprint_token('a', 'f')
    assert tokens.fingerprint_token('a', 'f') != tokens.fingerprint_token('a', 'g')


def test_detail_cursor_is_bound_to_intersection():
    store=Sessions(Tokens('k'*32))
    handle=store.put({},scope='a',fingerprint='f')
    cursor=store.page_token(handle,12,intersection='A')
    fields,_=store.get(cursor,kind='detail')
    assert fields['intersection']=='A'
    with pytest.raises(InvalidCursor):
        store.get(cursor,kind='page')


@pytest.mark.asyncio
async def test_cancelled_request_keeps_slot_until_io_finishes():
    workers = BoundedWorkers(1)
    started, finish = threading.Event(), threading.Event()
    def blocking():
        started.set()
        finish.wait(3)
        return 'done'
    task = asyncio.create_task(workers.run(blocking, timeout=1))
    try:
        for _ in range(100):
            if started.is_set():
                break
            await asyncio.sleep(0.005)
        assert started.is_set()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        with pytest.raises(ServingBusy):
            await workers.run(lambda: None, timeout=1)
        finish.set()
        for _ in range(100):
            try:
                assert await workers.run(lambda: 'recovered', timeout=1) == 'recovered'
                break
            except ServingBusy:
                await asyncio.sleep(0.005)
        else:
            pytest.fail('Worker slot never recovered')
    finally:
        finish.set()
        workers.close()


@pytest.mark.asyncio
async def test_timed_out_request_retains_slot_until_worker_finishes():
    workers=BoundedWorkers(1)
    started,finish=threading.Event(),threading.Event()
    def blocking():
        started.set()
        assert finish.wait(3)
        raise TimeoutError('late worker error is consumed')
    task=asyncio.create_task(workers.run(blocking,timeout=0.1))
    try:
        for _ in range(100):
            if started.is_set(): break
            await asyncio.sleep(0.005)
        assert started.is_set()
        with pytest.raises(TimeoutError): await task
        assert workers.pending()==1
        with pytest.raises(ServingBusy): await workers.run(lambda:None,timeout=1)
        finish.set()
        for _ in range(100):
            if not workers.pending(): break
            await asyncio.sleep(0.005)
        assert workers.pending()==0
        assert await workers.run(lambda:'recovered',timeout=1)=='recovered'
    finally:
        finish.set()
        workers.close()
