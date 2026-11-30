"""Transport orchestration; Gold owns selection and every metric projection."""
from contextlib import contextmanager
from datetime import datetime, timezone
import threading
import time
import logging
from concurrent.futures import Future

from de.gold_runtime.business_clickhouse import IsolatedClickHouseRows
from de.gold_runtime.business_reader import GoldReader, StaleGoldSelection
from de.gold_runtime.business_selection import (CompositeGoldQuery, Selection, definition_dto, intersection_dto,
    overview_dto, pressure_metadata, run_identity_dto, run_snapshot, run_summary_dto, timeline_dto,empty_overview_dto,check_deadline)
from de.gold_serving.admission import ServingBusy
from de.gold_serving.errors import ServingError
from de.gold_serving.sessions import Sessions, Tokens
from de.silver.incremental_contract import canonical_bytes, canonical_hash


def header(request_id):
    return dict(contractVersion='gold-serving-v1',requestId=request_id,
                verifiedAt=datetime.now(timezone.utc).isoformat().replace('+00:00','Z'))


class Clients:
    def __init__(self):
        self.lock = threading.Lock()
        self.slots = [(None,None),(None,None)]
        self.busy = set()
        self.closed = False

    @contextmanager
    def borrow(self, entry):
        with self.lock:
            slot = next((i for i in range(2) if i not in self.busy),None)
            if self.closed or slot is None:
                raise ServingBusy('All Gold clients are in use')
            self.busy.add(slot)
        try:
            key,client = self.slots[slot]
            if key != entry.run_key or client is None:
                if client is not None:
                    client.close()
                self.slots[slot] = (None,None)
                try:
                    client = entry.connect()
                except TimeoutError:
                    raise
                except OSError:
                    raise ServingError(503,'GOLD_CLICKHOUSE_UNAVAILABLE','Physical Gold unavailable.',retryable=True) from None
                self.slots[slot] = (entry.run_key,client)
            yield client
        except BaseException as error:
            _,client = self.slots[slot]
            self.slots[slot] = (None,None)
            if client is not None:
                client.close()
            from de.gold_serving.errors import physical_failure
            failure=physical_failure(error)
            if failure is not None:
                raise failure from None
            from clickhouse_connect.driver.exceptions import ClickHouseError
            if not isinstance(error,TimeoutError) and isinstance(error,(ClickHouseError,ConnectionError)):
                raise ServingError(503,'GOLD_CLICKHOUSE_UNAVAILABLE','Physical Gold unavailable.',retryable=True) from None
            raise
        finally:
            with self.lock:
                self.busy.remove(slot)
                if self.closed:
                    _,client=self.slots[slot]
                    self.slots[slot]=(None,None)
                    if client is not None:
                        client.close()

    def close(self):
        with self.lock:
            self.closed = True
            for i,(_,client) in enumerate(self.slots):
                if i not in self.busy and client is not None:
                    client.close()
                    self.slots[i] = (None,None)


class RegisteredReader(GoldReader):
    def __init__(self, entry, physical):
        self.entry = entry
        entry.validate_authority()
        super().__init__(entry.checkpoint,physical)

    def _connection(self):
        self.entry.validate_authority()
        return super()._connection()


class GoldService:
    def __init__(self, registry, cursor_key):
        self.registry = registry
        self.tokens = Tokens(cursor_key)
        self.sessions = Sessions(self.tokens)
        self.clients = Clients()
        self.queries = {}
        self.lock = threading.Lock()
        self.inflight = {}

    @staticmethod
    def resource_guard():
        import psutil
        if psutil.virtual_memory().available<1024**3:
            raise ServingError(429,'GOLD_SERVING_BUSY','Gold serving memory floor reached.',retryable=True)

    def entry(self, key):
        entry = self.registry.entries.get(key)
        if entry is None:
            raise ServingError(404,'RUN_NOT_FOUND','Historical run is not registered.')
        return entry

    def query(self, key, physical=None):
        entry = self.entry(key)
        profile = entry.qualification()
        # Metadata queries are kept separate from caller-owned physical clients.
        if physical is not None:
            return CompositeGoldQuery(RegisteredReader(entry,physical),applicability_identity=[self.registry.version,profile],
                                      resource_guard=self.resource_guard)
        with self.lock:
            if key not in self.queries:
                self.queries[key] = CompositeGoldQuery(RegisteredReader(entry,None))
            query = self.queries[key]
            query.applicability_identity = [self.registry.version,profile]
        return query

    def summary(self, key,*,deadline=None):
        deadline=time.monotonic()+2 if deadline is None else deadline
        entry = self.entry(key)
        snapshot = run_snapshot(RegisteredReader(entry,None),key,deadline=deadline)
        profile = entry.qualification()
        return snapshot,run_summary_dto(snapshot,profile)

    def catalog(self, limit, cursor, request_id):
        deadline=time.monotonic()+2
        after = ''
        if cursor:
            fields = self.tokens.verify(cursor)
            if set(fields) != {'kind','registry','after','expires'} or fields['kind']!='catalog':
                raise ServingError(400,'INVALID_CURSOR','Invalid catalog cursor.')
            if fields['registry']!=self.registry.version:
                raise ServingError(409,'STALE_CURSOR','Registry changed; reload catalog.')
            if time.time()>=fields['expires']:
                raise ServingError(410,'SELECTION_EXPIRED','Catalog cursor expired.')
            after = fields['after']
        # Validate every configured authority even when it is outside this page.
        all_runs = [(key,self.summary(key,deadline=deadline)[1]) for key in sorted(self.registry.entries)]
        selected = [(key,value) for key,value in all_runs if key>after]
        page = selected[:limit]
        next_cursor = self.tokens.sign(dict(kind='catalog',registry=self.registry.version,after=page[-1][0],
            expires=int(time.time())+60)) if len(selected)>limit else None
        return dict(header(request_id),items=[v for _,v in page],nextCursor=next_cursor,registryVersion=self.registry.version)

    def run_detail(self, key, request_id):
        snapshot,summary = self.summary(key)
        actual=(snapshot['runtime'] or {}).get('pressure_definition')
        pressure = pressure_metadata(60,actual if actual==self.entry(key).pressure_digest else None,summary['sourceProfile'])
        return dict(header(request_id),run=summary,definition=definition_dto(pressure))

    def resolve(self, query,*,deadline=None):
        snapshot,summary = self.summary(query.run_key,deadline=deadline)
        duration = next(d for d in snapshot['durations'] if d['duration']==query.duration)
        selector = query.resolve(latest_start=duration['latest_start'],first_start=duration['first_start'],
                                 horizon_end=duration['horizon_end'],first_interval_start=duration['first_interval_start'])
        actual=(snapshot['runtime'] or {}).get('pressure_definition')
        pressure = pressure_metadata(query.duration,actual if actual==self.entry(query.run_key).pressure_digest else None,summary['sourceProfile'])
        return selector,snapshot,summary,pressure

    def publication(self, query,*,deadline=None):
        deadline=time.monotonic()+2 if deadline is None else deadline
        check_deadline(deadline)
        selector,snapshot,summary,pressure = self.resolve(query,deadline=deadline)
        anchor_absent=selector is None
        if selector is None and query.range=='CUSTOM':
            selector=Selection(query.run_key,query.duration,query.from_sec,query.from_sec,query.to_sec,'HISTORICAL')
        plan = self.query(query.run_key).snapshot(selector,deadline=deadline) if selector else None
        if plan is not None:
            plan['anchor_absent']=anchor_absent
            qualified=self.entry(query.run_key).qualification()
            if qualified!=summary['sourceProfile']:
                raise ServingError(409,'SELECTION_CHANGED','Source applicability changed during metadata validation.')
            actual=(plan['metadata']['runtime'] or {}).get('pressure_definition')
            pressure=pressure_metadata(query.duration,actual if actual==self.entry(query.run_key).pressure_digest else None,qualified)
        fingerprint = plan['fingerprint'] if plan else canonical_hash([self.registry.version,
            {k:v for k,v in vars(query).items() if k not in ('publication_token','page_size')},
            snapshot['run'],summary['sourceLifecycleRaw'],summary['sourceFinality'],summary['cutoffTick'],pressure])
        condition = self.tokens.fingerprint_token(query.run_key,fingerprint)
        duration = next(d for d in snapshot['durations'] if d['duration']==query.duration)
        latest = (dict(start=duration['latest_start'],state='PUBLISHED' if duration['latest'] else 'REPROCESSING',
                       identity=duration['latest']) if duration['latest_start'] is not None else None)
        if plan:
            latest_header=plan['metadata']['latest']
            latest=(dict(start=latest_header['start'],state=latest_header.get('state','PUBLISHED'),
                         identity=latest_header if 'result_id' in latest_header else None) if latest_header else None)
        schedule=plan['metadata']['schedule'] if plan else snapshot['schedule']
        selected = next(w for w in plan['windows'] if w['start']==selector.selected_start) if plan and not anchor_absent else None
        state = selected['state'] if selected else 'NO_PUBLISHED_RESULT'
        data = dict(contractVersion='gold-serving-v1',run=run_identity_dto(query.run_key,snapshot['run']),duration=query.duration,
            mode=query.mode,selectionState='AVAILABLE' if state=='PUBLISHED' else 'REPROCESSING' if state=='REPROCESSING' else 'NO_PUBLISHED_RESULT',
            selected=timeline_dto(selected,query.duration) if selected else None,
            analysis=dict(fromSec=selector.from_sec if selector else query.from_sec,toSec=selector.to_sec if selector else query.to_sec,
                expectedWindows=(selector.to_sec-selector.from_sec)//query.duration if selector else
                (query.to_sec-query.from_sec)//query.duration if query.range=='CUSTOM' else 0),
            latest=timeline_dto(latest,query.duration) if latest else None,publicationToken=condition,
            selectionFence=plan['metadata']['auditFence'] if plan else fingerprint,
            progress={name:next((canonical_hash(c) for c in (plan['metadata']['progress'] if plan else snapshot['progress'])
                if c[0]==stream),None) for name,stream in [('scheduleCursor','SCHEDULE'),('measurementCursor','MEASUREMENT')]},
            sourceLifecycle=schedule['lifecycle'],sourceFinality='TERMINAL' if schedule['cutoff'] is not None else 'OPEN',
            sourceObservedThroughTick=plan['metadata']['observed'] if plan else snapshot['observed'],cutoffTick=schedule['cutoff'],
            definition=definition_dto(pressure),physicalVerification='NOT_CHECKED')
        return data,'"'+canonical_hash(dict(status=200,data=data,message='Success'))+'"',plan,summary,pressure

    def overview(self, query, request_id):
        if isinstance(query,str):
            return self._overview(query,request_id)
        key=canonical_hash(vars(query))
        with self.lock:
            future=self.inflight.get(key)
            owner=future is None
            if owner:
                future=Future()
                self.inflight[key]=future
        if not owner:
            result=future.result(timeout=8)
            return dict(result,requestId=request_id)
        try:
            result=self._overview(query,request_id)
            future.set_result(result)
            return result
        except BaseException as error:
            future.set_exception(error)
            raise
        finally:
            with self.lock:
                self.inflight.pop(key,None)

    def _overview(self, query, request_id):
        deadline=time.monotonic()+8
        if isinstance(query,str):
            fields,value = self.sessions.get(query,kind='page')
            return self.cached_page(fields,value,request_id,deadline=deadline)
        metadata,_,plan,summary,pressure = self.publication(query,deadline=deadline)
        if query.publication_token and query.publication_token!=metadata['publicationToken']:
            raise ServingError(409,'SELECTION_CHANGED','Selection changed; reload metadata.')
        if plan is None or plan.get('anchor_absent'):
            value=dict(empty=True,query=vars(query),summary=summary,pressure=pressure,publication=metadata,
                       gapPlan=dict(plan,selector=vars(plan['selector'])) if plan else None)
            handle=self.sessions.put(value,scope=query.run_key,fingerprint=metadata['publicationToken'],page_size=query.page_size)
            fields,value=self.sessions.get(handle)
            return self.empty_page(fields,value,request_id,deadline=deadline)
        selector = plan['selector']
        diagnostics=dict(requestId=request_id,duration=query.duration,
            analysisWindows=(selector.to_sec-selector.from_sec)//selector.duration,
            physicalDataQueries=0,rawRows=0,rawPayloadBytes=0,physicalDataSeconds=0.0)
        class MeasuredClient:
            def __init__(self,client): self.client=client
            def query(self,*args,**kwargs):
                started=time.perf_counter()
                try:
                    result=self.client.query(*args,**kwargs)
                    rows=result.result_rows
                    diagnostics['rawRows']+=len(rows)
                    diagnostics['rawPayloadBytes']+=sum(row[2] for row in rows)
                    return result
                finally:
                    diagnostics['physicalDataQueries']+=1
                    diagnostics['physicalDataSeconds']+=time.perf_counter()-started
        with self.clients.borrow(self.entry(query.run_key)) as client:
            physical = IsolatedClickHouseRows(MeasuredClient(client),self.entry(query.run_key).target['database'],max_query_seconds=1)
            gold_query=self.query(query.run_key,physical)
            current = gold_query.read(selector,expected_fingerprint=plan['fingerprint'],deadline=deadline)
            diagnostics.update(gold_query.diagnostics)
        import psutil
        memory=psutil.Process().memory_info()
        diagnostics.update(processRss=memory.rss,processLifetimePeakRss=getattr(memory,'peak_wset',None))
        logging.getLogger('gold_serving').info('gold_query %s',diagnostics)
        stored = dict(plan=dict(current,selector=vars(selector)),summary=summary,pressure=pressure,
                      publication=metadata,requestId=request_id)
        selection_token = self.sessions.put(stored,scope=query.run_key,fingerprint=current['fingerprint'],page_size=query.page_size)
        stored['selectionToken'] = selection_token
        # Token is outside the immutable stored value; it is reproducible from
        # authenticated session fields on subsequent page/detail requests.
        fields,_ = self.sessions.get(selection_token)
        fields['offset']=0
        return self.cached_page(fields,stored,request_id,deadline=deadline)

    def cached_page(self, fields, value, request_id, node=None,*,deadline=None):
        deadline=time.monotonic()+8 if deadline is None else deadline
        check_deadline(deadline)
        if value.get('empty'):
            return self.empty_page(fields,value,request_id,node=node,deadline=deadline)
        selector = Selection(**value['plan']['selector'])
        current = self.query(selector.run_key).snapshot(selector,deadline=deadline)
        if current['fingerprint']!=fields['fingerprint']:
            raise ServingError(409,'STALE_CURSOR','Selection changed; discard all pages.')
        with self.clients.borrow(self.entry(selector.run_key)) as client:
            if not client.ping():
                raise ConnectionError('Physical Gold unavailable')
        plan = dict(value['plan'],selector=selector)
        result = intersection_dto(plan,value['summary'],value['pressure'],node) if node else overview_dto(plan,value['summary'],value['pressure'])
        selection_fields = {k:v for k,v in fields.items() if k not in ('offset','intersection')}
        selection_fields['kind']='selection'
        selection_token = self.tokens.sign(selection_fields)
        offset,size = fields.get('offset',0),fields['pageSize']
        count = (selector.to_sec-selector.from_sec)//selector.duration
        if offset>=count:
            raise ServingError(400,'INVALID_CURSOR','Page offset lies outside the selection.')
        starts = {w['startSec'] for w in result['timeline'][offset:offset+size]}
        result['timeline']=result['timeline'][offset:offset+size]
        if not node:
            result['heatmap']=[c for c in result['heatmap'] if c['startSec'] in starts]
        for series in result['trends']:
            series['points']=[p for p in series['points'] if p['startSec'] in starts]
        next_cursor=self.sessions.page_token(selection_token,offset+size,intersection=node) if offset+size<count else None
        result.update(header(request_id),selectionToken=selection_token,selectionFence=current['metadata']['auditFence'],
            analysis=dict(fromSec=selector.from_sec,toSec=selector.to_sec,expectedWindows=count,pageOffset=offset,
                pageSize=size,returnedWindows=len(starts),pageComplete=offset+size>=count,nextCursor=next_cursor))
        if not node:
            result.update(latest=value['publication']['latest'],publicationToken=value['publication']['publicationToken'],
                          expiresAt=datetime.fromtimestamp(fields['expires'],timezone.utc).isoformat().replace('+00:00','Z'))
        if len(canonical_bytes(result))>512*1024:
            from de.gold_runtime.business_selection import QueryBudgetExceeded
            raise QueryBudgetExceeded('Encoded response page exceeds 512 KiB')
        # Final whole-selector check after slicing/projection and health access.
        if self.query(selector.run_key).snapshot(selector,deadline=deadline)['fingerprint']!=fields['fingerprint']:
            raise ServingError(409,'STALE_CURSOR','Selection changed before response.')
        return result

    def empty_page(self,fields,value,request_id,node=None,*,deadline=None):
        deadline=time.monotonic()+8 if deadline is None else deadline
        from de.gold_serving.selectors import Query
        query=Query(**value['query'])
        current,_,plan,_,_=self.publication(query,deadline=deadline)
        if current['publicationToken']!=fields['fingerprint']:
            raise ServingError(409,'STALE_CURSOR','Selection changed; reload metadata.')
        result=empty_overview_dto(value['summary'],query.duration,query.mode,value['pressure'],node=node)
        count=current['analysis']['expectedWindows']
        offset,size=fields.get('offset',0),fields['pageSize']
        if offset and offset>=count:
            raise ServingError(400,'INVALID_CURSOR','Page offset lies outside selection.')
        selection_fields={k:v for k,v in fields.items() if k not in ('offset','intersection')}
        selection_fields['kind']='selection'
        selection_token=self.tokens.sign(selection_fields)
        if plan:
            gaps=dict(plan,windows=[dict(start=w['start'],duration=query.duration,state=w['state'],reason=w.get('reason'),rows=[])
                for w in plan['windows']])
            charts=intersection_dto(gaps,value['summary'],value['pressure'],node) if node else overview_dto(
                gaps,value['summary'],value['pressure'])
            result['timeline']=charts['timeline'][offset:offset+size]
            starts={w['startSec'] for w in result['timeline']}
            result['trends']=charts['trends']
            for series in result['trends']:
                series['points']=[p for p in series['points'] if p['startSec'] in starts]
            if not node:
                result['heatmap']=[c for c in charts['heatmap'] if c['startSec'] in starts]
                result['persistence']=charts['persistence']
                result['quality']=charts['quality']
        result.update(header(request_id),selectionToken=selection_token,selectionFence=current['selectionFence'],
            analysis=dict(current['analysis'],pageOffset=offset,pageSize=size,returnedWindows=len(result['timeline']),
                pageComplete=offset+size>=count,nextCursor=self.sessions.page_token(selection_token,offset+size,intersection=node)
                    if offset+size<count else None))
        if not node:
            result.update(latest=current['latest'],publicationToken=current['publicationToken'],
                expiresAt=datetime.fromtimestamp(fields['expires'],timezone.utc).isoformat().replace('+00:00','Z'))
        latest,_,_,_,_=self.publication(query,deadline=deadline)
        if latest['publicationToken']!=fields['fingerprint']:
            raise ServingError(409,'STALE_CURSOR','Selection changed before response.')
        return result

    def detail(self, node, selection_token, cursor, request_id):
        deadline=time.monotonic()+8
        fields,value=self.sessions.get(cursor or selection_token,kind='detail' if cursor else 'selection')
        if cursor and fields['intersection']!=node:
            raise ServingError(400,'INVALID_CURSOR','Detail cursor belongs to another intersection.')
        owner,_=self.sessions.get(selection_token)
        if owner['session']!=fields['session']:
            raise ServingError(400,'INVALID_CURSOR','Detail cursor belongs to another selection.')
        return self.cached_page(fields,value,request_id,node=node,deadline=deadline)

    def close(self):
        self.sessions.clear()
        self.clients.close()
