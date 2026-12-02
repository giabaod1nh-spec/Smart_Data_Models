"""Generate cross-language Java reader fixtures using the actual Python Gold contracts.

Writes test artifacts only; no services or existing publication authorities are touched.
"""
from pathlib import Path
import json
import tempfile
import shutil
from de.silver.incremental_contract import canonical_bytes, canonical_hash
from de.gold_runtime.business_identity import obligation_identity
from de.gold_runtime.business_publication import result_rows, _manifest
from de.gold_serving.sessions import Tokens
from de.tests.gold_runtime.test_stage_a_business_state import staged_v1,opened,DisposableRows
from de.gold_runtime.business_state import BusinessState,IsolatedBusinessStore
from de.gold_runtime.business_publication import BusinessPublisher

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'server/src/test/resources/gold-reader'
OUT.mkdir(parents=True,exist_ok=True)
vectors=[]
for duration,version in ((60,1),(300,2)):
    f=dict(window_id='window-'+str(duration),binding_id='binding',generation=1,work_id='work',
        input_hash='input',definition_set='stage_a_verified_v2',source_semantics='silver_observation_metadata_v1',
        coverage_policy='isolated_strict_v1',population_digest=canonical_hash([['A',['east']]]),
        metadata_digest=canonical_hash([]),identity_version=version,revision=1,start=0,duration=duration,codec=1,obligation_codec=1,epoch=1)
    if version==2:
        f.update(computation_version='clickhouse_gold_v1',sealed_input_hash='a'*64,pressure_compute_mode='disabled_v1')
    f['scope_id']=canonical_hash(['stage-a-scope-v1','live',f['binding_id'],f['window_id'],f['definition_set'],f['source_semantics'],f['coverage_policy']])
    f['obligation_id']=obligation_identity('live',f)
    f['result_id']=canonical_hash(['stage-a-result-v1',f['obligation_id'],1,1])
    payload=canonical_bytes(dict(codec_version=1,start_us=0,duration_s=duration,definition_set='stage_a_verified_v2',
        slot_states=[],rows=[dict(grain=g,intersection=n,direction=d,example={'value':1e-7,'text':'€ 😀','null':None})
            for g,n,d in [('direction','A','east'),('intersection','A',None),('network',None,None)]]))
    rows=result_rows(payload)
    manifest=_manifest(rows)
    f.update(payload_hash=__import__('hashlib').sha256(payload).hexdigest(),manifest_hash=__import__('hashlib').sha256(manifest).hexdigest())
    vectors.append(dict(fields=f,payload=payload.decode(),manifest=manifest.decode(),
        rows=[dict(grain=r.grain,key=r.key,hash=__import__('hashlib').sha256(r.payload).hexdigest(),payload=r.payload.decode()) for r in rows]))
samples=[{'z':None,'a':'€ 😀','number':1e-7},{'negativeZero':-0.0,'boundary':2**53-1,'small':1e-6,'large':1e21}]
secret='fixture-secret-aaaaaaaaaaaaaaaaaaaaaaaa'
fields={'kind':'catalog','registry':'r','after':'a','expires':123456}
(OUT/'vectors.json').write_text(json.dumps(dict(vectors=vectors,
    canonical=[dict(input=x,canonical=canonical_bytes(x).decode(),hash=canonical_hash(x)) for x in samples],
    token=dict(secret=secret,fields=fields,signed=Tokens(secret).sign(fields))),ensure_ascii=False,indent=2),encoding='utf-8')
with tempfile.TemporaryDirectory(prefix='java-gold-fixture-') as temp:
    root=staged_v1.__wrapped__(Path(temp))
    with opened(root,IsolatedBusinessStore) as (store,ledger):
        state=BusinessState(store,'live',ledger.token)
        run='a'*64
        with state._tx() as db:
            db.execute('INSERT INTO core_run(id,identity) VALUES (?,?)',(run,canonical_bytes({'simulation_run_id':'fixture'})))
            db.execute('UPDATE core_window SET run_key=?',(run,))
            db.execute('DELETE FROM core_run WHERE id=\'r\'')
            from contracts.observation_schedule import ObservationSchedule
            schedule=ObservationSchedule('fixture',1,'a'*64,'b'*64,'v1:sha256:'+'c'*64,
                (('A',('east',)),),0,1000000,1000000,1)
            db.execute('INSERT INTO business_observation_schedule VALUES (?,?,?,?,?,?,?)',
                (run,schedule.schedule_id,schedule.canonical_bytes(),'RUNNING',None,0,0))
        work=state.reserve_next()
        assert state.finish(ledger,work,'proof',0,canonical_bytes({'fixture':True}),definition_set='stage_a_verified_v2',
            source_semantics='silver_observation_metadata_v1',coverage_policy='isolated_strict_v1',
            population_digest=canonical_hash([['A',['east']]]),metadata_digest=canonical_hash([]))
        p=BusinessPublisher(state,DisposableRows())
        p.save_computed(store.conn.execute('SELECT id FROM business_obligation').fetchone()[0],
            canonical_hash({'fixture':True}),vectors[0]['payload'].encode())
        assert p.publish_once()=='PUBLISHED'
    shutil.copyfile(root/'checkpoint.sqlite3',OUT/'schema3.sqlite3')
print('Generated Python contract vectors and isolated published schema-v3 SQLite fixture.')
