"""Worker safety tests using explicit Kafka and persistence failures."""
from types import SimpleNamespace
import threading
import subprocess
import sys
import pytest
from de.kafka_raw.v1_consumer import V1RawKafkaConsumer
from de.kafka_raw.v1_ledger_store import V1LedgerStore, IntegrityFault
from de.kafka_raw.v1_models import V1Record
from de.kafka_raw.v1_validator import V1RawValidator

class Repo:
    def __init__(self):
        self.rows={}
        self.partial=False
        self.lose_response=False
    def reconcile(self,records):
        return [r for r in records if r.row["raw_ingestion_id"] in self.rows]
    def insert(self,records):
        for r in (records[:1] if self.partial else records):
            self.rows[r.row["raw_ingestion_id"]]=r
        if self.lose_response: raise OSError("lost response")
    def has_ingestion_evidence(self,topic):
        return bool(self.rows)
    def evidence(self,ids):
        return {rid:[dict(physical_record_hash=self.rows[rid].row['physical_record_hash'],
                         destination=self.rows[rid].destination)] if rid in self.rows else [] for rid in ids}

class Broker:
    def __init__(self):
        self.commits=[]
        self.fail=False
    def commit(self,offsets,asynchronous):
        if self.fail: raise OSError("commit failed")
        self.commits.extend(offsets)
        return [SimpleNamespace(error=None) for _ in offsets]

def worker(tmp_path, offsets):
    w=object.__new__(V1RawKafkaConsumer)
    w.repo=Repo()
    w.ledger=V1LedgerStore(str(tmp_path/"ledger.sqlite"))
    w.consumer=Broker()
    w.assigned={("test",0)}
    w.pending=[V1RawValidator().classify(V1Record("test",0,o,b"k",b"{}",topic_identity="uuid")) for o in offsets]
    w.counts=dict(retries=0,persisted=0)
    w.running=True
    w._retry_stop=threading.Event()
    w.state="PROCESSING"
    return w

def test_valid_broker_offset_gaps_progress(tmp_path):
    w=worker(tmp_path,[0,3,9])
    w.flush()
    assert w.consumer.commits[0].offset==10
    assert not w.pending

def test_partial_insert_blocks_unresolved_delivery(tmp_path):
    w=worker(tmp_path,[0,3,9])
    w.repo.partial=True
    with pytest.raises(RuntimeError): w.flush()
    assert w.consumer.commits[0].offset==1
    assert [r.row["offset"] for r in w.pending]==[3,9]
    w.repo.partial=False
    w.flush()
    assert w.consumer.commits[-1].offset==10

def test_lost_response_reconciles(tmp_path):
    w=worker(tmp_path,[4,8])
    w.repo.lose_response=True
    w.flush()
    assert w.consumer.commits[-1].offset==9

def test_commit_failure_preserves_confirmed_rows(tmp_path):
    w=worker(tmp_path,[0])
    w.consumer.fail=True
    with pytest.raises(OSError): w.flush()
    assert w.ledger.get("test",0,0)["state"]=="COMMIT_ELIGIBLE"
    assert len(w.pending)==1
    w.consumer.fail=False
    w.flush()
    assert w.consumer.commits[-1].offset==1

def test_lost_ownership_forbids_commit(tmp_path):
    w=worker(tmp_path,[0])
    w.assigned.clear()
    with pytest.raises(RuntimeError): w.flush()
    assert not w.consumer.commits

def assignment_broker(committed, low=0, high=20):
    return SimpleNamespace(get_watermark_offsets=lambda *a,**k:(low,high),
        committed=lambda *a,**k:[SimpleNamespace(offset=committed)],
        assign=lambda p:None)


@pytest.mark.parametrize("failures", [1, 4])
def test_metadata_retry_never_commits_or_records_integrity_fault(tmp_path, monkeypatch, failures):
    from confluent_kafka import KafkaError, KafkaException
    from de.kafka_raw.v1_consumer import AssignmentUnavailable
    monkeypatch.setattr("de.kafka_raw.v1_consumer.time.sleep", lambda _: None)
    w=worker(tmp_path,[])
    w.identity="uuid"
    broker=assignment_broker(-1)
    calls=[]
    def watermarks(*args,**kwargs):
        calls.append(1)
        if len(calls)<=failures:
            raise KafkaException(KafkaError(KafkaError._UNKNOWN_PARTITION))
        return 0,20
    broker.get_watermark_offsets=watermarks
    tp=SimpleNamespace(topic="test", partition=0)
    if failures==1:
        w.on_assign(broker,[tp])
        assert w.state=="READY" and len(calls)==2
    else:
        with pytest.raises(AssignmentUnavailable):
            w.on_assign(broker,[tp])
        assert len(calls)==4 and not w.assigned
        assert not w.ledger.db.execute("SELECT * FROM partition_progress").fetchall()
    assert not w.consumer.commits


def test_existing_fault_does_not_multiply_on_restart(tmp_path):
    w=worker(tmp_path,[])
    w.repo.verify_tables=lambda:True
    w.consumer.close=lambda:None
    w.ledger.db.execute("INSERT INTO integrity_faults VALUES('partition-fault','original','now')")
    w.run()
    assert w.state=="FAULTED"
    assert [r[0] for r in w.ledger.db.execute("SELECT detail FROM integrity_faults")]==["original"]

def test_broker_commit_success_before_ledger_ack_recovers(tmp_path):
    w=worker(tmp_path,[0,3])
    w.identity="uuid"
    w.ledger.db.execute("INSERT INTO partition_progress VALUES('test',0,'uuid',0,0)")
    original=w.ledger.transition
    def crash(ids,state,error=None):
        if state=="COMMITTED": raise OSError("crash after Kafka ack")
        original(ids,state,error)
    w.ledger.transition=crash
    with pytest.raises(OSError): w.flush()
    assert w.consumer.commits[-1].offset==4
    assert w.ledger.get("test",0,0)["state"]=="COMMIT_ELIGIBLE"
    w.ledger.transition=original
    w.repo.evidence=lambda ids:{rid:[dict(physical_record_hash=w.repo.rows[rid].row["physical_record_hash"],
        destination=w.repo.rows[rid].destination)] for rid in ids}
    w.on_assign(assignment_broker(4),[SimpleNamespace(topic="test",partition=0)])
    assert w.ledger.get("test",0,0)["state"]=="COMMITTED"
    assert w.ledger.get("test",0,3)["state"]=="COMMITTED"


@pytest.mark.parametrize('damage', ['none', 'missing', 'changed'])
def test_restart_verifies_committed_history_without_rewriting_it(tmp_path, damage):
    w=worker(tmp_path,[0,3])
    w.identity='uuid'
    w.ledger.initialize_partitions('uuid',[('test',0,0)])
    w.flush()
    before=[tuple(r) for r in w.ledger.db.execute('SELECT * FROM deliveries ORDER BY offset_value')]
    commits=list(w.consumer.commits)
    evidence=w.repo.evidence
    checked=[]
    def verify(ids):
        checked.extend(ids)
        result=evidence(ids)
        if damage=='missing': result[ids[0]]=[]
        if damage=='changed': result[ids[0]][0]['physical_record_hash']='corrupt'
        return result
    w.repo.evidence=verify
    def unexpected_transition(*_args,**_kwargs):
        pytest.fail('Already committed history must not be rewritten during restart')
    w.ledger.transition=unexpected_transition
    try:
        if damage=='none':
            w.on_assign(assignment_broker(4),[SimpleNamespace(topic='test',partition=0)])
            assert w.state=='READY' and w.assigned=={('test',0)}
        else:
            with pytest.raises(IntegrityFault,match='BROKER_COMMITTED_UNRECONCILED'):
                w.on_assign(assignment_broker(4),[SimpleNamespace(topic='test',partition=0)])
            assert not w.assigned
        assert len(checked)==2
        assert w.consumer.commits==commits
        assert [tuple(r) for r in w.ledger.db.execute('SELECT * FROM deliveries ORDER BY offset_value')]==before
    finally:
        w.ledger.close()


def test_health_counts_use_confirmed_index_and_exclude_unconfirmed_rows(tmp_path):
    w=worker(tmp_path,[0,3])
    try:
        w.flush()
        extra=V1RawValidator().classify(V1Record('test',0,9,b'k',b'{}',topic_identity='uuid'))
        w.ledger.receive_batch([extra],'unconfirmed')
        query='SELECT destination,count(*) FROM deliveries WHERE confirmed_hash IS NOT NULL GROUP BY destination'
        expected=w.ledger.db.execute(query).fetchall()
        assert [(r[0],r[1]) for r in expected]==[('QUARANTINE',2)]
        plan=' '.join(str(tuple(r)) for r in w.ledger.db.execute('EXPLAIN QUERY PLAN '+query))
        assert 'delivery_confirmed_destination' in plan
        full_scan=query.replace('FROM deliveries','FROM deliveries NOT INDEXED')
        assert [tuple(r) for r in expected]==[tuple(r) for r in w.ledger.db.execute(full_scan)]
    finally:
        w.ledger.close()

@pytest.mark.parametrize("committed,low,old_uuid",[(0,0,"changed"),(0,5,"uuid"),(21,0,"uuid")])
def test_startup_rejects_identity_retention_and_out_of_range(tmp_path,committed,low,old_uuid):
    w=worker(tmp_path,[])
    w.identity="uuid"
    w.ledger.db.execute("INSERT INTO partition_progress VALUES('test',0,?,0,0)",(old_uuid,))
    with pytest.raises(IntegrityFault):
        w.on_assign(assignment_broker(committed,low),[SimpleNamespace(topic="test",partition=0)])

def test_startup_refuses_broker_history_without_ledger(tmp_path):
    w=worker(tmp_path,[])
    w.identity="uuid"
    with pytest.raises(IntegrityFault):
        w.on_assign(assignment_broker(5),[SimpleNamespace(topic="test",partition=0)])

def test_revoke_and_lost_clear_ownership(tmp_path):
    w=worker(tmp_path,[0])
    w.on_revoke(w.consumer,[SimpleNamespace(topic="test",partition=0)])
    assert not w.assigned and not w.pending
    w.assigned.add(("test",0))
    w.on_lost(w.consumer,[SimpleNamespace(topic="test",partition=0)])
    assert not w.assigned


@pytest.mark.parametrize('low,high',[(0,20),(3,20),(0,0),(17,17)])
def test_first_initialization_records_actual_boundary_without_commit(tmp_path,low,high):
    w=worker(tmp_path,[])
    w.identity='uuid'
    broker=assignment_broker(-1001,low,high)
    assigned=[]
    broker.assign=lambda rows: assigned.extend(rows)
    w.on_assign(broker,[SimpleNamespace(topic='test',partition=0)])
    assert assigned[0].offset==low
    assert not w.consumer.commits
    assert tuple(w.ledger.db.execute('SELECT committed_next_offset,safe_next_offset FROM partition_progress').fetchone())==(None,low)
    assert w.ledger.db.execute('SELECT initial_offset FROM initial_source_boundaries').fetchone()[0]==low
    # A restart before any event/commit uses the fixed boundary, including an empty topic.
    w.ledger.close()
    w.ledger=V1LedgerStore(str(tmp_path/'ledger.sqlite'))
    w.on_assign(broker,[SimpleNamespace(topic='test',partition=0)])
    assert assigned[-1].offset==low
    assert w.ledger.db.execute('SELECT committed_next_offset FROM partition_progress').fetchone()[0] is None
    w.ledger.close()


def test_multiple_partitions_initialize_atomically_and_keep_distinct_offsets(tmp_path):
    w=worker(tmp_path,[])
    w.identity='uuid'
    broker=SimpleNamespace(get_watermark_offsets=lambda tp,**k:([(3,10),(240,250),(374,400)][tp.partition]),
                           committed=lambda *a,**k:[SimpleNamespace(offset=-1001)],assign=lambda rows:None)
    w.on_assign(broker,[SimpleNamespace(topic='test',partition=p) for p in range(3)])
    assert [tuple(r) for r in w.ledger.db.execute('SELECT partition_id,initial_offset FROM initial_source_boundaries ORDER BY partition_id')]==[(0,3),(1,240),(2,374)]
    assert len(w.assigned)==3
    w.ledger.close()


def test_initialization_failure_rolls_back_every_partition(tmp_path):
    w=worker(tmp_path,[])
    w.identity='uuid'
    w.ledger.db.execute("CREATE TRIGGER fail_second BEFORE INSERT ON partition_progress WHEN NEW.partition_id=1 BEGIN SELECT RAISE(ABORT,'controlled crash'); END")
    parts=[SimpleNamespace(topic='test',partition=p) for p in range(2)]
    with pytest.raises(IntegrityFault,match='controlled crash'):
        w.on_assign(assignment_broker(-1001,3),parts)
    assert w.ledger.db.execute('SELECT count(*) FROM partition_progress').fetchone()[0]==0
    assert w.ledger.db.execute('SELECT count(*) FROM initial_source_boundaries').fetchone()[0]==0
    w.ledger.db.execute('DROP TRIGGER fail_second')
    w.on_assign(assignment_broker(-1001,3),parts)
    assert len(w.assigned)==2
    w.ledger.close()


def test_crash_after_initialization_before_broker_assign_reuses_boundary(tmp_path):
    w=worker(tmp_path,[])
    w.identity='uuid'
    broker=assignment_broker(-1001,3)
    broker.assign=lambda parts: (_ for _ in ()).throw(OSError('crash before assignment'))
    with pytest.raises(IntegrityFault,match='crash before assignment'):
        w.on_assign(broker,[SimpleNamespace(topic='test',partition=0)])
    assert not w.assigned
    w.on_assign(assignment_broker(-1001,3),[SimpleNamespace(topic='test',partition=0)])
    assert w.assigned=={('test',0)}
    w.ledger.close()


@pytest.mark.parametrize('committed',[0,3,8])
def test_fresh_ledger_refuses_any_existing_broker_commit(tmp_path,committed):
    w=worker(tmp_path,[])
    w.identity='uuid'
    with pytest.raises(IntegrityFault,match='no local confirmation'):
        w.on_assign(assignment_broker(committed),[SimpleNamespace(topic='test',partition=0)])
    assert not w.assigned
    w.ledger.close()


def test_fresh_ledger_refuses_existing_durable_storage(tmp_path):
    w=worker(tmp_path,[])
    w.identity='uuid'
    w.repo.has_ingestion_evidence=lambda topic: True
    with pytest.raises(IntegrityFault,match='storage has history'):
        w.on_assign(assignment_broker(-1001,3),[SimpleNamespace(topic='test',partition=0)])
    assert w.ledger.db.execute('SELECT count(*) FROM partition_progress').fetchone()[0]==0
    w.ledger.close()


def test_initialization_never_clears_durable_fault(tmp_path):
    w=worker(tmp_path,[])
    w.identity='uuid'
    w.ledger.db.execute("INSERT INTO integrity_faults VALUES('partition-fault','existing','now')")
    with pytest.raises(IntegrityFault,match='unresolved durable integrity fault'):
        w.on_assign(assignment_broker(-1001,3),[SimpleNamespace(topic='test',partition=0)])
    assert w.ledger.db.execute('SELECT count(*) FROM integrity_faults').fetchone()[0]==1
    w.ledger.close()


def test_retention_cannot_move_an_initialized_unprocessed_boundary(tmp_path):
    w=worker(tmp_path,[])
    w.identity='uuid'
    w.on_assign(assignment_broker(-1001,3),[SimpleNamespace(topic='test',partition=0)])
    with pytest.raises(IntegrityFault,match='RETENTION_GAP'):
        w.on_assign(assignment_broker(-1001,4),[SimpleNamespace(topic='test',partition=0)])
    assert w.ledger.db.execute('SELECT initial_offset FROM initial_source_boundaries').fetchone()[0]==3
    w.ledger.close()


def test_nonzero_initialization_persist_before_commit_and_restart(tmp_path):
    w=worker(tmp_path,[3,6])
    w.identity='uuid'
    w.on_assign(assignment_broker(-1001,3),[SimpleNamespace(topic='test',partition=0)])
    w.consumer.fail=True
    with pytest.raises(OSError):
        w.flush()
    w.repo.evidence=lambda ids:{rid:[dict(physical_record_hash=w.repo.rows[rid].row['physical_record_hash'],destination=w.repo.rows[rid].destination)] for rid in ids}
    w.on_assign(assignment_broker(-1001,3),[SimpleNamespace(topic='test',partition=0)])
    assert w.ledger.db.execute('SELECT safe_next_offset FROM partition_progress').fetchone()[0]==7
    assert w.ledger.db.execute('SELECT committed_next_offset FROM partition_progress').fetchone()[0] is None
    w.consumer.fail=False
    w.flush()
    w.on_assign(assignment_broker(7,3),[SimpleNamespace(topic='test',partition=0)])
    assert w.ledger.db.execute('SELECT initial_offset FROM initial_source_boundaries').fetchone()[0]==3
    assert all(r[0]=='COMMITTED' for r in w.ledger.db.execute('SELECT state FROM deliveries'))
    with pytest.raises(IntegrityFault,match='missing broker commit'):
        w.on_assign(assignment_broker(-1001,3),[SimpleNamespace(topic='test',partition=0)])
    w.ledger.close()


def test_initialized_topic_identity_and_missing_partition_progress_are_rejected(tmp_path):
    w=worker(tmp_path,[])
    w.identity='uuid'
    w.on_assign(assignment_broker(-1001,3),[SimpleNamespace(topic='test',partition=0)])
    w.identity='replacement-topic'
    with pytest.raises(IntegrityFault,match='topic UUID changed'):
        w.on_assign(assignment_broker(-1001,3),[SimpleNamespace(topic='test',partition=0)])
    w.identity='uuid'
    w.ledger.db.execute('DELETE FROM partition_progress')
    with pytest.raises(IntegrityFault,match='no local confirmation'):
        w.on_assign(assignment_broker(-1001,3),[SimpleNamespace(topic='test',partition=0)])
    w.ledger.close()


def test_process_crash_during_initialization_leaves_no_partial_boundary(tmp_path):
    path=tmp_path/'ledger.sqlite'
    script="""
import os,sys
from de.kafka_raw.v1_ledger_store import V1LedgerStore
ledger=V1LedgerStore(sys.argv[1])
def boundaries():
    yield ('test',0,3)
    os._exit(17)
ledger.initialize_partitions('uuid',boundaries())
"""
    assert subprocess.run([sys.executable,'-c',script,str(path)],timeout=10).returncode==17
    ledger=V1LedgerStore(str(path))
    assert ledger.db.execute('SELECT count(*) FROM initial_source_boundaries').fetchone()[0]==0
    assert ledger.db.execute('SELECT count(*) FROM partition_progress').fetchone()[0]==0
    ledger.initialize_partitions('uuid',[('test',0,3),('test',1,240)])
    assert ledger.db.execute('SELECT count(*) FROM initial_source_boundaries').fetchone()[0]==2
    ledger.close()


def test_recovery_rejects_broker_commit_regression(tmp_path):
    w=worker(tmp_path,[0,3])
    w.identity='uuid'
    w.ledger.initialize_partitions('uuid',[('test',0,0)])
    w.flush()
    with pytest.raises(IntegrityFault,match='regressed'):
        w.on_assign(assignment_broker(1),[SimpleNamespace(topic='test',partition=0)])
    w.ledger.close()

