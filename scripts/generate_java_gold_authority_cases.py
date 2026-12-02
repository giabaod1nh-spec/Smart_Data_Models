"""Generate isolated read-side authority fault fixtures from existing Python tests."""
from pathlib import Path
from types import SimpleNamespace
import tempfile,shutil,json
from de.tests.gold_runtime.test_stage_a_business_state import staged_v1
from de.tests.gold_runtime.test_business_serving_selection import published
from de.gold_runtime.business_selection import Selection
from de.silver.incremental_contract import canonical_bytes

def main():
    output=Path(__file__).resolve().parents[1]/'server/src/test/resources/gold-reader/authority-cases'
    output.mkdir(parents=True,exist_ok=True)
    cases=[]
    for duration in (60,300):
        for fault in ('published','pointer_clear','generation','waiting','hold','metadata_progress'):
            with tempfile.TemporaryDirectory(prefix='java-gap-fixture-') as tmp:
                root=staged_v1.__wrapped__(Path(tmp))
                fixture=published.__wrapped__(root,SimpleNamespace(param=dict(duration=duration,single_run=True)))
                query,key,target,state,rid=next(fixture)
                selector=Selection(key,duration,0,0,duration)
                before=query.snapshot(selector)
                with state._tx() as db:
                    if fault in ('pointer_clear','hold'):db.execute('UPDATE business_scope SET result_id=NULL,epoch=epoch+1')
                    if fault=='generation':db.execute('UPDATE core_window SET generation=generation+1 WHERE start=0')
                    if fault=='waiting':
                        db.execute('UPDATE business_scope SET result_id=NULL,epoch=epoch+1')
                        db.execute("UPDATE business_metadata_cursor SET settled_ordinal=-1 WHERE stream='SCHEDULE'")
                        db.execute("UPDATE business_observation_schedule SET cutoff=NULL,lifecycle='RUNNING',lifecycle_tick=0")
                    if fault=='hold':
                        db.execute("INSERT INTO business_hold VALUES ('w1',1,'RESOURCE_LIMIT',0)")
                    if fault=='metadata_progress':
                        db.execute("UPDATE business_metadata_cursor SET sequence=sequence+1 WHERE stream='SCHEDULE'")
                after=query.snapshot(selector)
                case=dict(duration=duration,fault=fault,runKey=key,
                    beforeFingerprint=before['fingerprint'],afterFingerprint=after['fingerprint'],
                    states=[dict(start=w['start'],state=w['state'],reason=w.get('reason')) for w in after['windows']],
                    latest=after['metadata']['latest'],published=len([w for w in after['windows'] if w['row']]))
                name=str(duration)+'-'+fault
                try:next(fixture)
                except StopIteration:pass
                shutil.copyfile(root/'checkpoint.sqlite3',output/(name+'.sqlite3'))
                case['database']=name+'.sqlite3';cases.append(case)
    (output/'cases.json').write_text(json.dumps(cases,indent=2),encoding='utf-8')
    print('Generated 12 isolated Python authority/gap/revision fixtures.')
if __name__=='__main__':main()
