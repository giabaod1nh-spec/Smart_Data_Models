"""Isolated v2 orchestration: durable seal → verified input → SQL → canonical result."""

from de.gold.pressure import PressureDefinition
from decimal import localcontext,ROUND_HALF_EVEN
from de.gold_runtime.business_identity import obligation_identity,verified_input_identity,validate_mode
from de.gold_runtime.business_publication import DivergentResult
from de.gold_runtime.business_session import computation_session,verify_append_only
from de.gold_runtime.business_sql import compute_snapshot
from de.gold_runtime.business_verified_input import VerifiedInputMaterializer,analytical_object
from de.silver.incremental_contract import canonical_bytes,canonical_hash
from de.gold_runtime.business_materialization import _decode_projection
from de.silver.canonical_reader import CanonicalReadError
from clickhouse_connect.driver.exceptions import OperationalError
from de.gold_runtime.processor import CoreWorkChanged
from de.gold_runtime.business_state import _verify_canonical,_PROJECTION_LIMIT


class SqlInputUnavailable(CanonicalReadError):
    code,retryable='SQL_INPUT_UNAVAILABLE',True

MEMBER_COLUMNS = ('namespace','verified_input_id','event_id','event_revision','due_us',
    'intersection_id','direction_id','fact_version_id','fact_content_hash','claim_eligible',
    'queue_eligible','occupancy_eligible','member_content_hash')


def _json(value):
    return canonical_bytes(value).decode('utf-8')


class BusinessSqlEngine:
    def __init__(self,state,connection,database,read_connection=None):
        self.state,self.connection,self.database=state,dict(connection),database
        self.read_connection=dict(read_connection or connection)

    def _current(self,row):
        with self.state._tx() as db:
            current=db.execute("SELECT 1 FROM business_obligation o JOIN core_work c "
                "ON c.window_id=o.window_id AND c.generation=o.generation AND c.work_id=o.work_id "
                "AND c.input_hash=o.input_hash AND c.state='COMPLETE' "
                "JOIN core_window w ON w.id=o.window_id AND w.generation=o.generation "
                "WHERE o.id=? AND o.state='PENDING' AND NOT EXISTS "
                "(SELECT 1 FROM business_metadata_dirty d WHERE d.window_id=o.window_id)", (row['id'],)).fetchone()
            if current is None:
                raise CoreWorkChanged('SQL obligation is not current SQLite work')

    def objects(self,row,value):
        if _verify_canonical(row['projection'],_PROJECTION_LIMIT)!=row['projection_hash']:
            raise DivergentResult('SQL durable projection hash differs')
        if canonical_bytes(value)!=canonical_bytes(_decode_projection(row['projection'],2)):
            raise DivergentResult('SQL input differs from the durable projection')
        if obligation_identity(self.state.namespace,row)!=row['id']:
            raise DivergentResult('SQL obligation identity differs')
        sealed=value['verified_input']
        mode=validate_mode(row['pressure_compute_mode'],sealed['pressure_enabled'])
        if mode!=sealed['pressure_compute_mode']:
            raise DivergentResult('Pressure mode changed after sealing')
        definition=PressureDefinition(**sealed['pressure_definition']) if sealed['pressure_enabled'] else None
        attested=sealed['attestations']
        seal_hash=canonical_hash(['gold-sealed-input-v1',self.state.namespace,row['binding_id'],row['window_id'],
            row['generation'],row['work_id'],row['input_hash'],row['projection_hash'],row['population_digest'],
            row['metadata_digest'],row['definition_set'],row['source_semantics'],row['coverage_policy'],
            row['computation_version'],mode,attested['members'],attested['slots'],attested['population'],
            attested['slot_states'],attested['method_qualification'],attested['pressure_definition_digest']])
        if seal_hash!=row['sealed_input_hash'] or (definition.digest if definition else None)!=attested['pressure_definition_digest']:
            raise DivergentResult('SQL sealed input or Pressure definition hash differs')
        if mode=='sql_decimal_v1':
            # Native fixed-scale Decimal is not the Python precision-28 context.
            raise DivergentResult('SQL Decimal mode is not enabled without exact Decimal parity acceptance')
        verified=verified_input_identity(row['id'],row['sealed_input_hash'])
        members=[dict(m,verified_input_id=verified) for m in sealed['attestations']['members']]
        keys={(m['namespace'],m['event_id'],m['intersection_id'],m['direction_id']) for m in members}
        if len(keys)!=len(members) or any(m[mask] not in (0,1) for m in members
                                         for mask in ('claim_eligible','queue_eligible','occupancy_eligible')):
            raise DivergentResult('SQL sealed members contain duplicate identities or illegal masks')
        eligible=[(m['intersection_id'],m['direction_id'],m['due_us']) for m in members if m['claim_eligible']]
        if len(eligible)!=len(set(eligible)) or any((m['queue_eligible'] or m['occupancy_eligible']) and not m['claim_eligible'] for m in members):
            raise DivergentResult('SQL window qualification selects a slot more than once or credits an invalid claim')
        member_rows=[analytical_object('MEMBER',m)[2] for m in members]
        manifest=dict(namespace=self.state.namespace,verified_input_id=verified,obligation_id=row['id'],
            identity_version=2,computation_version=row['computation_version'],sealed_input_hash=row['sealed_input_hash'],
            member_set_hash=canonical_hash(member_rows),scope_id=row['scope_id'],window_id=row['window_id'],
            generation=row['generation'],work_id=row['work_id'],core_input_hash=row['input_hash'],
            projection_hash=row['projection_hash'],population_digest=row['population_digest'],metadata_digest=row['metadata_digest'],
            definition_set=row['definition_set'],source_semantics=row['source_semantics'],coverage_policy=row['coverage_policy'],
            start_us=value['start'],duration_s=value['duration'],expected_slots=len(value['slots']),
            expected_intersections=len(value['population']),expected_directions=sum(len(ds) for _,ds in value['population']),
            event_count=len({m['event_id'] for m in members}),member_count=len(members),topology_json=_json(value['population']),
            slots_json=_json(value['slots']),slot_states_json=_json(sealed['slot_lattice']),
            qualification_json=_json(sealed['attestations']['method_qualification']),pressure_compute_mode=mode,
            pressure_definition_version=definition.version if definition else None,
            pressure_definition_digest=definition.digest if definition else None,
            pressure_occupancy_weight_pct=definition.occupancy_weight_pct if definition else None,
            pressure_moderate_threshold=definition.moderate_threshold if definition else None,
            pressure_high_threshold_60=definition.high_threshold if definition else None,
            pressure_high_threshold_300=definition.high_threshold_300 if definition else None,
            pressure_empty_policy=definition.empty_policy if definition else None,
            pressure_occupancy_method=definition.occupancy_method if definition else None,
            pressure_approval_reference=definition.approval_reference if definition else None,
            pressure_holdout_sha256=definition.holdout_sha256 if definition else None,manifest_schema_version='gold_window_v1')
        return sealed,manifest,members,member_rows,definition

    def compute(self,row,value):
        try:
            return self._compute(row,value)
        except (OperationalError,ConnectionError,TimeoutError):
            # The existing lane/backoff mechanism retries the same durable obligation.
            raise SqlInputUnavailable('Pinned ClickHouse computation session unavailable') from None
        except DivergentResult:
            self.state.store.fault(self.state.namespace,self.state.lease_token,'work','gold_sql',
                                   'SQL_INPUT_DIVERGENCE',False)
            raise

    def _compute(self,row,value):
        self._current(row)
        sealed,manifest,members,member_rows,definition=self.objects(row,value)
        if len(members)>51000:
            raise DivergentResult('SQL members exceed bound')
        with computation_session(self.connection,self.database) as client:
            verify_append_only(client,self.database)
            materializer=VerifiedInputMaterializer(self.state,client,self.database)
            for fact in sealed['facts']:
                materializer.ensure('FACT',fact)
            for member in members:
                materializer.ensure('MEMBER',member)
            materializer.ensure('MANIFEST',manifest)
        with computation_session(self.read_connection,self.database) as client:
            verify_append_only(client,self.database,writer=False)
            self.capture(client,manifest,member_rows,value)
            self._current(row)
            result=compute_snapshot(client,value,row['definition_set'])
            with localcontext() as context:
                context.prec=28
                context.rounding=ROUND_HALF_EVEN
                return result.encode(context=value.get('context'),measurement_methods=value.get('measurement_methods'),
                                     pressure_definition=definition)

    def capture(self,client,manifest,members,value):
        params={'verified':manifest['verified_input_id'],'namespace':manifest['namespace']}
        client.command(f'CREATE TEMPORARY TABLE tmp_manifest_snapshot ENGINE=Memory AS SELECT * FROM '
            f'{self.database}.gold_verified_window_manifest_v1 WHERE verified_input_id={{verified:String}}',parameters=params)
        # One bounded manifest may cross to Python. No fact metrics cross at this stage.
        physical=client.query('SELECT * FROM tmp_manifest_snapshot')
        rows=[{k:v.decode('utf-8') if isinstance(v,bytes) else v
               for k,v in zip(physical.column_names,r)} for r in physical.result_rows]
        expected=analytical_object('MANIFEST',manifest)[2]
        if len(rows)!=1 or canonical_bytes(rows[0])!=canonical_bytes(expected):
            raise DivergentResult('SQL manifest identity or content differs')
        client.command(f'CREATE TEMPORARY TABLE tmp_expected_member AS {self.database}.gold_verified_window_member_v1')
        if members:
            client.insert('tmp_expected_member',[[m[c] for c in MEMBER_COLUMNS] for m in members],column_names=MEMBER_COLUMNS)
        client.command(f'''CREATE TEMPORARY TABLE tmp_member_fact_snapshot ENGINE=Memory AS
          SELECT m.*,toUInt8(f.fact_version_id IS NOT NULL) AS fact_found,
            f.fact_content_hash AS physical_hash,f.event_id AS physical_event,f.event_revision AS physical_revision,
            f.intersection_id AS physical_node,f.direction_id AS physical_direction,
            f.vehicle_count,f.stopped_count,f.moving_speed_kmh,f.queue_value_m,f.occupancy_value_pct
          FROM {self.database}.gold_verified_window_member_v1 m
          LEFT JOIN {self.database}.gold_verified_direction_fact_v1 f
            ON m.namespace=f.namespace AND m.fact_version_id=f.fact_version_id
          WHERE m.verified_input_id={{verified:String}}''',parameters=params)
        refs=','.join(MEMBER_COLUMNS)
        counts=client.query(f'''SELECT count(),uniqExact(tuple({refs})),
          countIf(tuple({refs}) NOT IN (SELECT tuple({refs}) FROM tmp_expected_member)
            OR fact_found=0 OR physical_hash!=fact_content_hash OR physical_event!=event_id
            OR physical_revision!=event_revision OR physical_node!=intersection_id OR physical_direction!=direction_id)
          FROM tmp_member_fact_snapshot''').result_rows[0]
        if tuple(counts)!=(len(members),len(members),0):
            raise DivergentResult('SQL member/fact population differs: missing, extra or duplicate reference')
        client.command('''CREATE TEMPORARY TABLE tmp_expected_slot (
          namespace String,verified_input_id String,intersection_id String,direction_id String,due_us UInt64,
          event_id Nullable(String),event_revision Nullable(UInt64),fact_version_id Nullable(String),
          claim_eligible UInt8,queue_eligible UInt8,occupancy_eligible UInt8)''')
        selected={(m['intersection_id'],m['direction_id'],m['due_us']):m for m in members if m['claim_eligible']}
        lattice=[]
        for node,dirs in value['population']:
            for direction in dirs:
                for due in value['slots']:
                    m=selected.get((node,direction,due),{})
                    lattice.append((manifest['namespace'],manifest['verified_input_id'],node,direction,due,
                        m.get('event_id'),m.get('event_revision'),m.get('fact_version_id'),m.get('claim_eligible',0),
                        m.get('queue_eligible',0),m.get('occupancy_eligible',0)))
        client.insert('tmp_expected_slot',lattice)
        client.command('''CREATE TEMPORARY TABLE tmp_window_rows ENGINE=Memory AS
          SELECT e.intersection_id,e.direction_id,e.due_us,e.claim_eligible,e.queue_eligible,e.occupancy_eligible,
                 f.vehicle_count,f.stopped_count,f.moving_speed_kmh,f.queue_value_m,f.occupancy_value_pct
          FROM tmp_expected_slot e LEFT JOIN tmp_member_fact_snapshot f
            ON e.namespace=f.namespace AND e.verified_input_id=f.verified_input_id AND e.event_id=f.event_id
           AND e.event_revision=f.event_revision AND e.due_us=f.due_us AND e.intersection_id=f.intersection_id
           AND e.direction_id=f.direction_id AND e.fact_version_id=f.fact_version_id''')
        if client.query('SELECT count() FROM tmp_window_rows').result_rows[0][0]!=len(lattice):
            raise DivergentResult('SQL lattice multiplied during join')
