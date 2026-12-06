"""Lightweight runtime liveness heartbeat worker for active V1 simulation runs."""
from __future__ import annotations

import logging
import threading
import time
from typing import Optional

from runtime.active_run_registry import ActiveRunRegistry

log = logging.getLogger(__name__)


class RunHeartbeatWorker:
    """Periodically updates `heartbeat_at` for an owned RUNNING simulation.

    Never touches TraCI APIs and is decoupled from observation publication or
    Kafka/Outbox backpressure.
    """

    def __init__(
        self,
        registry: ActiveRunRegistry,
        run_id: str,
        *,
        runtime_owner_id: str,
        generation: int,
        interval_sec: float = 5.0,
    ) -> None:
        if interval_sec <= 0:
            raise ValueError("heartbeat interval_sec must be positive")
        self._registry = registry
        self._run_id = run_id
        self._owner_id = runtime_owner_id
        self._generation = int(generation)
        self._interval_sec = float(interval_sec)
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._closed = False
        self._thread: Optional[threading.Thread] = None
        self.beat_count = 0
        self.consecutive_failures = 0
        self.last_beat_wall: Optional[float] = None
        self.ownership_lost = False

    @property
    def alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self) -> None:
        if self._thread is not None:
            return
        self._closed = False
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run,
            name=f"run-heartbeat-{self._generation}",
            daemon=True,
        )
        self._thread.start()
        log.info(
            "Heartbeat worker started run=%s generation=%s owner=%s interval=%.2fs",
            self._run_id,
            self._generation,
            self._owner_id,
            self._interval_sec,
        )

    def _beat_once(self) -> bool:
        with self._lock:
            if self._closed:
                return False
            ok = self._registry.heartbeat(
                self._run_id,
                runtime_owner_id=self._owner_id,
                generation=self._generation,
            )
            if ok:
                self.beat_count += 1
                self.consecutive_failures = 0
                self.last_beat_wall = time.monotonic()
                return True
            self.ownership_lost = True
            return False

    def _run(self) -> None:
        while not self._stop.wait(self._interval_sec):
            if self._closed:
                break
            try:
                ok = self._beat_once()
                if not ok:
                    if not self._closed:
                        log.warning(
                            "Heartbeat worker stopping: ownership lost or run no longer RUNNING "
                            "run=%s generation=%s owner=%s",
                            self._run_id,
                            self._generation,
                            self._owner_id,
                        )
                    break
            except Exception as exc:
                self.consecutive_failures += 1
                log.warning(
                    "Heartbeat update failed run=%s generation=%s failures=%d: %s",
                    self._run_id,
                    self._generation,
                    self.consecutive_failures,
                    exc,
                )

    def stop(self, timeout: float = 2.0) -> None:
        with self._lock:
            self._closed = True
            self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=timeout)
        if self._thread is not None:
            log.info(
                "Heartbeat worker stopped run=%s generation=%s beats=%d",
                self._run_id,
                self._generation,
                self.beat_count,
            )
            self._thread = None
