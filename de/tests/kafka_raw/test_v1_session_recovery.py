"""A transient session failure rejoins from durable authority without offset resets."""
from concurrent.futures import Future
from types import SimpleNamespace
import time

import pytest
from confluent_kafka import KafkaError, KafkaException

from de.tests.kafka_raw.test_v1_consumer_recovery import Broker, worker
from de.kafka_raw.v1_consumer import _read_position
from de.kafka_raw.v1_ledger_store import IntegrityFault
from de.kafka_raw.v1_validator import V1RawValidator


class SessionBroker(Broker):
    def __init__(self, w, *, unavailable=False, replay=None, close_failure=False):
        super().__init__()
        self.w = w
        self.unavailable = unavailable
        self.replay = replay
        self.close_failure = close_failure
        self.watermark_calls = 0
        self.closed = False
        self.joined = False
        self.assignments = []

    def subscribe(self, topics, **callbacks):
        self.callbacks = callbacks

    def get_watermark_offsets(self, tp, **kwargs):
        self.watermark_calls += 1
        if self.unavailable:
            raise KafkaException(KafkaError(KafkaError._TIMED_OUT))
        return 0, 20

    def committed(self, partitions, **kwargs):
        return [SimpleNamespace(offset=4)]

    def assign(self, partitions):
        self.assignments.extend(p.offset for p in partitions)

    def poll(self, timeout):
        if not self.joined:
            self.joined = True
            self.callbacks['on_assign'](self, [SimpleNamespace(topic='test', partition=0)])
            if self.replay is not None:
                return self.replay
        self.w.request_shutdown()
        return None

    def close(self):
        if self.close_failure:
            raise OSError('close unavailable')
        if hasattr(self, 'callbacks'):
            self.callbacks['on_revoke'](self, [SimpleNamespace(topic='test', partition=0)])
        self.closed = True


def configure(tmp_path, monkeypatch, *, metadata_failures=0, unavailable=False,
              replay=None, close_failure=False):
    w = worker(tmp_path, [0, 3])
    w.identity = 'uuid'
    w.ledger.initialize_partitions('uuid', [('test', 0, 0)])
    w.flush()
    before = [tuple(row) for row in w.ledger.db.execute('SELECT * FROM deliveries ORDER BY offset_value')]
    w.settings = SimpleNamespace(bootstrap_servers='unused', topic='test',
                                 batch_size=500, max_buffered_bytes=1024*1024, flush_ms=500)
    w.assigned.clear()
    w.validator = V1RawValidator()
    w.repo.verify_tables = lambda: True
    w.last_sample = 0
    w.last_identity_check = 0
    w.last_flush = time.monotonic()
    w.last_persistence = None
    w.last_commit = None
    w.offset_snapshot = []
    w.failure_reason = None
    w.counts['received'] = 0
    w.broker_ok = False
    sessions = [SessionBroker(w, unavailable=unavailable, close_failure=close_failure)]
    w.consumer = sessions[0]

    def new_consumer():
        broker = SessionBroker(w, replay=replay)
        sessions.append(broker)
        return broker

    w._new_consumer = new_consumer
    metadata_calls = []

    def describe(*args, **kwargs):
        metadata_calls.append(1)
        f = Future()
        if len(metadata_calls) <= metadata_failures:
            f.set_exception(KafkaException(KafkaError(KafkaError._TIMED_OUT)))
        else:
            f.set_result(SimpleNamespace(topic_id='uuid'))
        return {'test': f}

    monkeypatch.setattr('de.kafka_raw.v1_consumer.AdminClient', lambda _: SimpleNamespace(describe_topics=describe))
    monkeypatch.setattr('de.kafka_raw.v1_consumer.time.sleep', lambda _: None)
    waits = []

    def wait(delay):
        waits.append(delay)
        assert w.state == 'RETRYING' and not w.assigned and not w.broker_ok
        assert not w.ledger.db.execute('SELECT * FROM integrity_faults').fetchall()
        return False

    w._retry_stop = SimpleNamespace(wait=wait, set=lambda: None)
    return w, before, sessions, metadata_calls, waits


def assert_history(w, before):
    assert [tuple(row) for row in w.ledger.db.execute(
        'SELECT * FROM deliveries WHERE offset_value<4 ORDER BY offset_value')] == before
    assert w.ledger.db.execute('SELECT initial_offset FROM initial_source_boundaries').fetchone()[0] == 0
    assert not w.ledger.db.execute('SELECT * FROM integrity_faults').fetchall()


def test_startup_recovers_after_more_than_ten_timeouts_without_rewriting_history(tmp_path, monkeypatch):
    w, before, sessions, calls, waits = configure(tmp_path, monkeypatch, metadata_failures=12)
    try:
        w.run()
        assert len(calls) == 13 and len(sessions) == 13
        assert waits == [1, 2, 4, 8, 16] + [30]*7
        assert all(s.closed and not s.commits for s in sessions)
        assert sessions[-1].assignments == [4]
        assert w.state == 'STOPPED' and w.failure_reason is None
        assert w.counts['retries'] == 12
        assert_history(w, before)
    finally:
        w.ledger.close()


def test_exhausted_assignment_lookup_rejoins_and_verifies_saved_commit(tmp_path, monkeypatch):
    w, before, sessions, calls, waits = configure(tmp_path, monkeypatch, unavailable=True)
    try:
        w.run()
        assert len(sessions) == 2 and len(calls) == 2 and waits == [1]
        assert sessions[0].watermark_calls == 4 and not sessions[0].assignments
        assert sessions[1].assignments == [4]
        assert all(s.closed and not s.commits for s in sessions)
        assert_history(w, before)
    finally:
        w.ledger.close()


def test_uncommitted_memory_is_replayed_and_persisted_before_next_commit(tmp_path, monkeypatch):
    msg = SimpleNamespace(error=lambda: None, topic=lambda: 'test', partition=lambda: 0,
        offset=lambda: 4, key=lambda: b'k', value=lambda: b'{}', headers=lambda: [], timestamp=lambda: (0, -1))
    w, before, sessions, _, _ = configure(tmp_path, monkeypatch, metadata_failures=1, replay=msg)
    from de.kafka_raw.v1_models import V1Record
    pending = w.validator.classify(V1Record('test', 0, 4, b'k', b'{}', topic_identity='uuid'))
    w.pending.append(pending)
    # A failed acknowledgement can also leave a durable unconfirmed record.
    w.ledger.receive_batch([pending], 'before-reconnect')
    original = w.ledger.transition

    def transition(ids, state, error=None):
        if state == 'COMMITTED':
            assert pending.row['raw_ingestion_id'] in w.repo.rows
            assert sessions[-1].commits[-1].offset == 5
        return original(ids, state, error)

    w.ledger.transition = transition
    try:
        w.run()
        assert not sessions[0].commits
        assert [p.offset for p in sessions[1].commits] == [5]
        assert w.ledger.get('test', 0, 4)['state'] == 'COMMITTED'
        assert not w.pending
        assert_history(w, before)
    finally:
        w.ledger.close()


def test_shutdown_interrupts_backoff_without_rejoining_or_committing(tmp_path, monkeypatch):
    w, before, sessions, calls, _ = configure(tmp_path, monkeypatch, metadata_failures=1)
    def wait(delay):
        w.request_shutdown()
        return True
    w._retry_stop.wait = wait
    try:
        w.run()
        assert len(calls) == len(sessions) == 1
        assert w.state == 'STOPPED' and not sessions[0].commits
        assert_history(w, before)
    finally:
        w.ledger.close()


def test_durable_integrity_fault_stays_stopped_without_retry_or_deletion(tmp_path, monkeypatch):
    w, _, sessions, calls, waits = configure(tmp_path, monkeypatch)
    w.ledger.db.execute("INSERT INTO integrity_faults VALUES('partition-fault','existing','now')")
    try:
        w.run()
        assert w.state == 'FAULTED' and not calls and not waits and len(sessions) == 1
        assert [r[0] for r in w.ledger.db.execute('SELECT detail FROM integrity_faults')] == ['existing']
    finally:
        w.ledger.close()


def test_close_failure_prevents_a_second_consumer_owner(tmp_path, monkeypatch):
    w, before, sessions, _, waits = configure(tmp_path, monkeypatch, metadata_failures=1, close_failure=True)
    try:
        w.run()
        assert w.state == 'FAULTED' and len(sessions) == 1 and not waits
        assert 'consumer close failed' in w.failure_reason
        assert_history(w, before)
    finally:
        w.ledger.close()


@pytest.mark.parametrize("failure", ["poll", "commit", "partition"])
def test_live_failure_rejoins_from_verified_offset(tmp_path, monkeypatch, failure):
    msg = SimpleNamespace(error=lambda: None, topic=lambda: 'test', partition=lambda: 0,
        offset=lambda: 4, key=lambda: b'k', value=lambda: b'{}', headers=lambda: [], timestamp=lambda: (0, -1))
    w, before, sessions, _, waits = configure(tmp_path, monkeypatch, replay=msg)
    first = sessions[0]
    w.settings.batch_size = 1
    error = KafkaError(KafkaError.ILLEGAL_GENERATION)
    first.replay = SimpleNamespace(error=lambda: error) if failure == 'poll' else msg

    def fail_commit(**kwargs):
        if failure == 'partition':
            return [SimpleNamespace(error=error)]
        raise KafkaException(KafkaError(KafkaError._TRANSPORT))

    first.commit = fail_commit
    try:
        w.run()
        assert waits == [1] and first.closed and len(sessions) == 2
        assert sessions[1].assignments == [4]
        assert [p.offset for p in sessions[1].commits] == [5]
        assert w.ledger.get('test', 0, 4)['state'] == 'COMMITTED'
        assert len(w.repo.rows) == 3
        assert_history(w, before)
    finally:
        w.ledger.close()


def test_idle_and_stuck_fetch_are_distinct(tmp_path, monkeypatch):
    from de.kafka_raw.v1_consumer import AssignmentUnavailable
    w, before, sessions, _, _ = configure(tmp_path, monkeypatch)
    w.assigned.add(('test', 0))
    clock = [0]
    monkeypatch.setattr(time, 'monotonic', lambda: clock[0])
    w.consumer.position = lambda _: [SimpleNamespace(offset=20)]
    stalled = {}
    try:
        w._check_fetch_progress(stalled)
        clock[0] += 500
        w._check_fetch_progress(stalled)
        assert not stalled
        w.consumer.position = lambda _: [SimpleNamespace(offset=-1001)]
        w._check_fetch_progress(stalled)
        clock[0] += 91
        with pytest.raises(AssignmentUnavailable):
            w._check_fetch_progress(stalled)
        assert_history(w, before)
    finally:
        w.ledger.close()


def test_watchdog_only_trips_during_blocked_call(tmp_path, monkeypatch):
    w, _, _, _, _ = configure(tmp_path, monkeypatch)
    clock = [0]
    monkeypatch.setattr(time, 'monotonic', lambda: clock[0])
    try:
        with w._kafka_call("commit"):
            assert not w.stalled_call()
            clock[0] += 91
            assert w.stalled_call() == "commit"
        assert not w.stalled_call()
    finally:
        w.ledger.close()


def test_nonretryable_assignment_error_is_not_reclassified_as_transient():
    calls = []
    def watermarks(*args, **kwargs):
        calls.append(1)
        raise KafkaException(KafkaError(KafkaError.TOPIC_AUTHORIZATION_FAILED))
    with pytest.raises(KafkaException):
        _read_position(SimpleNamespace(get_watermark_offsets=watermarks), SimpleNamespace())
    assert len(calls) == 1
