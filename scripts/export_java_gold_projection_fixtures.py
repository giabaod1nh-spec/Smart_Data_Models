"""Export retained Python serving golden DTOs without opening a database writer.

Rows here are reconstructed from immutable SQLite payloads. These fixtures prove
projection parity; they do not substitute for live physical ClickHouse acceptance.
"""
from pathlib import Path
import argparse,json
from de.gold_runtime.business_reader import GoldReader
from de.gold_runtime.business_selection import Selection,CompositeGoldQuery,overview_dto,intersection_dto,run_snapshot,run_summary_dto,pressure_metadata,empty_overview_dto
from de.gold_runtime.business_publication import result_rows

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--registry',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    from de.gold_serving.registry import Registry
    registry=Registry(a.registry)
    entry=next(iter(registry.entries.values()))
    class PayloadRows:
        def read(self,rid,*,limit):
            with reader._connection() as db:
                row=db.execute('SELECT payload FROM business_result WHERE id=?',(rid,)).fetchone()
            return result_rows(row[0])[:limit]
    reader=GoldReader(entry.checkpoint,PayloadRows())
    snapshot=run_snapshot(reader,entry.run_key)
    profile=entry.qualification()
    summary=run_summary_dto(snapshot,profile)
    cases=[]
    quality=[]
    for duration in (60,300):
        d=next(d for d in snapshot['durations'] if d['duration']==duration)
        selector=Selection(entry.run_key,duration,d['latest_start'],0,d['horizon_end'],'HISTORICAL')
        plan=CompositeGoldQuery(reader).read(selector)
        pressure=pressure_metadata(duration,snapshot['runtime']['pressure_definition'],profile)
        with reader._connection() as db:
            selected=reader._select(db,entry.run_key,duration,0,d['horizon_end'],latest=False)
        publications=[]
        for row in selected:
            row=dict(row)
            row['payload']=row['payload'].decode()
            row['row_manifest']=row['row_manifest'].decode()
            publications.append(row)
        cases.append(dict(runKey=entry.run_key,run=plan['run'],summary=summary,pressure=pressure,snapshot=snapshot,
            selector=vars(selector),publications=publications,
            overview=overview_dto(plan,summary,pressure),
            details={n['intersectionId']:intersection_dto(plan,summary,pressure,n['intersectionId']) for n in summary['participants']}))
        import copy
        selected=d['latest_start']
        narrow=Selection(entry.run_key,duration,selected,selected,selected+duration,'HISTORICAL')
        narrow_plan=dict(plan,selector=narrow,windows=[w for w in plan['windows'] if w['start'] in narrow.starts])
        variants=[('active',narrow_plan,pressure),
            ('inactive',narrow_plan,pressure_metadata(duration,None,profile)),
            ('unqualified',narrow_plan,pressure_metadata(duration,snapshot['runtime']['pressure_definition'],
                dict(status='UNKNOWN',digest=None,qualificationReference=None)))]
        for state in ('MISSING_WINDOW','REPROCESSING','WAITING'):
            changed=copy.deepcopy(narrow_plan)
            changed['windows']=[dict(start=w['start'],duration=duration,state=state,rows=[])
                if w['start']==selected else w for w in changed['windows']]
            variants.append((state,changed,pressure))
        for name,variant,definition in variants:
            quality.append(dict(name=name,runKey=entry.run_key,run=plan['run'],summary=summary,pressure=definition,
                selector=vars(narrow),windows=variant['windows'],overview=overview_dto(variant,summary,definition),
                detail=intersection_dto(variant,summary,definition,'A'),
                empty=empty_overview_dto(summary,duration,'HISTORICAL',definition),
                emptyDetail=empty_overview_dto(summary,duration,'HISTORICAL',definition,node='A')))
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(cases,ensure_ascii=False,indent=2,
        default=lambda value:value.decode() if isinstance(value,bytes) else value),encoding='utf-8')
    a.output.with_name('retained-quality.json').write_text(json.dumps(quality,ensure_ascii=False,
        separators=(',',':')),encoding='utf-8')
    print('Exported two retained projection cases (60s/300s), five intersections each; no CH verification performed.')
if __name__=='__main__':main()
