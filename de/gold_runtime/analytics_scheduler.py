"""One cooperative analytical worker inside the live Gold owner process.

SQLite is the durable job authority; existing publication markers expose progress
to Spring. No new result identity, broker stream, or ingestion checkpoint exists.
The worker opens its own SQLite/ClickHouse connections, never the Core connection.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from pathlib import Path
from types import SimpleNamespace

from de.gold_runtime.analytics_materializer import materialize_run, source_signature, writer_repository, implementation_identity
from de.silver.analytics import digest
from de.silver.repositories import SilverClickHouseRepository

log = logging.getLogger(__name__)


class OwnerFence:
    def __init__(self, processor):
        self.processor = processor
        self._reader = threading.local()

    def close(self):
        db = getattr(self._reader, 'db', None)
        if db is not None:
            db.close()
        self._reader.db = None
        self._reader.identity = None

    def alive(self):
        return not self.processor.stop_event.is_set() and self.processor.lock.held

    def verify(self):
        p = self.processor
        if not self.alive():
            self.close()
            return False
        path = p.store.db_path
        try:
            stat = path.stat()
            identity = (str(path), stat.st_dev, stat.st_ino)
            if getattr(self._reader, 'identity', None) != identity:
                self.close()
                self._reader.db = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True,
                                                  timeout=2, isolation_level=None)
                self._reader.identity = identity
            # Consume the SELECT completely: every check gets a fresh WAL read
            # transaction. Only the connection/page cache is reused, never a lease.
            rows = self._reader.db.execute(
                'SELECT lease_token FROM gold_runtime_lease WHERE namespace=?',
                (p.namespace,)).fetchall()
            after = path.stat()
            if (str(path), after.st_dev, after.st_ino) != identity:
                self.close()
                return False
            return bool(rows and rows[0][0] == p.lock.lease_token)
        except FileNotFoundError:
            self.close()
            return False
        except (OSError, sqlite3.Error):
            self.close()
            raise


class AnalyticsScheduler:
    def __init__(self, processor):
        self.processor = processor
        self.fence = OwnerFence(processor)
        self.thread = threading.Thread(target=self.run, name='gold-analytics', daemon=False)
        self.snapshot = {'state': 'STARTING'}
        self.cursor = 0
        self.ready = False
        from de.gold_runtime.los23_stream import MinutePublisher
        self.los23 = MinutePublisher()

    def start(self):
        self.thread.start()

    def join(self):
        self.thread.join()

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.processor.store.db_path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def initialize(self):
        with self._db() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS core_analytics_jobs (
                run_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, state TEXT NOT NULL,
                attempts INTEGER NOT NULL, retry_at REAL NOT NULL, result_id TEXT,
                reason TEXT NOT NULL, updated_at REAL NOT NULL)''')
            db.execute("UPDATE core_analytics_jobs SET state='WAITING_FOR_MATERIALIZATION',retry_at=0 "
                       "WHERE state='MATERIALIZING'")

    def save(self, gold, run_id, fingerprint, state, attempts=0, retry_at=0, result_id=None, reason='', metadata=None):
        if not self.fence.verify():
            raise InterruptedError('Gold owner stopped or lease lost')
        with self._db() as db:
            previous = db.execute('SELECT * FROM core_analytics_jobs WHERE run_id=?', (run_id,)).fetchone()
        # Mirror first: if interrupted, repeating an append-only marker is safe.
        # A failed mirror must not be acknowledged locally and disappear forever.
        if state != 'PUBLISHED' and (not previous or previous['state'] != state or previous['reason'] != reason):
            published = gold.analytics_snapshot(run_id)
            if not published or published['status'] != 'PUBLISHED':
                gold._analytics_marker(run_id, result_id or '', state, reason=reason, metadata=metadata)
        with self._db() as db:
            db.execute('INSERT INTO core_analytics_jobs VALUES (?,?,?,?,?,?,?,?) '
                'ON CONFLICT(run_id) DO UPDATE SET fingerprint=excluded.fingerprint,state=excluded.state,'
                'attempts=excluded.attempts,retry_at=excluded.retry_at,result_id=excluded.result_id,'
                'reason=excluded.reason,updated_at=excluded.updated_at',
                (run_id, fingerprint, state, attempts, retry_at, result_id, reason, time.time()))
        # PUBLISHED is committed exclusively by the materializer's visibility barrier.
        self.snapshot = dict(state=state, run_id=run_id, attempts=attempts, reason=reason)

    def refresh_active_progress(self, repo, gold, run_id, lifecycle):
        """Refresh the latest run and return a newly ready window for priority.

        Waiting states do not publish results. Publication and failure recovery
        still pass through the existing job loop and materializer visibility barrier.
        """
        from de.gold_runtime.analytics_progress import progress_plan
        manifest_file = Path(self.processor.silver_settings.v1_archive_root) / 'runs' / run_id / 'run_manifest.json'
        if not manifest_file.is_file():
            return
        manifest = json.loads(manifest_file.read_text(encoding='utf-8'))
        if not manifest.get('measurement'):
            return
        published = gold.analytics_snapshot(run_id)
        if published and published['status'] == 'PUBLISHED' and not published.get('metadata'):
            return
        with self._db() as db:
            saved = db.execute('SELECT * FROM core_analytics_jobs WHERE run_id=?', (run_id,)).fetchone()
        if saved and saved['state'] == 'RETRYABLE_FAILURE':
            if saved['retry_at'] > time.time():
                return
            # Do not let a transient timeout put the live run behind all historical runs.
            return {'status': 'READY'}
        if saved and saved['state'] == 'PERMANENT_FAILURE':
            return
        progress = repo.analytics_progress(run_id)
        plan = progress_plan(manifest['measurement'], progress['safe_time'], lifecycle,
                             source_status=progress['status'])
        if plan['status'] == 'READY':
            if (published and published['status'] == 'PUBLISHED'
                    and published['metadata'].get('actual_cutoff', -1) >= plan['cutoff']):
                metadata = published['metadata']
                previous_impl = metadata.get('materializer_implementation_identity')
                if (previous_impl and previous_impl != implementation_identity()
                        or metadata.get('lifecycle_status', lifecycle) != lifecycle):
                    return plan  # Latest-run upgrade/finalization must not wait behind history.
                return
            return plan
        if published and published['status'] == 'PUBLISHED':
            return  # Retain the last coherent publication while the next window fills.
        if plan['status'] not in ('WAITING_FOR_SILVER', 'WARMING_UP', 'WAITING_FOR_WINDOW'):
            return
        metadata = dict(manifest=manifest, publication_stage='WAITING', lifecycle_status=lifecycle,
                        provisional=True, safe_source_time=progress['safe_time'],
                        source_through_batch=progress['through_batch'])
        self.save(gold, run_id, digest(['active-progress', lifecycle, manifest, plan,
                                     progress['through_batch']]),
                  plan['status'], reason=plan['reason'], metadata=metadata)

    def step(self, repo, gold):
        root = Path(self.processor.silver_settings.v1_archive_root)
        registry = root / 'runs' / 'active_run.sqlite3'
        if not registry.is_file():
            self.snapshot = {'state': 'IDLE', 'reason': 'NO_RUN_REGISTRY'}
            return
        with closing(sqlite3.connect(registry.as_uri() + '?mode=ro', uri=True, timeout=2)) as db:
            active = db.execute("SELECT generation,run_id,status FROM runs WHERE "
                                "status IN ('RUNNING','COMPLETE','STOPPED','INCOMPLETE') "
                                'ORDER BY generation DESC LIMIT 1').fetchone()
            runs = db.execute('SELECT generation,run_id,status FROM runs WHERE generation>? '
                'ORDER BY generation LIMIT ?', (self.cursor, self.processor.settings.analytics_discovery_limit)).fetchall()
        if active:
            self.los23.refresh(gold, root / 'runs' / active[1], self.fence.verify)
        priority = None
        if active and self.refresh_active_progress(repo, gold, *active[1:]):
            priority = active[1]
            runs = [active, *[run for run in runs if run[1] != priority]]
        if not runs:
            self.cursor = 0
            return
        for generation, run_id, lifecycle in runs:
            if not self.fence.verify():
                raise InterruptedError('Gold owner stopped or lease lost')
            if run_id != priority:
                self.cursor = generation
            if not active or run_id != active[1]:
                self.los23.refresh(gold, root / 'runs' / run_id, self.fence.verify)
            manifest_file = root / 'runs' / run_id / 'run_manifest.json'
            if not manifest_file.is_file():
                self.save(gold, run_id, digest([run_id, lifecycle, 'MISSING_ARCHIVE']),
                          'INELIGIBLE', reason='ARCHIVED_MANIFEST_UNAVAILABLE')
                continue
            try:
                parents = repo._analytics_parents(run_id)
                complete = (repo.analytics_completeness(run_id, parents=parents)
                            if lifecycle in ('COMPLETE', 'STOPPED') else {'status': 'PREFIX_PENDING'})
            except (ValueError, KeyError, TypeError) as exc:
                self.save(gold, run_id, digest([run_id, lifecycle, str(exc)]),
                          'PERMANENT_FAILURE', reason='INVALID_SOURCE_METADATA:' + str(exc))
                continue
            manifest = manifest_file.read_text(encoding='utf-8')
            manifest_data = json.loads(manifest)
            metadata = dict(manifest=manifest_data, publication_stage='WAITING',
                            lifecycle_status=lifecycle, provisional=True)
            # This is a scheduling change detector, never a result identifier.
            from de.gold_runtime import analytics_materializer, analytics_progress
            from de.gold import delay, research, tccs
            implementation = [Path(module.__file__).read_text(encoding='utf-8')
                              for module in (analytics_materializer, analytics_progress, delay, research, tccs)]
            engineering = tccs.INVENTORY_PATH.read_text(encoding='utf-8') if tccs.INVENTORY_PATH.exists() else None
            profile_file = tccs.ROOT / 'Visualize/configuration/model_parameters.yaml'
            profile = profile_file.read_text(encoding='utf-8') if profile_file.exists() else None
            net_file = tccs.active_network_path()
            selection = tccs.ROOT / 'Visualize/topology/selected_intersections.json'
            geometry_changes = [(p.stat().st_size, p.stat().st_mtime_ns) if p.exists() else None
                                for p in (net_file, selection)]
            fingerprint = digest([lifecycle, source_signature(parents), complete, manifest,
                                  implementation, engineering, profile, geometry_changes])
            with self._db() as db:
                saved = db.execute('SELECT * FROM core_analytics_jobs WHERE run_id=?', (run_id,)).fetchone()
            same = bool(saved and saved['fingerprint'] == fingerprint)
            if not manifest_data.get('measurement'):
                self.save(gold, run_id, fingerprint, 'INELIGIBLE',
                          reason='RUN_HAS_NO_TCCS_MEASUREMENT_CAPTURE', metadata=metadata)
                continue
            if lifecycle == 'READY':
                self.save(gold, run_id, fingerprint, 'WAITING_FOR_SILVER', reason='RUN_NOT_STARTED', metadata=metadata)
                continue
            if lifecycle not in ('RUNNING', 'COMPLETE', 'STOPPED', 'INCOMPLETE'):
                self.save(gold, run_id, fingerprint, 'INELIGIBLE', reason='UNSUPPORTED_LIFECYCLE:' + lifecycle, metadata=metadata)
                continue
            provisional = lifecycle not in ('COMPLETE', 'STOPPED') or complete['status'] != 'COMPLETE'
            if same and (saved['state'] in ('PERMANENT_FAILURE', 'INELIGIBLE') or saved['retry_at'] > time.time()):
                continue
            if same and saved['state'] == 'PUBLISHED' and gold.analytics_is_published(run_id, saved['result_id']):
                continue  # Unchanged published runs must not starve new eligible work.
            # Revisit published work: existing materializer cheaply checks its exact
            # source, implementation, manifest and engineering identities before reuse.
            attempts = saved['attempts'] if same and saved['state'] != 'PUBLISHED' else 0
            try:
                if not (same and saved['state'] == 'PUBLISHED'):
                    self.save(gold, run_id, fingerprint, 'WAITING_FOR_MATERIALIZATION', attempts, metadata=metadata)
                    self.save(gold, run_id, fingerprint, 'MATERIALIZING', attempts, metadata=metadata)
                # Large analytics pages can exceed the interactive reader's 30s timeout.
                silver = self.processor.silver_settings
                context = SimpleNamespace(namespace='live', lock=self.fence,
                    settings=self.processor.settings, silver_settings=silver.model_copy(update={
                        'clickhouse_query_timeout': max(120, silver.clickhouse_query_timeout)}))
                self.snapshot = dict(state='MATERIALIZING', run_id=run_id, attempts=attempts, reason='')
                result = materialize_run(context, run_id, provisional=provisional)
                state = result['status']
                if state == 'UNAVAILABLE': state = 'WAITING_FOR_SILVER'
                self.save(gold, run_id, fingerprint, state, result_id=result.get('result_id'),
                          reason=result.get('reason', ''), metadata=metadata)
            except InterruptedError:
                raise
            except Exception as exc:
                attempts += 1
                log.exception('Analytical materialization failed for %s', run_id)
                permanent = isinstance(exc, (ValueError, KeyError, TypeError))
                state = 'PERMANENT_FAILURE' if permanent or attempts >= self.processor.settings.analytics_max_attempts else 'RETRYABLE_FAILURE'
                self.save(gold, run_id, fingerprint, state, attempts,
                          time.time() + min(300, 2 ** attempts), reason=str(exc), metadata=metadata)
            # One heavy materialization per turn; Core ingestion continues independently.
            return

    def run(self):
        repo, gold = None, None
        try:
            self.initialize()
            while self.fence.verify():
                try:
                    if repo is None:
                        repo = SilverClickHouseRepository(self.processor.silver_settings)
                        repo.connect()
                        gold = writer_repository(self.processor)
                        gold.verify_analytics_schema()
                        self.ready = True
                    self.step(repo, gold)
                except InterruptedError:
                    break
                except Exception as exc:
                    self.ready = False
                    self.snapshot = {'state': 'RETRYABLE_FAILURE', 'reason': str(exc)}
                    log.exception('Analytical scheduling unavailable: %s', exc)
                    if gold: gold.close()
                    if repo: repo.close()
                    repo, gold = None, None
                if self.processor.stop_event.wait(self.processor.settings.analytics_poll_sec):
                    break
        except Exception as exc:
            self.snapshot = {'state': 'PERMANENT_FAILURE', 'reason': str(exc)}
            log.error('Analytical worker stopped: %s', exc)
        finally:
            self.ready = False
            if gold: gold.close()
            if repo: repo.close()
            self.fence.close()
