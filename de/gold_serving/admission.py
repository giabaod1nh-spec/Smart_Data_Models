"""Bounded synchronous workers whose slots survive HTTP task cancellation."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import threading


class ServingBusy(RuntimeError):
    pass


class BoundedWorkers:
    def __init__(self, count=2):
        self.executor = ThreadPoolExecutor(max_workers=count, thread_name_prefix='gold-serving')
        self.slots = threading.BoundedSemaphore(count)
        self.lock = threading.Lock()
        self.closed = False
        self.active=set()

    async def run(self, function, *args, timeout):
        with self.lock:
            if self.closed or not self.slots.acquire(blocking=False):
                raise ServingBusy('Gold serving admission is full')
            try:
                future = self.executor.submit(function, *args)
                self.active.add(future)
            except BaseException:
                self.slots.release()
                raise
        # Release on actual worker completion, never on cancellation/HTTP timeout.
        def finished(done):
            with self.lock:
                self.active.discard(done)
            self.slots.release()
        future.add_done_callback(finished)
        wrapped = asyncio.wrap_future(future)
        # Retrieve late exceptions even if the HTTP caller has gone away.
        wrapped.add_done_callback(lambda f: f.exception() if not f.cancelled() else None)
        return await asyncio.wait_for(asyncio.shield(wrapped), timeout=timeout)

    def close(self):
        with self.lock:
            self.closed = True
        self.executor.shutdown(wait=False, cancel_futures=False)

    def pending(self):
        with self.lock:
            return len(self.active)
