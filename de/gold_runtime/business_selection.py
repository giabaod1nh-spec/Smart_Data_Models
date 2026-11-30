"""Shared bounded serving guards; no HTTP or publication state lives here."""

import time
import sqlite3
import json
from contextlib import closing
from dataclasses import dataclass
from re import fullmatch
from types import SimpleNamespace

from contracts.observation_schedule import MAX_CANONICAL_INTEGER, TICKS_PER_SECOND
from de.gold_runtime.business_materialization import applied_window_coverage
from de.silver.incremental_contract import canonical_hash

from de.gold_runtime.business_publication import DivergentResult, _MAX_ROWS


class QueryBudgetExceeded(ValueError):
    """A valid request exceeded a declared resource budget."""


class QueryTimeout(TimeoutError):
    """The overall serving deadline expired."""


def check_deadline(deadline):
    if deadline is not None and time.monotonic() >= deadline:
        raise QueryTimeout("Gold selection deadline exhausted")


def read_many_exact(target, result_ids, *, deadline=None):
    """Read a bounded work group through the existing collective sentinel.

    This is deliberately a serial fallback. The result verifier still owns the
    expected key set and manifest; this port never declares rows published.
    """
    if not isinstance(result_ids,(list,tuple)) or not 1 <= len(result_ids) <= 12:
        raise ValueError("Expected 1–12 unique result IDs")
    ids = tuple(result_ids)
    if any(not isinstance(rid, str) or not fullmatch(r"[0-9a-f]{64}", rid) for rid in ids):
        raise ValueError("Expected exact result identities")
    if len(set(ids))!=len(ids):
        raise ValueError("Expected unique result IDs")
    batch = {}
    retained_bytes = 0
    for rid in ids:
        check_deadline(deadline)
        rows = target.read(rid, limit=2 * _MAX_ROWS + 1)
        check_deadline(deadline)
        if len(rows) > 2 * _MAX_ROWS:
            raise DivergentResult("Gold physical result exceeds its duplicate inspection cap")
        raw_bytes = sum(len(row.payload) for row in rows)
        if raw_bytes > 96 * 1024:
            raise QueryBudgetExceeded("Gold inspected payload exceeds 96 KiB")
        unique = {}
        duplicate_bytes = 0
        for row in rows:
            key = row.grain, row.key
            if key in unique:
                if unique[key].payload != row.payload:
                    raise DivergentResult("Divergent duplicate physical Gold row")
                duplicate_bytes += len(row.payload)
            else:
                unique[key] = row
        canonical_bytes = sum(len(row.payload) for row in unique.values())
        if duplicate_bytes > 64 * 1024 or canonical_bytes > 32 * 1024:
            raise QueryBudgetExceeded("Gold canonical/duplicate payload budget exceeded")
        retained_bytes += canonical_bytes
        if retained_bytes > 1024 * 1024:
            raise QueryBudgetExceeded("Gold verified batch byte budget exceeded")
        batch[rid] = tuple(unique.values())
    return batch


@dataclass(frozen=True)
class Selection:
    run_key: str
    duration: int
    selected_start: int
    from_sec: int
    to_sec: int
    mode: str = "HISTORICAL"

    def __post_init__(self):
        maximum = MAX_CANONICAL_INTEGER // TICKS_PER_SECOND
        if not isinstance(self.run_key, str) or not fullmatch(r"[0-9a-f]{64}", self.run_key):
            raise ValueError("Expected a canonical run key")
        if type(self.duration) is not int or self.duration not in (60, 300):
            raise ValueError("Expected 60s or 300s")
        if self.mode not in ("HISTORICAL", "FOLLOW_LATEST"):
            raise ValueError("Unknown selection mode")
        bounds = self.selected_start, self.from_sec, self.to_sec
        if any(type(x) is not int or not 0 <= x <= maximum or x % self.duration for x in bounds):
            raise ValueError("Expected aligned simulation-second bounds")
        if self.selected_start + self.duration > maximum or self.from_sec >= self.to_sec:
            raise ValueError("Invalid range")
        if (self.to_sec - self.from_sec) // self.duration > 120:
            raise QueryBudgetExceeded("Analysis range exceeds 120 windows")

    @property
    def starts(self):
        starts = set(range(self.from_sec, self.to_sec, self.duration))
        starts.add(self.selected_start)
        if self.selected_start >= self.duration:
            starts.add(self.selected_start - self.duration)
        return tuple(sorted(starts))


class CompositeGoldQuery:
    """Gold-owned full-union fence over the existing reader's authority join.

    Caller supplies immutable validated registry/applicability identity. No
    arbitrary path/target comes from selectors. Transport must validate that
    resolved bounds lie within the source horizon before using this primitive.
    """

    def __init__(self, reader, *, applicability_identity=None,resource_guard=None):
        self.reader = reader
        self.applicability_identity = applicability_identity
        self.resource_guard=resource_guard
        self._gap_cache = {}
        self.diagnostics=dict(sqlitePhases=0,sqliteSeconds=0.0)

    def snapshot(self, selector, *, payload=False, deadline=None):
        started=time.perf_counter()
        try:
            return self._snapshot(selector,payload=payload,deadline=deadline)
        except sqlite3.OperationalError as error:
            if getattr(error,'sqlite_errorcode',None)==sqlite3.SQLITE_INTERRUPT:
                raise QueryTimeout('SQLite authority deadline exhausted') from error
            raise
        finally:
            self.diagnostics['sqlitePhases']+=1
            self.diagnostics['sqliteSeconds']+=time.perf_counter()-started

    def _snapshot(self, selector, *, payload=False, deadline=None):
        check_deadline(deadline)
        if self.resource_guard:
            self.resource_guard()
        reader = self.reader
        with closing(reader._connection()) as db:
            if deadline is not None:
                db.set_progress_handler(lambda: int(time.monotonic()>=deadline),1000)
            db.execute("BEGIN")
            run = db.execute("SELECT identity FROM core_run WHERE id=?", (selector.run_key,)).fetchone()
            if run is None:
                raise LookupError("Unknown historical Gold run")
            schedule_row = db.execute("SELECT * FROM business_observation_schedule WHERE run_key=?",
                                      (selector.run_key,)).fetchone()
            schedule = dict(schedule_row) if schedule_row else None
            if schedule and isinstance(schedule['schedule'], bytes):
                schedule['schedule'] = schedule['schedule'].decode()
            cursors = [tuple(row) for row in db.execute(
                "SELECT stream,sequence,digest,settled_ordinal,pending_digest FROM business_metadata_cursor "
                "WHERE run_key=? ORDER BY stream", (selector.run_key,))]
            runtime_row = db.execute("SELECT identity FROM business_runtime_binding WHERE singleton=1").fetchone()
            runtime = json.loads(runtime_row[0]) if runtime_row else None
            windows, audit = [], []
            for start in selector.starts:
                check_deadline(deadline)
                rows = reader._select(db, selector.run_key, selector.duration, start,
                                      start + selector.duration, latest=False, metadata_only=not payload)
                if len(rows) > 1:
                    raise DivergentResult("Multiple effective revisions for one window")
                headers = [tuple(row) for row in db.execute('''
                    SELECT DISTINCT w.generation,c.state,c.work_id,c.input_hash,o.state,
                           s.id,s.result_id,s.epoch,h.reason,p.state
                    FROM core_window w
                    LEFT JOIN core_work c ON c.window_id=w.id AND c.generation=w.generation
                    LEFT JOIN business_obligation o ON o.window_id=w.id AND o.generation=w.generation
                        AND o.definition_set='stage_a_verified_v2' AND o.source_semantics='silver_observation_metadata_v1'
                        AND o.coverage_policy='isolated_strict_v1'
                    LEFT JOIN core_binding b ON b.binding_id=o.binding_id
                    LEFT JOIN business_scope s ON s.id=o.scope_id
                    LEFT JOIN business_result r ON r.id=s.result_id
                    LEFT JOIN business_publication p ON p.result_id=r.id
                    LEFT JOIN business_hold h ON h.window_id=w.id AND h.generation=w.generation
                    WHERE w.run_key=? AND w.duration=? AND w.start=?
                      AND (o.id IS NULL OR b.namespace=?) ORDER BY o.state LIMIT 4
                    ''', (selector.run_key, selector.duration, start, reader.namespace))]
                if len(headers)>3:
                    raise DivergentResult('Authority scope headers exceed the state bound')
                scopes=[tuple(row) for row in db.execute('''SELECT DISTINCT s.id,s.result_id,s.epoch,
                        EXISTS(SELECT 1 FROM business_result old JOIN business_publication pub
                            ON pub.result_id=old.id AND pub.state='PUBLISHED' WHERE old.scope_id=s.id)
                    FROM business_scope s JOIN business_obligation o ON o.scope_id=s.id
                    JOIN core_window w ON w.id=o.window_id JOIN core_binding b ON b.binding_id=o.binding_id
                    WHERE w.run_key=? AND w.duration=? AND w.start=? AND b.namespace=?
                        AND o.definition_set='stage_a_verified_v2' AND o.source_semantics='silver_observation_metadata_v1'
                        AND o.coverage_policy='isolated_strict_v1' LIMIT 2''',
                    (selector.run_key,selector.duration,start,reader.namespace))]
                if len(scopes)>1:
                    raise DivergentResult('Multiple authoritative scopes for the same definition/window')
                audit.append((start, headers,scopes))
                if rows:
                    row = dict(rows[0])
                    identity = {key: value for key, value in row.items() if key not in ('payload', 'row_manifest')}
                    windows.append(dict(start=start, state='PUBLISHED', identity=identity, row=row))
                else:
                    # Cache only derived gap classifications, never authorization.
                    # Both cursors, headers, schedule and file identity are checked
                    # in a fresh RO transaction before this bounded memo is used.
                    stat = reader.checkpoint.stat()
                    key = canonical_hash([selector.run_key, selector.duration, start, schedule, cursors,
                                          headers,scopes,stat.st_dev, stat.st_ino])
                    cached = self._gap_cache.get(key)
                    if cached is None:
                        coverage, _ = applied_window_coverage(SimpleNamespace(store=SimpleNamespace(conn=db)),
                            selector.run_key, start, selector.duration)
                        hold = next((item[-2] for item in headers if item[-2]), None)
                        state = ('REPROCESSING' if any(scope[3] for scope in scopes) else 'PROCESSING') if coverage == 'READY' else coverage
                        if coverage=='WAITING' and any(scope[3] for scope in scopes):
                            state='REPROCESSING'
                        reason=(hold or state) if coverage=='READY' else state
                        if len(self._gap_cache) >= 244:
                            self._gap_cache.clear()
                        self._gap_cache[key] = state,reason
                    else:
                        state,reason=cached
                    windows.append(dict(start=start, state=state, reason=reason, identity=None, row=None))
            latest = reader._select(db, selector.run_key, selector.duration, 0,
                MAX_CANONICAL_INTEGER // TICKS_PER_SECOND, latest=True, metadata_only=True)
            latest_identity = dict(latest[0]) if latest else None
            formerly_published = db.execute('''SELECT MAX(w.start) FROM business_obligation o
                JOIN core_window w ON w.id=o.window_id JOIN core_binding b ON b.binding_id=o.binding_id
                JOIN business_result r ON r.obligation_id=o.id
                JOIN business_publication p ON p.result_id=r.id AND p.state='PUBLISHED'
                WHERE w.run_key=? AND w.duration=? AND b.namespace=?
                    AND o.definition_set='stage_a_verified_v2' AND o.source_semantics='silver_observation_metadata_v1'
                    AND o.coverage_policy='isolated_strict_v1' ''',
                (selector.run_key, selector.duration, reader.namespace)).fetchone()[0]
            if formerly_published is not None and (not latest_identity or formerly_published > latest_identity['start']):
                latest_identity = dict(start=formerly_published, state='REPROCESSING')
            if selector.mode == 'FOLLOW_LATEST' and (not latest_identity or latest_identity['start'] != selector.selected_start):
                from de.gold_runtime.business_reader import StaleGoldSelection
                raise StaleGoldSelection("Follow Latest anchor changed")
            stat = reader.checkpoint.stat()
            common = [json.loads(run[0]), runtime, reader.namespace, stat.st_dev, stat.st_ino,
                      self.applicability_identity]
            schedule_identity = None if not schedule else {key: schedule[key] for key in
                ('schedule_id', 'schedule', 'lifecycle', 'cutoff', 'start_tick')}
            # Progress (lifecycle_tick and raw cursors) is excluded only after
            # recomputing all gap/hold states that it can affect.
            effective = [common, vars(selector), schedule_identity,
                         [(w['start'], w['state'], w.get('reason'),w['identity']) for w in windows]]
            if selector.mode == 'FOLLOW_LATEST':
                effective.append(latest_identity)
            fingerprint = canonical_hash(effective)
            raw_schedule=json.loads(schedule['schedule']) if schedule else None
            settled=next((c[3] for c in cursors if c[0]=='SCHEDULE'),-1)
            observed=max((schedule['lifecycle_tick'] or 0) if schedule else 0,
                (schedule['cutoff'] or 0) if schedule else 0,
                raw_schedule['firstTick']+settled*raw_schedule['periodTicks'] if raw_schedule and settled>=0 else 0)
            metadata = dict(fingerprint=fingerprint, auditFence=canonical_hash([common, schedule, cursors, audit]),
                            latest=latest_identity, progress=cursors, schedule=schedule,runtime=runtime,observed=observed)
            return dict(selector=selector, run=json.loads(run[0]), windows=windows, metadata=metadata,
                        fingerprint=fingerprint)

    def read(self, selector, *, expected_fingerprint=None, deadline=None):
        from de.gold_runtime.business_reader import StaleGoldSelection
        for attempt in range(2):
            plan = self.snapshot(selector, payload=True, deadline=deadline)
            if expected_fingerprint is not None and plan['fingerprint'] != expected_fingerprint:
                raise StaleGoldSelection("Conditioned selection changed")
            try:
                windows = []
                for offset in range(0, len(plan['windows']), 12):
                    check_deadline(deadline)
                    if self.resource_guard:
                        self.resource_guard()
                    group = plan['windows'][offset:offset + 12]
                    ids = [w['row']['result_id'] for w in group if w['row']]
                    batch = read_many_exact(self.reader.physical_rows, ids, deadline=deadline) if ids else {}
                    for window in group:
                        if window['row']:
                            windows.append(self.reader._physical_window(window['row'],
                                observed=batch[window['row']['result_id']]))
                        else:
                            windows.append(dict(start=window['start'], duration=selector.duration,
                                                state=window['state'],reason=window.get('reason'),rows=[]))
                validate_population(plan,windows)
            except DivergentResult:
                if self.snapshot(selector,deadline=deadline)['fingerprint']!=plan['fingerprint']:
                    if expected_fingerprint is None and attempt==0:
                        continue
                    raise StaleGoldSelection('Selection changed while physical integrity was being checked') from None
                raise
            after = self.snapshot(selector, deadline=deadline)
            if after['fingerprint'] == plan['fingerprint']:
                check_deadline(deadline)
                return dict(plan, windows=windows)
            if expected_fingerprint is not None:
                break
        raise StaleGoldSelection("Gold revisions changed during composite read")


def validate_population(plan,windows):
    published=[w for w in windows if w['state']=='PUBLISHED']
    if not published:
        return
    schedule=plan['metadata']['schedule']
    if not schedule:
        raise DivergentResult('Published Gold has no archived topology')
    participants=json.loads(schedule['schedule'])['participants']
    population=tuple((p['intersectionId'],tuple(p['directions'])) for p in participants)
    expected={('network',None,None)}|{('intersection',node,None) for node,_ in population}|{
        ('direction',node,direction) for node,directions in population for direction in directions}
    digest=canonical_hash(population)
    for window in published:
        observed={(r['grain'],r['intersection'],r['direction']) for r in window['rows']}
        if observed!=expected or len(window['rows'])!=len(expected) or window['lineage']['population_digest']!=digest:
            raise DivergentResult('Verified result population differs from archived topology')


def project_overview(plan):
    """Separate selected/predecessor cards from the requested chart range.

    This Gold projection retains raw metric names; the transport DTO mapper is
    responsible only for casing, units and the approved nullable contract.
    """
    from de.gold_runtime.business_reader import overview, historical_trend, compare_adjacent
    selector = plan['selector']
    schedule = plan['metadata']['schedule']
    participants = json.loads(schedule['schedule'])['participants'] if schedule else []
    selection = dict(run=plan['run'], duration=selector.duration, windows=plan['windows'],
                     participants=[item['intersectionId'] for item in participants])
    selected = overview(selection, selected_start=selector.selected_start)
    ranged = dict(selection, windows=[w for w in plan['windows'] if selector.from_sec <= w['start'] < selector.to_sec])
    charts = overview(ranged)
    for name in ('pressure_heatmap', 'bottleneck_persistence', 'trends', 'intersection_trends', 'context_markers'):
        selected[name] = charts[name]
    pair = dict(selection, windows=[w for w in plan['windows'] if w['start'] in (
        selector.selected_start - selector.duration, selector.selected_start)])
    deltas = {}
    for metric in ('moving_speed', 'stopped_ratio', 'queue_p95', 'high_pressure_count'):
        points = historical_trend(pair, metric=metric, with_identity=True)
        values = compare_adjacent(points, selector.duration)
        deltas[metric] = values[0] if values else dict(start=selector.selected_start,
            absolute=None, relative_pct=None,
            status='NO_PREVIOUS_WINDOW' if selector.selected_start == 0 else 'PREVIOUS_UNAVAILABLE')
    selected['selected_deltas'] = deltas
    outside = not selector.from_sec <= selector.selected_start < selector.to_sec
    selected['selected_outside_analysis_range'] = outside
    for rank in selected['pressure_ranking']['rows']:
        node = rank['intersection']
        points = historical_trend(pair, metric='pressure_score', grain='intersection',
                                  intersection=node, with_identity=True)
        values = compare_adjacent(points, selector.duration)
        rank['pressure_delta'] = values[0] if values else dict(absolute=None, relative_pct=None,
            status='NO_PREVIOUS_WINDOW' if selector.selected_start == 0 else 'PREVIOUS_UNAVAILABLE')
        if outside:
            rank['current_high_streak'] = None
            rank['streak_status'] = 'OUTSIDE_ANALYSIS_RANGE'
    return selected


def run_snapshot(reader, run_key, *, deadline=None):
    try:
        return _run_snapshot(reader,run_key,deadline=deadline)
    except sqlite3.OperationalError as error:
        if getattr(error,'sqlite_errorcode',None)==sqlite3.SQLITE_INTERRUPT:
            raise QueryTimeout('Catalog authority deadline exhausted') from error
        raise


def _run_snapshot(reader,run_key,*,deadline):
    """Bounded header-only catalog detail with actual archived topology."""
    check_deadline(deadline)
    from contracts.observation_schedule import ObservationSchedule
    with closing(reader._connection()) as db:
        if deadline is not None:
            db.set_progress_handler(lambda:int(time.monotonic()>=deadline),1000)
        db.execute('BEGIN')
        row = db.execute('SELECT identity FROM core_run WHERE id=?', (run_key,)).fetchone()
        if row is None:
            raise LookupError('Unknown historical run')
        identity = json.loads(row[0])
        schedule_row = db.execute('SELECT * FROM business_observation_schedule WHERE run_key=?', (run_key,)).fetchone()
        if schedule_row is None:
            raise ValueError('Historical run schedule is absent')
        schedule = dict(schedule_row)
        raw_schedule = json.loads(schedule['schedule'])
        # Decode verifies the immutable schedule identity and bounds.
        from contracts.traffic_observation import canonical_json
        model = ObservationSchedule.decode(canonical_json(raw_schedule).encode(), schedule['schedule_id'])
        cursor = db.execute("SELECT settled_ordinal FROM business_metadata_cursor WHERE run_key=? AND stream='SCHEDULE'",
                            (run_key,)).fetchone()
        observed = max(schedule['lifecycle_tick'] or 0, schedule['cutoff'] or 0,
                       model.due_tick(cursor[0]) if cursor and cursor[0] >= 0 else 0)
        durations = []
        for duration in (60, 300):
            check_deadline(deadline)
            first = ((schedule['start_tick'] or 0) + duration * TICKS_PER_SECOND - 1) // (duration * TICKS_PER_SECOND) * duration
            latest = reader._select(db, run_key, duration, 0,
                MAX_CANONICAL_INTEGER // TICKS_PER_SECOND, latest=True, metadata_only=True)
            # Counts use the exact effective predicates rather than CH rows.
            sql = '''SELECT COUNT(DISTINCT w.start),MIN(w.start),MAX(w.start)
                FROM business_scope s JOIN business_result r ON r.id=s.result_id AND r.scope_id=s.id
                JOIN business_publication p ON p.result_id=r.id AND p.state='PUBLISHED'
                JOIN business_obligation o ON o.id=r.obligation_id AND o.state='COMPUTED'
                JOIN core_window w ON w.id=o.window_id AND w.generation=o.generation
                JOIN core_work c ON c.window_id=w.id AND c.generation=w.generation AND c.state='COMPLETE'
                    AND c.work_id=o.work_id AND c.input_hash=o.input_hash
                JOIN core_binding b ON b.binding_id=o.binding_id AND b.namespace=?
                WHERE w.run_key=? AND w.duration=? AND o.definition_set='stage_a_verified_v2'
                    AND o.source_semantics='silver_observation_metadata_v1' AND o.coverage_policy='isolated_strict_v1' '''
            count, minimum, maximum = tuple(db.execute(sql, (reader.namespace, run_key, duration)).fetchone())
            superseded = db.execute('''SELECT COUNT(DISTINCT w.start),MAX(w.start)
                FROM business_obligation o JOIN core_window w ON w.id=o.window_id
                JOIN business_result r ON r.obligation_id=o.id JOIN core_binding b ON b.binding_id=o.binding_id
                JOIN business_publication p ON p.result_id=r.id AND p.state='PUBLISHED'
                WHERE w.run_key=? AND w.duration=? AND b.namespace=?
                    AND o.definition_set='stage_a_verified_v2' AND o.source_semantics='silver_observation_metadata_v1'
                    AND o.coverage_policy='isolated_strict_v1'
                    AND NOT EXISTS (SELECT 1 FROM business_scope s JOIN business_result z ON z.id=s.result_id AND z.scope_id=s.id
                        JOIN business_publication zp ON zp.result_id=z.id AND zp.state='PUBLISHED'
                        JOIN business_obligation q ON q.id=z.obligation_id
                        JOIN core_work proof ON proof.window_id=w.id AND proof.generation=w.generation AND proof.state='COMPLETE'
                            AND proof.work_id=q.work_id AND proof.input_hash=q.input_hash
                        WHERE q.window_id=w.id AND q.generation=w.generation AND q.state='COMPUTED'
                            AND q.binding_id=b.binding_id AND q.definition_set=o.definition_set
                            AND q.source_semantics=o.source_semantics AND q.coverage_policy=o.coverage_policy)''',
                (run_key, duration, reader.namespace)).fetchone()
            invalidated_latest = superseded[1] is not None and (maximum is None or superseded[1] > maximum)
            latest_start = superseded[1] if invalidated_latest else maximum
            durations.append(dict(duration=duration, first_start=first,
                first_interval_start=(schedule['start_tick'] or 0)//(duration*TICKS_PER_SECOND)*duration,
                horizon_end=((schedule['cutoff'] or observed) + duration*TICKS_PER_SECOND - 1) // (duration*TICKS_PER_SECOND)*duration,
                closed_through=observed // (duration*TICKS_PER_SECOND)*duration,
                latest_start=latest_start, latest=dict(latest[0]) if latest and not invalidated_latest else None,
                latest_state='REPROCESSING' if invalidated_latest else 'AVAILABLE' if latest else 'NO_PUBLISHED_RESULT',
                published=count, first_effective=minimum, reprocessing=superseded[0],
                ever_published_through=None if latest_start is None else latest_start + duration,
                contiguous=bool(count) and (maximum - minimum)//duration + 1 == count))
        runtime_row = db.execute('SELECT identity FROM business_runtime_binding WHERE singleton=1').fetchone()
        progress=[tuple(row) for row in db.execute('SELECT stream,sequence,digest,settled_ordinal,pending_digest '
            'FROM business_metadata_cursor WHERE run_key=? ORDER BY stream',(run_key,))]
        return dict(run_key=run_key, run=identity, schedule=schedule, participants=raw_schedule['participants'],
                    observed=observed, durations=durations,progress=progress,runtime=json.loads(runtime_row[0]) if runtime_row else None)


def pressure_metadata(duration, runtime_digest, source_profile):
    """Expose active calibration only for the frozen qualified definition."""
    from pathlib import Path
    from de.gold.pressure import PressureDefinition
    path = Path(__file__).parents[1] / 'gold/pressure_definitions/traffic_pressure_e2_stage_a_v1.json'
    definition = PressureDefinition(**json.loads(path.read_text()))
    approved = runtime_digest == definition.digest
    qualified = source_profile['status'] == 'VERIFIED'
    active = approved and qualified
    return dict(state='ACTIVE' if active else 'UNAVAILABLE' if approved else 'INACTIVE',
        reasonCode=None if active else 'SOURCE_PROFILE_UNQUALIFIED' if approved else 'PRESSURE_DEFINITION_UNAVAILABLE',
        version=definition.version if active else None, digest=definition.digest if active else None,
        applicability=source_profile, occupancyWeightPct=definition.occupancy_weight_pct if active else None,
        stoppedRatioWeightPct=100-definition.occupancy_weight_pct if active else None,
        moderateThreshold=definition.moderate_threshold if active else None,
        highThreshold=definition.high_for_duration(duration) if active else None,
        emptyPolicy=definition.empty_policy if active else None, occupancyMethod=definition.occupancy_method if active else None)


_METRIC_NAMES = dict(movingSpeed='moving_speed', stoppedRatio='stopped_ratio', observedLoad='observed_load',
    queueMean='queue_mean', queueP95='queue_p95', queueMax='queue_max', occupancyMean='occupancy_mean',
    pressureScore='pressure_score', highPressureCount='high_pressure_count')
_UNITS = dict(moving_speed='km/h', stopped_ratio='%', observed_load='vehicles', queue_mean='m', queue_p95='m',
    queue_max='m', occupancy_mean='%', pressure_score='points', high_pressure_count='intersections')


def run_identity_dto(key, identity):
    return dict(runKey=key, simulationRunId=identity['simulation_run_id'], runGeneration=identity['run_generation'],
        topologyDigest=identity['topology_digest'], manifestIdentity=identity['manifest_identity'], sourceNamespace='live')


def window_identity_dto(start, duration, lineage):
    if not lineage:
        return None
    return dict(startSec=start, endSec=start+duration, duration=duration, coreGeneration=lineage['generation'],
        resultId=lineage.get('result_id'), revision=lineage['revision'], scopeEpoch=lineage.get('epoch'),
        manifestHash=lineage['manifest_hash'], payloadHash=lineage['payload_hash'], workId=lineage['work_id'],
        inputHash=lineage['input_hash'], bindingId=lineage['binding_id'], populationDigest=lineage['population_digest'],
        metadataDigest=lineage['metadata_digest'], definitionSet=lineage['definition_set'],
        sourceSemantics=lineage['source_semantics'], coveragePolicy=lineage['coverage_policy'])


def timeline_dto(window, duration):
    state = window['state']
    allowed = {'PUBLISHED', 'REPROCESSING', 'PROCESSING', 'WAITING', 'MISSING_WINDOW', 'CONFLICTED_WINDOW',
               'TERMINAL_PARTIAL', 'PARTIAL_BOUNDARY', 'OUTSIDE_RUN', 'UNSUPPORTED_SCHEDULE'}
    return dict(startSec=window['start'], endSec=window['start']+duration, state=state if state in allowed else 'PROCESSING',
        reasonCode=None if state == 'PUBLISHED' else window.get('reason',state), goldState=window.get('reason') or state,
        publication=window_identity_dto(window['start'], duration, window.get('lineage') or window.get('identity')))


def definition_dto(pressure):
    return dict(definitionSet='stage_a_verified_v2', sourceSemantics='silver_observation_metadata_v1',
                coveragePolicy='isolated_strict_v1', pressure=pressure)


def context_dto(window, node=None):
    from de.gold_runtime.business_reader import _known_context
    rows = [r for r in window.get('rows', []) if r['grain'] == 'intersection' and (node is None or r['intersection'] == node)]
    row = rows[0] if len(rows) == 1 else {}
    context = row.get('traffic_context') or {}
    signature = _known_context(window, node)
    mixed = any(len((r.get('traffic_context') or {}).get(k, {})) > 1 for r in rows for k in ('scenario_samples', 'control_samples'))
    return dict(status='KNOWN' if signature else 'MIXED' if mixed else 'UNKNOWN',
        signature=canonical_hash(signature) if signature else None,
        scenarioSamples=context.get('scenario_samples', {}), controlSamples=context.get('control_samples', {}),
        expected=row.get('time_slots'), valid=min(sum(context.get('scenario_samples', {}).values()),
            sum(context.get('control_samples', {}).values())) if context else None,
        incidentObservedCount=context.get('incident_slots'), spillbackValidCount=context.get('spillback_slots'),
        spillbackDetectedCount=context.get('spillback_detected_slots'), evidenceKind='WINDOW_SAMPLES')


def metric_dto(row, name, window, pressure):
    from de.gold_runtime.business_reader import metric_status
    item = metric_status(row or {}, name)
    reason = None
    if window['state'] != 'PUBLISHED':
        item = dict(value=None, status='UNAVAILABLE')
        reason = window.get('reason') or window['state']
    elif name in ('pressure_score', 'high_pressure_count') and pressure['state'] != 'ACTIVE':
        item = dict(value=None, status='CALIBRATION_REQUIRED' if pressure['state'] == 'INACTIVE' else 'UNAVAILABLE')
        reason = pressure['reasonCode']
    status = item['status'] if item['status'] in ('OK', 'NOT_APPLICABLE', 'UNAVAILABLE', 'CALIBRATION_REQUIRED') else 'UNAVAILABLE'
    methods = []
    required_method={'queue_p95':'queue','queue_mean':'queue','queue_max':'queue',
        'occupancy_mean':'occupancy','pressure_score':'occupancy','high_pressure_count':'occupancy'}.get(name)
    for method, scopes in (row or {}).get('measurement_methods', {}).items():
        if method!=required_method:
            continue
        for method_name, scope in scopes:
            methods.append(dict(method=method_name, scopeDigest=scope))
    return dict(value=item.get('value'), unit=_UNITS[name], status=status,
        reasonCode=reason or (None if status == 'OK' else item['status']), expected=item.get('expected'), valid=item.get('valid'),
        severity=item.get('severity') if pressure['state'] == 'ACTIVE' else None,
        definitionRef='stage_a_verified_v2/' + name, measurementMethods=methods)


def run_summary_dto(snapshot, source_profile):
    schedule = snapshot['schedule']
    lifecycle = schedule['lifecycle']
    return dict(run_identity_dto(snapshot['run_key'], snapshot['run']),
        lifecycle=lifecycle if lifecycle in ('REGISTERED','RUNNING','PAUSED','ENDED','ABORTED') else 'UNKNOWN',
        sourceLifecycleRaw=lifecycle, sourceStartTick=schedule['start_tick'], sourceObservedThroughTick=snapshot['observed'],
        cutoffTick=schedule['cutoff'], ticksPerSecond=TICKS_PER_SECOND,
        sourceFinality='TERMINAL' if schedule['cutoff'] is not None else 'OPEN',
        participantCount=len(snapshot['participants']), approachCount=sum(len(p['directions']) for p in snapshot['participants']),
        participants=[dict(p, displayName=None) for p in snapshot['participants']], scheduleId=schedule['schedule_id'],
        sourceProfile=source_profile, qualitySummary=dict(status='METADATA_ONLY', physicalVerification='NOT_CHECKED'),
        durations=[dict(duration=d['duration'], supported=True, firstAlignedStartSec=d['first_start'],
            closedThroughSec=d['closed_through'], firstEffectiveStartSec=d['first_effective'],
            latestEffective=window_identity_dto(d['latest']['start'], d['duration'], d['latest']) if d['latest'] else None,
            latestSelectionState=d['latest_state'], everPublishedThroughSec=d['ever_published_through'],
            publishedWindowCount=d['published'], reprocessingWindowCount=d['reprocessing'],
            availableExtentIsContiguous=d['contiguous'], physicalVerification='NOT_CHECKED') for d in snapshot['durations']])


def overview_dto(plan, run_summary, pressure):
    """Project verified Gold into the API contract without changing formulas."""
    from de.gold_runtime.business_reader import historical_trend, compare_adjacent, summarize_persistence
    validate_pressure_identity(plan,pressure)
    selector = plan['selector']
    duration = selector.duration
    by_start = {w['start']: w for w in plan['windows']}
    selected = by_start[selector.selected_start]
    prior = by_start.get(selector.selected_start-duration)
    selection = dict(run=plan['run'], duration=duration, windows=plan['windows'])
    ranged = [w for w in plan['windows'] if selector.from_sec <= w['start'] < selector.to_sec]
    nodes = [p['intersectionId'] for p in run_summary['participants']]
    def find(window, grain, node=None, direction=None):
        return next((r for r in window.get('rows', []) if (r['grain'], r['intersection'], r['direction']) == (grain,node,direction)), {})
    def ref(value):
        return dict(intersectionId=value[0], directionId=value[1]) if value else None
    def metric(window, name, grain='network', node=None, direction=None):
        return metric_dto(find(window,grain,node,direction), name, window, pressure)
    def delta(name, grain='network', node=None):
        pair = dict(selection, windows=([prior] if prior else [])+[selected])
        points = historical_trend(pair, metric=name, grain=grain, intersection=node, with_identity=True)
        values = compare_adjacent(points, duration)
        result = values[0] if values else {}
        current = metric(selected,name,grain,node)
        previous = metric(prior,name,grain,node) if prior else None
        status = result.get('status', 'NO_PREVIOUS_WINDOW' if selector.selected_start == 0 else 'PREVIOUS_UNAVAILABLE')
        if current['status'] != 'OK':
            status = 'CURRENT_UNAVAILABLE'
        elif prior and previous['status'] != 'OK':
            status = 'PREVIOUS_UNAVAILABLE'
        absolute = result.get('absolute') if status == 'OK' else None
        relative = result.get('relative_pct') if status == 'OK' else None
        if status == 'UNAVAILABLE':
            status = 'PREVIOUS_UNAVAILABLE'
        return dict(previousStartSec=prior['start'] if prior else None,
            previousPublication=timeline_dto(prior,duration)['publication'] if prior else None,
            absolute=absolute, absoluteUnit='pp' if name == 'stopped_ratio' else _UNITS[name], relativePct=relative,
            status=status, relativeStatus='OK' if relative is not None else 'ZERO_BASELINE' if absolute is not None else 'UNAVAILABLE')
    network = find(selected,'network')
    kpis = {}
    for public, name in _METRIC_NAMES.items():
        if name not in ('moving_speed','stopped_ratio','queue_p95','high_pressure_count'):
            continue
        kpis[public] = dict(metric(selected,name), delta=delta(name),
            highIntersectionIds=(network.get('high_pressure_count') or {}).get('high_intersections')
                if name == 'high_pressure_count' and pressure['state']=='ACTIVE' and metric(selected,name)['status']=='OK' else None,
            worstQueueDirection=ref(network.get('worst_queue_direction')) if name=='queue_p95' else None)
    heatmap, trends, persistence, ranking = [], [], [], []
    for node in nodes:
        cells = []
        for window in ranged:
            row = find(window,'intersection',node)
            score = metric(window,'pressure_score','intersection',node)
            context = context_dto(window,node)
            heatmap.append(dict(intersectionId=node,startSec=window['start'],endSec=window['start']+duration,
                windowState=timeline_dto(window,duration)['state'],pressure=score,
                worstPressureDirection=ref(row.get('worst_pressure_direction')) if pressure['state']=='ACTIVE' else None,
                publication=timeline_dto(window,duration)['publication'],context=context))
            enriched = historical_trend(dict(selection,windows=[window]),metric='pressure_score',grain='intersection',
                                        intersection=node,with_identity=True)[0]
            cells.append(dict(start=window['start'], value=score['value'],status=score['status'],severity=score['severity'],
                              definition=enriched['definition'],context_key=enriched['context_key']))
        stats = summarize_persistence(cells,duration)
        persistence.append(dict(intersectionId=node,status=stats['status'] if pressure['state']=='ACTIVE' else 'UNAVAILABLE',
            expected=len(cells),valid=stats.get('valid',0),observedHigh=stats.get('observed_high',0),
            highShare=stats.get('high_share'),longestObservedStreak=stats.get('longest_streak',0),
            currentObservedStreak=stats.get('current_streak',0),firstHighStartSec=stats.get('first_high_start'),
            peak=stats.get('peak'),peakStartSec=stats.get('peak_start'),segments=[]))
        row = find(selected,'intersection',node)
        pressure_ref = row.get('worst_pressure_direction') if pressure['state']=='ACTIVE' else None
        diagnostics = find(selected,'direction',*pressure_ref) if pressure_ref else None
        prefix = [c for c in cells if c['start'] <= selector.selected_start]
        inside = selector.from_sec <= selector.selected_start < selector.to_sec
        streak = summarize_persistence(prefix,duration) if inside and pressure['state']=='ACTIVE' else {}
        selected_score=metric(selected,'pressure_score','intersection',node)
        selected_context=context_dto(selected,node)
        streak_status=('OUTSIDE_ANALYSIS_RANGE' if not inside else 'UNAVAILABLE'
            if pressure['state']!='ACTIVE' or selected_score['status']!='OK' else 'CONTEXT_UNKNOWN'
            if selected_context['status']!='KNOWN' else 'INCOMPATIBLE_DEFINITION'
            if streak.get('status')=='INCOMPATIBLE_DEFINITION' else 'OK')
        streak_value=streak.get('current_streak') if streak_status=='OK' else None
        first_start=next(d['firstAlignedStartSec'] for d in run_summary['durations'] if d['duration']==duration)
        ranking.append(dict(intersectionId=node,rank=None,score=metric(selected,'pressure_score','intersection',node),
            pressureDelta=delta('pressure_score','intersection',node),worstPressureDirection=ref(pressure_ref),
            worstQueueDirection=ref(row.get('worst_queue_direction')),
            worstPressureMetrics={key:metric_dto(diagnostics,_METRIC_NAMES[key],selected,pressure)
                for key in ('movingSpeed','stoppedRatio','queueP95','occupancyMean')} if diagnostics else None,
            context=selected_context,currentHighStreak=dict(value=streak_value,status=streak_status,
                fromSec=selector.selected_start-(streak_value-1)*duration if streak_value else None,
                toSec=selector.selected_start+duration if streak_value else None,
                lowerBound=bool(streak_value and prefix and streak_value==len(prefix)
                    and first_start is not None and selector.from_sec>first_start))))
    ranking.sort(key=lambda r:(r['score']['value'] is None,-(r['score']['value'] or 0),r['intersectionId']))
    for index,row in enumerate(ranking,1):
        row['rank'] = index if row['score']['status']=='OK' else None
    for grain,node,names in [('network',None,['movingSpeed','stoppedRatio','observedLoad','queueP95','highPressureCount'])] + [
            ('intersection',node,['movingSpeed','stoppedRatio','observedLoad','queueP95']) for node in nodes]:
        for name in names:
            trends.append(dict(grain=grain,intersectionId=node,directionId=None,metricKey=name,
                points=[dict(startSec=w['start'],endSec=w['start']+duration,windowState=timeline_dto(w,duration)['state'],
                    metric=metric(w,_METRIC_NAMES[name],grain,node),publication=timeline_dto(w,duration)['publication'],
                    definitionRef='stage_a_verified_v2/'+_METRIC_NAMES[name],context=context_dto(w,node)) for w in ranged]))
    slots = []
    for window in plan['windows']:
        for node,unique,missing,waiting,conflicted,invalid in window.get('slot_states',[]):
            slots.append(dict(intersectionId=node,startSec=window['start'],expected=unique+missing+waiting+conflicted+invalid,
                unique=unique,missing=missing,waiting=waiting,conflicted=conflicted,invalid=invalid))
    markers = []
    for left,right in zip(ranged,ranged[1:]):
        if right['start']-left['start'] != duration:
            continue
        for node in nodes:
            before,after = context_dto(left,node),context_dto(right,node)
            if before['status']=='KNOWN' and after['status']=='KNOWN' and before['signature']!=after['signature']:
                markers.append(dict(intersectionId=node,startSec=right['start'],endSec=right['start']+duration,
                                    kind='OBSERVED_WINDOW_CHANGE',before=before,after=after))
    return dict(run=run_summary,duration=duration,mode=selector.mode,selected=timeline_dto(selected,duration),
        selectionState='AVAILABLE' if selected['state']=='PUBLISHED' else 'REPROCESSING' if selected['state']=='REPROCESSING' else 'NO_PUBLISHED_RESULT',
        selectedOutsideAnalysisRange=not selector.from_sec <= selector.selected_start < selector.to_sec,
        definition=definition_dto(pressure),kpis=kpis,ranking=dict(status='AVAILABLE' if ranking and all(r['rank'] for r in ranking)
            else 'INCOMPLETE_COVERAGE' if pressure['state']=='ACTIVE' else 'CALIBRATION_REQUIRED'
            if pressure['state']=='INACTIVE' else 'SOURCE_PROFILE_UNQUALIFIED',
            rankScope='FULL_POPULATION' if all(r['rank'] for r in ranking) else 'KNOWN_SUBSET',rows=ranking),
        timeline=[timeline_dto(w,duration) for w in ranged],heatmap=heatmap,trends=trends,
        persistence=dict(summaryScope='FULL_ANALYSIS_RANGE',fromSec=selector.from_sec,toSec=selector.to_sec,
                         rows=persistence if pressure['state']=='ACTIVE' else []),
        contextMarkers=markers,quality=dict(status='UNAVAILABLE' if not any(w['state']=='PUBLISHED' for w in plan['windows'])
            else 'COMPLETE' if all(w['state']=='PUBLISHED' for w in plan['windows']) and all(
                k['status'] in ('OK','NOT_APPLICABLE') for k in kpis.values()) else 'PARTIAL',
            physicalVerification='VERIFIED' if any(w['state']=='PUBLISHED' for w in plan['windows']) else 'NO_EFFECTIVE_ROWS',
            missingWindows=sum(w['state'] not in ('PUBLISHED','REPROCESSING') for w in ranged),
            reprocessingWindows=sum(w['state']=='REPROCESSING' for w in ranged),slotStates=slots))


def intersection_dto(plan, run_summary, pressure, node):
    """Topology-backed P0 detail from exactly the verified Overview plan."""
    validate_pressure_identity(plan,pressure)
    selector = plan['selector']
    participant = next((p for p in run_summary['participants'] if p['intersectionId']==node),None)
    if participant is None:
        raise LookupError('Unknown intersection')
    duration = selector.duration
    selected = next(w for w in plan['windows'] if w['start']==selector.selected_start)
    parent = next((r for r in selected['rows'] if r['grain']=='intersection' and r['intersection']==node),{})
    ranged = [w for w in plan['windows'] if selector.from_sec <= w['start'] < selector.to_sec]
    def find(window,direction):
        return next((r for r in window['rows'] if (r['grain'],r['intersection'],r['direction'])==('direction',node,direction)),{})
    directions, trends = [], []
    metrics = {k:v for k,v in _METRIC_NAMES.items() if k!='highPressureCount'}
    for direction in participant['directions']:
        row = find(selected,direction)
        directions.append(dict(directionId=direction,metrics={k:metric_dto(row,v,selected,pressure) for k,v in metrics.items()},
            isWorstPressure=(parent.get('worst_pressure_direction')==[node,direction])
                if parent.get('worst_pressure_direction') and pressure['state']=='ACTIVE' else None,
            isWorstQueue=parent.get('worst_queue_direction')==[node,direction] if parent.get('worst_queue_direction') else None))
        for public,name in metrics.items():
            trends.append(dict(grain='direction',intersectionId=node,directionId=direction,metricKey=public,
                points=[dict(startSec=w['start'],endSec=w['start']+duration,windowState=timeline_dto(w,duration)['state'],
                    metric=metric_dto(find(w,direction),name,w,pressure),publication=timeline_dto(w,duration)['publication'],
                    definitionRef='stage_a_verified_v2/'+name,context=context_dto(w,node)) for w in ranged]))
    return dict(run=run_identity_dto(selector.run_key,plan['run']),duration=duration,selected=timeline_dto(selected,duration),
        definition=definition_dto(pressure),intersectionId=node,directions=participant['directions'],selectedDirections=directions,
        timeline=[timeline_dto(w,duration) for w in ranged],trends=trends,context=context_dto(selected,node))


def validate_pressure_identity(plan,pressure):
    if pressure['state']=='ACTIVE':
        for window in plan['windows']:
            for row in window.get('rows',[]):
                if (row.get('pressure_definition_digest'),row.get('pressure_definition_version'))!=(pressure['digest'],pressure['version']):
                    raise DivergentResult('Stored Pressure identity differs from approved runtime definition')


def empty_overview_dto(run_summary, duration, mode, pressure, *, node=None):
    """A run without a selected publication is an explicit successful domain state."""
    dummy=dict(state='NO_PUBLISHED_RESULT',rows=[])
    def missing(name):
        return metric_dto({},name,dummy,pressure)
    context=context_dto(dummy)
    if node is not None:
        participant=next((p for p in run_summary['participants'] if p['intersectionId']==node),None)
        if participant is None:
            raise LookupError('Unknown intersection')
        return dict(run={k:run_summary[k] for k in ('runKey','simulationRunId','runGeneration','topologyDigest',
            'manifestIdentity','sourceNamespace')},duration=duration,selected=None,definition=definition_dto(pressure),
            intersectionId=node,directions=participant['directions'],selectedDirections=[dict(directionId=d,
                metrics={k:missing(v) for k,v in _METRIC_NAMES.items() if k!='highPressureCount'},
                isWorstPressure=None,isWorstQueue=None) for d in participant['directions']],timeline=[],trends=[],context=context)
    def delta(name):
        return dict(previousStartSec=None,previousPublication=None,absolute=None,
            absoluteUnit='pp' if name=='stopped_ratio' else _UNITS[name],relativePct=None,
            status='CURRENT_UNAVAILABLE',relativeStatus='UNAVAILABLE')
    return dict(run=run_summary,duration=duration,mode=mode,selectionState='NO_PUBLISHED_RESULT',selected=None,
        selectedOutsideAnalysisRange=False,definition=definition_dto(pressure),
        kpis={key:dict(missing(name),delta=delta(name),highIntersectionIds=None,worstQueueDirection=None)
            for key,name in _METRIC_NAMES.items() if name in ('moving_speed','stopped_ratio','queue_p95','high_pressure_count')},
        ranking=dict(status='UNAVAILABLE',rankScope='KNOWN_SUBSET',rows=[dict(intersectionId=p['intersectionId'],rank=None,
            score=missing('pressure_score'),pressureDelta=delta('pressure_score'),worstPressureDirection=None,
            worstQueueDirection=None,worstPressureMetrics=None,context=context,
            currentHighStreak=dict(value=None,status='UNAVAILABLE',fromSec=None,toSec=None,lowerBound=False))
            for p in run_summary['participants']]),timeline=[],heatmap=[],trends=[],
        persistence=dict(summaryScope='FULL_ANALYSIS_RANGE',fromSec=None,toSec=None,rows=[]),contextMarkers=[],
        quality=dict(status='UNAVAILABLE',physicalVerification='NO_EFFECTIVE_ROWS',missingWindows=0,reprocessingWindows=0,slotStates=[]))
