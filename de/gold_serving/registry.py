"""Operator routing and immutable source attestation; never a publication ledger."""
from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
import os
import sqlite3
from pathlib import Path
import re

from de.gold_runtime.business_reader import GoldReader
from de.gold_runtime.checkpoint_store import CoreStateFault
from de.gold_runtime.business_state import IsolatedBusinessStore
from de.silver.archive_resolver import manifest_identity
from de.silver.incremental_contract import canonical_hash

APPROVED_PROFILE = '3ada79ad168b56f1b60f29de9b9221ebaa61df7c1cb3c9a0151f989fc649a789'
APPROVED_PRESSURE = '6dc7c0aca64d8f1dfedff1c1132ad18c96f836298b3f556cbb1b91c57727f8de'


def _hex(value):
    return isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value)


def read_json(path, limit):
    with Path(path).open('rb') as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError('Operator configuration exceeds its byte budget')
    def unique(pairs):
        value={}
        for key,item in pairs:
            if key in value:
                raise ValueError('Duplicate operator configuration field')
            value[key]=item
        return value
    value = json.loads(raw,object_pairs_hook=unique)
    if not isinstance(value, dict):
        raise ValueError('Expected an operator configuration object')
    return value, raw


def bounded_http_pool():
    """Keep fractional transport bounds despite driver's integer coercion.

    clickhouse-connect 1.6.0 coerces connect_timeout=.5 to integer zero before
    constructing urllib3 Timeout. Its public pool_mgr seam lets us apply the
    approved .5s/2s bounds on every actual request without private-driver edits.
    """
    from urllib3 import PoolManager
    from urllib3.util import Timeout
    class BoundedPool(PoolManager):
        def request(self,*args,**kwargs):
            kwargs['timeout']=Timeout(connect=0.5,read=2)
            kwargs['retries']=False
            return super().request(*args,**kwargs)
    return BoundedPool(num_pools=1,maxsize=1,block=True)


class OwnedClient:
    def __init__(self,client,pool):
        self.client,self.pool=client,pool
    def query(self,*args,**kwargs):
        return self.client.query(*args,**kwargs)
    def ping(self):
        return self.client.ping()
    def close(self):
        try:
            self.client.close()
        finally:
            self.pool.clear()


@dataclass(frozen=True)
class Entry:
    entry_id: str
    checkpoint: Path
    run_key: str
    run_identity: dict
    target: dict
    publish_target: str
    pressure_digest: str | None
    source_applicability: dict | None

    def validate_authority(self):
        if not self.checkpoint.exists():
            raise FileNotFoundError('Registered authority is unavailable')
        reader = GoldReader(self.checkpoint, None)
        with closing(reader._connection()) as db:
            db.execute('BEGIN')
            schema_version=db.execute('PRAGMA user_version').fetchone()[0]
            if schema_version not in (2,3):
                raise CoreStateFault('Unsupported Gold authority schema version')
            if schema_version==3:
                columns={row[1] for row in db.execute('PRAGMA table_info(business_obligation)')}
                if not {'identity_version','computation_version','sealed_input_hash','pressure_compute_mode'}<=columns:
                    raise CoreStateFault('Gold v3 obligation identity schema is incomplete')
            required={'core_run','core_binding','core_work','core_window','business_scope','business_result',
                'business_publication','business_obligation','business_runtime_binding','business_metadata_cursor',
                'business_observation_schedule','business_hold'}
            present={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ("+
                ','.join('?' for _ in required)+')',tuple(required))}
            if not required<=present or db.execute("SELECT COUNT(*) FROM core_binding WHERE namespace='live'").fetchone()[0]!=1:
                raise CoreStateFault('Gold authority schema or live binding is incomplete')
            rows = db.execute('SELECT id,identity FROM core_run ORDER BY id LIMIT 3').fetchall()
            matches = [row for row in rows if row['id'] == self.run_key]
            # Existing Stage A allocations may include no other real run. A
            # fixture placeholder is deliberately not accepted by serving.
            if len(rows) != 1 or len(matches) != 1 or json.loads(matches[0]['identity']) != self.run_identity:
                raise CoreStateFault('Registered run identity differs from authority')
            runtime_row = db.execute('SELECT identity FROM business_runtime_binding WHERE singleton=1').fetchone()
            if runtime_row is None:
                raise CoreStateFault('Authority runtime binding is absent')
            runtime = json.loads(runtime_row[0])
            if (runtime.get('run_key') != self.run_key or runtime.get('namespace') != 'live'
                    or runtime.get('archive_head') is not None or runtime.get('publish_target') != self.publish_target):
                raise CoreStateFault('Registered runtime identity differs from authority')
            if self.pressure_digest is not None and runtime.get('pressure_definition') != self.pressure_digest:
                raise CoreStateFault('Registered definition differs from runtime binding')
        return runtime

    def qualification(self):
        inactive = dict(status='UNKNOWN', digest=None, qualificationReference=None)
        spec = self.source_applicability
        if not spec:
            return inactive
        try:
            document, raw = read_json(spec['manifestPath'], 1024 * 1024)
        except OSError:
            return inactive
        except (ValueError,TypeError):
            raise CoreStateFault('Invalid source qualification manifest') from None
        if hashlib.sha256(raw).hexdigest() != spec['manifestSha256']:
            raise CoreStateFault('Source qualification manifest bytes differ')
        if manifest_identity(document) != self.run_identity['manifest_identity']:
            raise CoreStateFault('Source qualification manifest identity differs')
        if ((document.get('simulationRunId'), document.get('runGeneration'), document.get('topologyDigest')) !=
            (self.run_identity['simulation_run_id'], self.run_identity['run_generation'], self.run_identity['topology_digest'])):
            raise CoreStateFault('Source qualification belongs to another run')
        profile = document.get('stage_a_detector_profile') or {}
        if profile.get('digest') != APPROVED_PROFILE or spec['profileDigest'] != APPROVED_PROFILE:
            return dict(inactive, status='UNQUALIFIED')
        # Match the producer/Silver identity convention, rather than trusting a
        # declared digest field or an E2 method label alone.
        profile_identity={key:value for key,value in profile.items() if key!='digest'}
        actual_profile=hashlib.sha256(json.dumps(profile_identity,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        if actual_profile!=APPROVED_PROFILE:
            raise CoreStateFault('Source qualification profile body differs from its approved digest')
        if (profile.get('version')!='stage_a_detector_geometry_v5_fixed_e2'
                or profile.get('lane_api_unit')!='ratio'
                or (profile.get('occupancy') or {}).get('method')!='e2_percent_v2'
                or document.get('control_mode')!='FIXED'):
            return dict(inactive,status='UNQUALIFIED')
        return dict(status='VERIFIED', digest=APPROVED_PROFILE, qualificationReference=spec['qualificationReference'])

    def connect(self):
        import clickhouse_connect
        username=os.environ.get(self.target['usernameEnv'])
        password=os.environ.get(self.target['passwordEnv'])
        if not username or password is None:
            from de.gold_serving.errors import ServingError
            raise ServingError(503,'GOLD_NOT_READY','Configured read-only credentials are unavailable.')
        pool=bounded_http_pool()
        try:
            raw=clickhouse_connect.get_client(host=self.target['host'], port=self.target['port'],
                database=self.target['database'], secure=self.target['secure'],
                username=username, password=password,pool_mgr=pool,
                # Public integer-valued driver arguments remain valid; the
                # owned HTTP pool enforces the tighter .5s connect bound.
                connect_timeout=1, send_receive_timeout=2, query_retries=0,
                settings={'readonly': 1, 'max_threads': 1, 'max_execution_time': 1,
                          'result_overflow_mode': 'throw', 'max_result_rows': 48, 'max_result_bytes': 2 * 1024 * 1024})
        except BaseException:
            pool.clear()
            raise
        client=OwnedClient(raw,pool)
        try:
            from de.gold_serving.privileges import verify_read_only
            verify_read_only(client,self.target['database'])
            return client
        except BaseException:
            client.close()
            raise


class Registry:
    def __init__(self, path):
        document, _ = read_json(path, 256 * 1024)
        if set(document) != {'version', 'entries'} or document['version'] != 1:
            raise ValueError('Unsupported Gold registry schema')
        if not isinstance(document['entries'], list) or len(document['entries']) > 32:
            raise ValueError('Registry must contain at most 32 entries')
        self.entries = {}
        entry_ids = set()
        paths = set()
        file_ids=set()
        for item in document['entries']:
            required = {'entryId', 'checkpoint', 'expectedRunKey', 'expectedRunIdentity', 'namespace',
                        'clickhouseTarget', 'expectedPublishTarget', 'expectedPressureDefinitionDigest', 'sourceApplicability'}
            if not isinstance(item, dict) or set(item) != required or item['namespace'] != 'live':
                raise ValueError('Invalid registry entry or replay namespace')
            key = item['expectedRunKey']
            identity = item['expectedRunIdentity']
            identity_fields={'source_namespace','simulation_run_id','run_generation','topology_digest','manifest_identity'}
            if (not isinstance(identity,dict) or set(identity)!=identity_fields or not _hex(key)
                    or canonical_hash(identity) != key or identity.get('source_namespace') != 'live'
                    or type(identity['run_generation']) is not int or identity['run_generation']<1
                    or not isinstance(identity['simulation_run_id'],str) or not 1<=len(identity['simulation_run_id'])<=256
                    or not isinstance(identity['topology_digest'],str)
                    or not re.fullmatch(r'v1:sha256:[0-9a-f]{64}',identity['topology_digest'])
                    or not _hex(identity['manifest_identity'])):
                raise ValueError('Invalid registered run identity')
            checkpoint = Path(item['checkpoint'])
            if not checkpoint.is_absolute() or checkpoint.anchor.startswith('\\\\'):
                raise ValueError('Checkpoint must be an absolute operator path')
            if checkpoint.name!='checkpoint.sqlite3' or not checkpoint.parent.name.startswith('stage-a-gold-'):
                raise ValueError('Checkpoint must use an allocated isolated authority directory')
            if checkpoint.exists() or checkpoint.is_symlink():
                IsolatedBusinessStore._verify_isolation(checkpoint)
                stat=checkpoint.stat()
                file_id=stat.st_dev,stat.st_ino
                if file_id in file_ids:
                    raise ValueError('Duplicate configured authority file identity')
                file_ids.add(file_id)
            target = item['clickhouseTarget']
            if set(target) != {'host', 'port', 'database', 'secure', 'usernameEnv', 'passwordEnv'}:
                raise ValueError('Invalid configured ClickHouse target')
            if (target['host'] not in ('127.0.0.1', 'localhost', '::1') or type(target['port']) is not int
                    or not 1 <= target['port'] <= 65535 or type(target['secure']) is not bool
                    or not re.fullmatch(r'stage_a_probe_[0-9a-f]{16}', target['database'])):
                raise ValueError('Only the approved isolated loopback target is allowed')
            for name in ('usernameEnv', 'passwordEnv'):
                if not re.fullmatch(r'[A-Z][A-Z0-9_]{1,127}', target[name]):
                    raise ValueError('Credentials require environment references')
            expected = canonical_hash([target['host'], target['port'], target['database'], target['secure']])
            if item['expectedPublishTarget'] != expected:
                raise ValueError('Configured target digest differs')
            if item['expectedPressureDefinitionDigest'] not in (None, APPROVED_PRESSURE):
                raise ValueError('Only the frozen approved Pressure definition is supported')
            applicability = item['sourceApplicability']
            if applicability is not None and (not isinstance(applicability, dict) or set(applicability) != {
                    'manifestPath', 'manifestSha256', 'profileDigest', 'qualificationReference'}
                    or not Path(applicability['manifestPath']).is_absolute()
                    or Path(applicability['manifestPath']).anchor.startswith('\\\\')
                    or not _hex(applicability['manifestSha256']) or not _hex(applicability['profileDigest'])
                    or not isinstance(applicability['qualificationReference'], str)
                    or not 1 <= len(applicability['qualificationReference']) <= 256):
                raise ValueError('Invalid source-profile attestation')
            if (not isinstance(item['entryId'], str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', item['entryId'])
                    or key in self.entries or item['entryId'] in entry_ids or str(checkpoint).casefold() in paths):
                raise ValueError('Duplicate or invalid registry authority')
            entry=Entry(item['entryId'], checkpoint, key, identity, target, expected,
                        item['expectedPressureDefinitionDigest'], applicability)
            if checkpoint.exists():
                try:
                    entry.validate_authority()
                except (OSError,sqlite3.OperationalError):
                    pass  # Structurally valid configuration may start degraded.
            self.entries[key] = entry
            entry_ids.add(item['entryId'])
            paths.add(str(checkpoint).casefold())
        self.version = canonical_hash(document)
