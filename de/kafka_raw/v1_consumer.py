"""Single-owner V1 worker. Kafka commits follow confirmed transport persistence."""
import logging
from contextlib import contextmanager
import threading
import time
import uuid
from collections import defaultdict
from confluent_kafka import Consumer, TopicPartition, TopicCollection, KafkaException, KafkaError
from confluent_kafka.admin import AdminClient
from de.kafka_raw.v1_models import V1Record
from de.kafka_raw.v1_validator import V1RawValidator
from de.kafka_raw.v1_ledger_store import IntegrityFault

log=logging.getLogger(__name__)

class AssignmentUnavailable(RuntimeError):
    """Rejoin through durable assignment verification after transient metadata loss."""


def _retryable_kafka(exc):
    if isinstance(exc, AssignmentUnavailable):
        return True
    if not isinstance(exc, KafkaException) or not exc.args:
        return False
    error = exc.args[0]
    return isinstance(error, KafkaError) and (error.retriable() or error.code() in (
        KafkaError._UNKNOWN_PARTITION, KafkaError._TIMED_OUT, KafkaError._TRANSPORT,
        KafkaError.UNKNOWN_TOPIC_OR_PART, KafkaError.REQUEST_TIMED_OUT,
        KafkaError._ALL_BROKERS_DOWN, KafkaError._WAIT_COORD, KafkaError._MAX_POLL_EXCEEDED,
        KafkaError._ASSIGNMENT_LOST, KafkaError._TIMED_OUT_QUEUE,
        KafkaError.ILLEGAL_GENERATION, KafkaError.UNKNOWN_MEMBER_ID,
        KafkaError.REBALANCE_IN_PROGRESS, KafkaError.NOT_COORDINATOR,
        KafkaError.COORDINATOR_NOT_AVAILABLE, KafkaError.COORDINATOR_LOAD_IN_PROGRESS,
    ))


def _read_position(consumer, tp):
    # Only retry read-only requests. Never repeat assign, persistence or commit.
    for attempt in range(4):
        try:
            low, high = consumer.get_watermark_offsets(tp, timeout=5, cached=False)
            result = consumer.committed([tp], timeout=5)[0]
            if getattr(result, "error", None) is not None:
                raise KafkaException(result.error)
            return low, high, result.offset
        except KafkaException as exc:
            if not _retryable_kafka(exc):
                raise
            if attempt == 3:
                raise AssignmentUnavailable(f"Kafka position unavailable for {tp}: {exc}") from exc
            log.warning("Retrying Kafka position for %s (%s/3): %s", tp, attempt + 1, exc)
            time.sleep(0.5 * 2**attempt)


class V1RawKafkaConsumer:
    def __init__(self, settings, repo, ledger):
        self.settings,self.repo,self.ledger=settings,repo,ledger
        self.validator=V1RawValidator()
        self.pending=[]
        self.assigned=set()
        self.state="STARTING"
        self.failure_reason=None
        self.running=True
        self._retry_stop=threading.Event()
        self.last_flush=time.monotonic()
        self.identity=None
        self.offset_snapshot=[]
        self.last_sample=0.0
        self.last_identity_check=0.0
        self.broker_ok=False
        self.counts=dict(received=0,persisted=0,retries=0)
        self.last_persistence=None
        self.last_commit=None
        self.consumer=self._new_consumer()

    # librdkafka synchronous commit/close have no Python timeout argument.
    # Track only these calls, never idle time or ClickHouse reconciliation.
    _blocking_call = None

    @contextmanager
    def _kafka_call(self, name):
        self._blocking_call = (name, time.monotonic())
        try:
            yield
        finally:
            self._blocking_call = None

    def stalled_call(self):
        call = self._blocking_call
        if call and time.monotonic() - call[1] >= 90 and call is self._blocking_call:
            return call[0]
        return None

    def _new_consumer(self):
        return Consumer({"bootstrap.servers":self.settings.bootstrap_servers,
            "group.id":self.settings.group_id,"group.instance.id":"v1-raw-local-single-owner",
            "enable.auto.commit":False,"enable.auto.offset.store":False,
            "auto.offset.reset":"error","isolation.level":"read_committed",
            "partition.assignment.strategy":"range","session.timeout.ms":45000,
            "queued.max.messages.kbytes":32768,
            "max.poll.interval.ms":300000})

    def start(self):
        if not self.repo.verify_tables():
            raise IntegrityFault("V1 migration schema is missing or incompatible")
        if self.ledger.db.execute("SELECT count(*) FROM integrity_faults").fetchone()[0]:
            raise IntegrityFault("unresolved durable integrity fault requires operator reconciliation")
        self.admin=AdminClient({"bootstrap.servers":self.settings.bootstrap_servers})
        # The session supervisor retries transient failures with interruptible
        # backoff, including an outage longer than the old ten-attempt startup.
        description=self.admin.describe_topics(TopicCollection([self.settings.topic]),
                                              request_timeout=5)[self.settings.topic].result()
        self.identity=str(description.topic_id)
        if not self.identity or self.identity=="AAAAAAAAAAAAAAAAAAAAAA":
            raise IntegrityFault("actual topic UUID unavailable; refuse identity-space reuse")
        self.consumer.subscribe([self.settings.topic],on_assign=self.on_assign,
                                on_revoke=self.on_revoke,on_lost=self.on_lost)
        self.broker_ok=True
        self.last_identity_check=time.monotonic()

    def on_assign(self, consumer, partitions):
        try:
            self._assign_verified(consumer,partitions)
        except (AssignmentUnavailable, KafkaException):
            self.assigned.clear()
            raise
        except Exception as exc:
            self.assigned.clear()
            raise IntegrityFault("startup assignment reconciliation failed: "+str(exc)) from exc

    def _assign_verified(self, consumer, partitions):
        self.state="ASSIGNING"
        if self.ledger.db.execute('SELECT 1 FROM integrity_faults LIMIT 1').fetchone():
            raise IntegrityFault('unresolved durable integrity fault requires operator reconciliation')
        positions=[]
        for tp in partitions:
            low,high,committed=_read_position(consumer,tp)
            old=self.ledger.db.execute("SELECT * FROM partition_progress WHERE topic=? AND partition_id=?",
                                      (tp.topic,tp.partition)).fetchone()
            if low<0 or high<low:
                raise IntegrityFault('invalid Kafka watermarks')
            positions.append((tp,low,high,committed,old))

        unused = not any(self.ledger.db.execute('SELECT 1 FROM '+table+' LIMIT 1').fetchone()
                         for table in ('deliveries','partition_progress','batches','initial_source_boundaries'))
        if positions and unused:
            if any(committed>=0 for _,_,_,committed,_ in positions):
                raise IntegrityFault('broker committed history has no local confirmation')
            for topic in {tp.topic for tp,_,_,_,_ in positions}:
                if self.repo.has_ingestion_evidence(topic):
                    raise IntegrityFault('durable Raw storage has history without a ledger')
            self.ledger.initialize_partitions(self.identity,
                [(tp.topic,tp.partition,low) for tp,low,_,_,_ in positions])
            for tp,low,_,_,_ in positions:
                tp.offset=low
            consumer.assign(partitions)
            self.assigned.update((tp.topic,tp.partition) for tp in partitions)
            self.state='READY'
            return

        verified=[]
        for tp,low,high,committed,old in positions:
            broker_commit=committed if committed>=0 else None
            if old is None:
                raise IntegrityFault('partition history has no local confirmation')
            if old and old["topic_identity"]!=self.identity:
                raise IntegrityFault("topic UUID changed")
            initial=self.ledger.db.execute(
                'SELECT * FROM initial_source_boundaries WHERE topic=? AND partition_id=?',
                (tp.topic,tp.partition)).fetchone()
            if initial and initial['topic_identity']!=self.identity:
                raise IntegrityFault('initial source topic UUID changed')
            if committed<0:
                # Only a never-committed initialized partition may replay its fixed
                # initial range. Losing a real broker commit remains an integrity fault.
                if initial and old['committed_next_offset'] is None:
                    committed=initial['initial_offset']
                elif not initial and old['committed_next_offset'] in (None,0) and low==0:
                    committed=0  # Compatibility with pre-boundary ledgers.
                else:
                    raise IntegrityFault("missing broker commit or expired history")
            if committed<low or committed>high:
                raise IntegrityFault("RETENTION_GAP or out-of-range committed offset")
            if initial and committed<initial['initial_offset']:
                raise IntegrityFault('broker commit precedes initial source boundary')
            if old['committed_next_offset'] is not None and committed<old['committed_next_offset']:
                raise IntegrityFault('broker commit regressed behind durable committed progress')
            if old:
                rows=self.ledger.db.execute("""SELECT raw_ingestion_id,physical_record_hash,destination,state FROM deliveries
WHERE topic=? AND partition_id=? AND offset_value<?""",(tp.topic,tp.partition,committed)).fetchall()
                if committed>(initial['initial_offset'] if initial else 0) and not rows:
                    raise IntegrityFault('broker committed history has no local delivery evidence')
                # Reconciliation compares transport evidence, independent of consumed_at representation.
                found=self.repo.evidence([r["raw_ingestion_id"] for r in rows])
                for r in rows:
                    matches=found[r["raw_ingestion_id"]]
                    if not matches or any(x["physical_record_hash"]!=r["physical_record_hash"] or
                                          x["destination"]!=r["destination"] for x in matches):
                        raise IntegrityFault("BROKER_COMMITTED_UNRECONCILED")
                safe=old["safe_next_offset"]
                if safe is None or committed>safe:
                    raise IntegrityFault("broker commit ahead of persisted safe boundary")
                verified.append((tp,committed,rows,broker_commit))
        for tp,committed,rows,broker_commit in verified:
            # Every historical row was verified above. Already acknowledged
            # deliveries need no rewrite (or reread of their large row_json).
            # Only a lost local acknowledgement needs the durable transition.
            unacknowledged=[r['raw_ingestion_id'] for r in rows if r['state']!='COMMITTED']
            if unacknowledged:
                self.ledger.transition(unacknowledged,'COMMITTED')
            # Keep NULL until an actual broker commit has been observed. In
            # particular, an empty initialized topic can restart without a commit.
            self.ledger.db.execute('UPDATE partition_progress SET committed_next_offset=? WHERE topic=? AND partition_id=?',
                                  (broker_commit,tp.topic,tp.partition))
            tp.offset=committed
        consumer.assign(partitions)
        self.assigned.update((tp.topic,tp.partition) for tp in partitions)
        self.state="READY"
        self.failure_reason=None

    def on_revoke(self,consumer,partitions):
        try:
            if self.state not in ("RETRYING", "FAULTED"):
                self.flush()
        finally:
            self.assigned.difference_update((p.topic,p.partition) for p in partitions)
            self.pending=[c for c in self.pending if (c.row["topic"],c.row["partition"]) in self.assigned]

    def on_lost(self,consumer,partitions):
        self.assigned.difference_update((p.topic,p.partition) for p in partitions)
        self.pending=[c for c in self.pending if (c.row["topic"],c.row["partition"]) in self.assigned]

    def flush(self):
        if not self.pending: return
        records=list(self.pending)
        ids=[r.row["raw_ingestion_id"] for r in records]
        self.ledger.receive_batch(records,uuid.uuid4().hex)
        self.ledger.transition(ids,"PERSISTENCE_ATTEMPTED")
        existing=self.repo.reconcile(records)
        known={r.row["raw_ingestion_id"] for r in existing}
        missing=[r for r in records if r.row["raw_ingestion_id"] not in known]
        try:
            self.repo.insert(missing)
        except Exception:
            self.counts["retries"]+=1
            log.exception("ambiguous V1 insert; reconciling")
        confirmed=self.repo.reconcile(records)
        good={r.row["raw_ingestion_id"] for r in confirmed}
        self.ledger.transition(list(good),"PERSISTENCE_CONFIRMED")
        self.last_persistence=time.time()
        # Iterate actual delivered order, not integers: Kafka may omit aborted/control offsets.
        by_partition=defaultdict(list)
        for r in records:
            by_partition[(r.row["topic"],r.row["partition"])].append(r)
        for key,rows in by_partition.items():
            prefix=[]
            for r in rows:
                if r.row["raw_ingestion_id"] not in good: break
                prefix.append(r)
            if not prefix or key not in self.assigned: continue
            next_offset=prefix[-1].row["offset"]+1
            prefix_ids=[r.row["raw_ingestion_id"] for r in prefix]
            self.ledger.transition(prefix_ids,"COMMIT_ELIGIBLE")
            self.ledger.db.execute("UPDATE partition_progress SET safe_next_offset=? WHERE topic=? AND partition_id=?",
                                  (next_offset,*key))
            with self._kafka_call("commit"):
                response=self.consumer.commit(offsets=[TopicPartition(*key,next_offset)],asynchronous=False)
            if not response:
                raise AssignmentUnavailable("Kafka commit returned no acknowledgement")
            for partition in response:
                if partition.error:
                    raise KafkaException(partition.error)
            self.ledger.transition(prefix_ids,"COMMITTED")
            self.last_commit=time.time()
            self.ledger.db.execute("UPDATE partition_progress SET committed_next_offset=? WHERE topic=? AND partition_id=?",
                                  (next_offset,*key))
            removed=set(prefix_ids)
            self.pending=[r for r in self.pending if r.row["raw_ingestion_id"] not in removed]
            self.counts["persisted"]+=len(prefix)
        if self.pending:
            raise RuntimeError("unresolved persistence")
        self.last_flush=time.monotonic()

    def _handle_msg(self, message):
        if message.error():
            raise KafkaException(message.error())
        if (message.topic(),message.partition()) not in self.assigned:
            raise IntegrityFault("record received without partition ownership")
        kind,stamp=message.timestamp()
        record=V1Record(message.topic(),message.partition(),message.offset(),
                        message.key(),message.value(),tuple(message.headers() or ()),
                        stamp if stamp>=0 else None,kind,self.identity)
        self.pending.append(self.validator.classify(record))
        self.counts["received"]+=1

    def _check_fetch_progress(self, stalled):
        # Cached watermarks can freeze along with a lost fetch session.
        # Probe the broker only on the periodic identity check. A quiet topic
        # without a backlog must never cause a reconnect.
        if self.pending or not self.assigned or self.state == "DEGRADED":
            stalled.clear()
            return
        now = time.monotonic()
        for key in list(stalled):
            if key not in self.assigned:
                del stalled[key]
        for key in self.assigned:
            tp = TopicPartition(*key)
            _, high = self.consumer.get_watermark_offsets(tp, timeout=5, cached=False)
            position = self.consumer.position([tp])[0].offset
            if position < 0:
                row = self.ledger.db.execute(
                    "SELECT COALESCE(committed_next_offset,safe_next_offset) FROM partition_progress "
                    "WHERE topic=? AND partition_id=?", key).fetchone()
                position = row[0] if row else None
            if position is None or high <= position:
                stalled.pop(key, None)
            elif key not in stalled or stalled[key][0] != position:
                stalled[key] = (position, now)
            elif now - stalled[key][1] >= 90:
                raise AssignmentUnavailable(f"Kafka fetch stalled on {key} at {position}, end={high}")

    def request_shutdown(self):
        self.running=False
        self._retry_stop.set()

    def run(self):
        attempts=0
        while self.running:
            self._retry_session=False
            self._run_session()
            if not self._retry_session or not self.running:
                break
            attempts+=1
            self.counts["retries"]+=1
            delay=min(30, 2**min(attempts-1, 5))
            log.warning("Retrying V1 Kafka session in %ss: %s", delay, self.failure_reason)
            if self._retry_stop.wait(delay) or not self.running:
                break
            # Closing the previous consumer revoked its ownership. Uncommitted
            # in-memory records are replayed from the broker's verified commit;
            # durable deliveries/obligations are reconciled by _assign_verified.
            self.pending.clear()
            self.offset_snapshot=[]
            self.last_sample=0.0
            try:
                self.consumer=self._new_consumer()
            except Exception as exc:
                self.state="FAULTED"
                self.failure_reason=str(exc)
                log.exception("Could not construct V1 Kafka consumer")
                break
        if not self.running and self.state != "FAULTED":
            self.state="STOPPED"

    def _run_session(self):
        try:
            self.start()
            stalled = {}
            unassigned_since = time.monotonic()
            while self.running:
                try:
                    if self.assigned:
                        unassigned_since = time.monotonic()
                    elif time.monotonic() - unassigned_since >= 90:
                        raise AssignmentUnavailable("Kafka group assignment timed out")
                    if time.monotonic()-self.last_identity_check>30:
                        self.broker_ok=False
                        topic=self.admin.describe_topics(TopicCollection([self.settings.topic]),request_timeout=5)[self.settings.topic].result()
                        if str(topic.topic_id)!=self.identity:
                            raise IntegrityFault("topic UUID changed during ingestion")
                        self._check_fetch_progress(stalled)
                        self.broker_ok=True
                        self.last_identity_check=time.monotonic()
                    if time.monotonic()-self.last_sample>5:
                        snapshot=[]
                        for key in self.assigned:
                            low,high=self.consumer.get_watermark_offsets(TopicPartition(*key),cached=True)
                            if high < 0:
                                low,high=self.consumer.get_watermark_offsets(TopicPartition(*key),timeout=5,cached=False)
                            progress=self.ledger.db.execute("SELECT committed_next_offset,safe_next_offset FROM partition_progress WHERE topic=? AND partition_id=?",key).fetchone()
                            committed=progress[0] if progress else None
                            snapshot.append(dict(topic=key[0],partition=key[1],log_start=low,log_end=high,committed_next_offset=committed,lag=None if committed is None or high<0 else high-committed))
                        self.offset_snapshot=snapshot
                        self.last_sample=time.monotonic()
                    if self.pending and (len(self.pending)>=self.settings.batch_size or
                        sum(len(c.row["value"])+len(c.row["key"]) for c in self.pending)>=self.settings.max_buffered_bytes or
                        (time.monotonic()-self.last_flush)*1000>=self.settings.flush_ms):
                        self.flush()
                    if self.state=="DEGRADED":
                        self.state="PROCESSING"
                        self.failure_reason=None
                        self.consumer.resume([TopicPartition(*p) for p in self.assigned])
                    message=self.consumer.poll(.2)
                    if message is None: continue
                    self._handle_msg(message)
                    stalled.pop((message.topic(), message.partition()), None)
                    self.state="PROCESSING"
                except (IntegrityFault, AssignmentUnavailable, KafkaException):
                    raise
                except Exception as exc:
                    self.state="DEGRADED"
                    self.failure_reason=str(exc)
                    self.consumer.pause([TopicPartition(*p) for p in self.assigned])
                    # Poll even during persistence failure so callbacks and ownership
                    # changes are serviced. A queued record is retained, never dropped.
                    queued=self.consumer.poll(.5)
                    if queued is not None:
                        self._handle_msg(queued)
        except Exception as exc:
            self._retry_session=_retryable_kafka(exc)
            self.state="RETRYING" if self._retry_session else "FAULTED"
            self.broker_ok=False
            self.failure_reason=str(exc)
            if isinstance(exc,IntegrityFault):
                try:
                    self.ledger.db.execute(
                        "INSERT INTO integrity_faults SELECT ?,?,? WHERE NOT EXISTS "
                        "(SELECT 1 FROM integrity_faults)",
                        ("partition-fault",str(exc),self.ledger.now()))
                except Exception:
                    log.exception("could not persist integrity fault")
            if not self._retry_session:
                log.exception("V1 worker fault")
        finally:
            if self.state not in ("FAULTED", "RETRYING"):
                try:
                    self.flush()
                except Exception:
                    log.exception("shutdown retains unresolved deliveries without committing")
            self.assigned.clear()
            try:
                with self._kafka_call("close"):
                    self.consumer.close()
            except Exception as exc:
                # Never let a failing close hide the original integrity fault
                # or escape the supervisor while the HTTP process remains alive.
                self._retry_session=False
                self.state="FAULTED"
                self.failure_reason=f"{self.failure_reason or ''}; consumer close failed: {exc}"
                log.exception("V1 consumer close failed")

    def health(self):
        try:
            self.repo.client.command("SELECT 1")
            self.ledger.db.execute("SELECT 1")
            dispositions=dict(self.ledger.db.execute("SELECT destination,count(*) FROM deliveries WHERE confirmed_hash IS NOT NULL GROUP BY destination").fetchall())
            boundaries=[dict(row) for row in self.ledger.db.execute(
                'SELECT topic,partition_id,topic_identity,initial_offset FROM initial_source_boundaries ORDER BY topic,partition_id')]
            dependencies=True
        except Exception:
            dependencies=False
            dispositions={}
            boundaries=[]
        stalled = self.stalled_call()
        ready=not stalled and bool(self.assigned) and dependencies and self.broker_ok and self.state in ("READY","PROCESSING")
        return dict(state=self.state,ready=ready,stalled_kafka_call=stalled,assigned=sorted(self.assigned),
                    raw_deliveries=dispositions.get("RAW",0),quarantine_deliveries=dispositions.get("QUARANTINE",0),
                    buffered_records=len(self.pending),topic_identity=self.identity,
                    last_successful_persistence_time=self.last_persistence,
                    last_successful_commit_time=self.last_commit,
                    failure_reason=self.failure_reason,partition_offsets=self.offset_snapshot,
                    initial_source_boundaries=boundaries,
                    **self.counts)

