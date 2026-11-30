"""Measure DTO projections using durable payload fixtures, never CH evidence.

This is intentionally not a physical API probe: result_rows reconstructs rows
from the existing SQLite payload. It checks transport shape/value preservation
and byte budgets while the real physical dependency is unavailable.
"""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path

import jsonschema

from de.gold_runtime.business_reader import GoldReader
from de.gold_runtime.business_publication import result_rows
from de.gold_runtime.business_selection import (CompositeGoldQuery,Selection,run_snapshot,run_summary_dto,
    pressure_metadata,overview_dto,intersection_dto,timeline_dto)
from de.gold_serving.registry import Registry
from de.gold_serving.service import header
from de.silver.incremental_contract import canonical_bytes

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--registry',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    output=args.output.resolve()
    if not output.is_relative_to((ROOT/'.pytest_cache').resolve()) or output.exists():
        raise ValueError('Choose a new ignored projection evidence path')
    registry=Registry(args.registry)
    contract=json.loads((ROOT/'contracts/gold-serving-internal-v1.openapi.yaml').read_text())
    expected=json.loads((ROOT/'de/tests/gold_serving/fixtures/retained-kpi-expectations.json').read_text())
    records={}
    for key,entry in registry.entries.items():
        entry.validate_authority()
        protected=[entry.checkpoint,entry.checkpoint.parent/'.stage-a-db-identity']
        wal=Path(str(entry.checkpoint)+'-wal')
        if wal.exists(): protected.append(wal)
        before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in protected}
        reader=GoldReader(entry.checkpoint,None)
        class PayloadRows:
            def read(self,rid,*,limit):
                with closing(reader._connection()) as db:
                    payload=db.execute('SELECT payload FROM business_result WHERE id=?',(rid,)).fetchone()[0]
                return result_rows(payload)[:limit]
        reader.physical_rows=PayloadRows()
        summary=run_summary_dto(run_snapshot(reader,key),entry.qualification())
        records[key]={}
        for duration in (60,300):
            pressure=pressure_metadata(duration,entry.pressure_digest,summary['sourceProfile'])
            selector=Selection(key,duration,expected[str(duration)]['startSec'],0,600,'FOLLOW_LATEST')
            plan=CompositeGoldQuery(reader,applicability_identity=summary['sourceProfile']).read(selector)
            overview=overview_dto(plan,summary,pressure)
            shared=dict(header('projection-fixture'),selectionToken='s'*450,selectionFence=plan['fingerprint'],
                analysis=dict(fromSec=0,toSec=600,expectedWindows=600//duration,pageOffset=0,pageSize=12,
                              returnedWindows=600//duration,pageComplete=True,nextCursor=None))
            latest=dict(start=selector.selected_start,state='PUBLISHED',identity=plan['metadata']['latest'])
            overview.update(shared,publicationToken='p'*64,expiresAt='2026-11-29T23:59:59Z',latest=timeline_dto(latest,duration))
            jsonschema.Draft202012Validator(dict(contract,**{'$ref':'#/components/schemas/OverviewPage'})).validate(overview)
            for metric in ('highPressureCount','movingSpeed','stoppedRatio','queueP95'):
                assert overview['kpis'][metric]['value']==expected[str(duration)][metric]
            sizes=dict(overviewBytes=len(canonical_bytes(overview)),heatmapCells=len(overview['heatmap']),
                intersectionTrendPoints=sum(len(s['points']) for s in overview['trends'] if s['grain']=='intersection'))
            for node in ('A','M'):
                detail=intersection_dto(plan,summary,pressure,node)
                detail.update(shared)
                jsonschema.Draft202012Validator(dict(contract,**{'$ref':'#/components/schemas/IntersectionDetailPage'})).validate(detail)
                sizes['detail'+node+'Bytes']=len(canonical_bytes(detail))
            sizes['within512KiB']=all(value<=512*1024 for name,value in sizes.items() if name.endswith('Bytes'))
            records[key][duration]=sizes
        after={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in protected}
        assert before==after
        records[key]['authorityHashesUnchanged']=True
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(dict(kind='DURABLE_PAYLOAD_FIXTURE_PROJECTION',physicalClickhouseQueries=0,
        physicalAcceptance='NOT_RUN',results=records),indent=2)+'\n')
    print(json.dumps(records,indent=2))


if __name__=='__main__':
    main()
