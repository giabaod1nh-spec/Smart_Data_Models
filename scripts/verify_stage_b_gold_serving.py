"""Read-only physical API probe. Never starts stores or source processes.

Credentials are environment-only. A successful probe is evidence for its exact
requests, not automatic PASS for the complete B-AC matrix.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
import os
from pathlib import Path
import time
from urllib.parse import urlsplit

import httpx
import jsonschema
import psutil

ROOT=Path(__file__).resolve().parents[1]


def write(path,value):
    path.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n',encoding='utf-8')


def verify_chart_oracle(data,windows,duration,same):
    """Independent sample-derived values for every chart point and persistence.

    This retained-run check assumes complete windows with one known compatible
    context per intersection. Gap/context-boundary behavior has separate
    disposable fixtures; it is not inferred from the retained complete run.
    """
    expected=dict(windows)
    nodes=sorted(node for grain,node,direction in next(iter(expected.values())) if grain=='intersection')
    assert len(data['heatmap'])==len(expected)*len(nodes)
    identities={item['startSec']:item['publication'] for item in data['timeline']}
    for cell in data['heatmap']:
        scope=expected[cell['startSec']]['intersection',cell['intersectionId'],None]
        for field,value in scope['pressure_score'].items():
            assert same(value,cell['pressure'][field]),('heatmap',duration,cell['startSec'],field)
        assert cell['pressure']['status']=='OK'
        assert cell['pressure']['valid']==cell['pressure']['expected']==sum(
            grain=='direction' and node==cell['intersectionId'] for grain,node,_ in expected[cell['startSec']])
        assert cell['publication']==identities[cell['startSec']]
        assert cell['endSec']==cell['startSec']+duration
        assert scope['worst_pressure_direction']==([cell['worstPressureDirection'][key]
            for key in ('intersectionId','directionId')] if cell['worstPressureDirection'] else None)
    names=dict(movingSpeed='moving_speed',stoppedRatio='stopped_ratio',observedLoad='observed_load',
        queueP95='queue_p95',highPressureCount='high_pressure_count')
    points=0
    for series in data['trends']:
        assert len(series['points'])==len(expected)
        for point in series['points']:
            scope=expected[point['startSec']][series['grain'],series['intersectionId'],series['directionId']]
            for field,value in scope[names[series['metricKey']]].items():
                observed=point['metric'].get('highIntersectionIds') if field=='high_intersections' else point['metric'][field]
                # Trend metrics intentionally omit the count's high-ID list;
                # the selected high-count KPI verifies that separate field.
                if field!='high_intersections': assert same(value,observed)
            assert point['publication']==identities[point['startSec']]
            assert point['endSec']==point['startSec']+duration
            assert point['definitionRef']=='stage_a_verified_v2/'+names[series['metricKey']]
            points+=1
    assert sorted(row['intersectionId'] for row in data['persistence']['rows'])==nodes
    for row in data['persistence']['rows']:
        node=row['intersectionId']
        cells=[c for c in data['heatmap'] if c['intersectionId']==node]
        assert all(c['context']['status']=='KNOWN' for c in cells)
        assert len({c['context']['signature'] for c in cells})==1
        scores=[(start,scope['intersection',node,None]['pressure_score']) for start,scope in windows]
        assert all(score['value'] is not None for _,score in scores)
        high=[start for start,score in scores if score['severity']=='HIGH']
        current=longest=0
        for _,score in scores:
            current=current+1 if score['severity']=='HIGH' else 0
            longest=max(longest,current)
        peak_start,peak=min(scores,key=lambda item:(-item[1]['value'],item[0]))
        assert row['status']=='OK' and row['expected']==row['valid']==len(scores)
        assert row['observedHigh']==len(high) and same(row['highShare'],100*len(high)/len(scores))
        assert row['longestObservedStreak']==longest and row['currentObservedStreak']==current
        assert row['firstHighStartSec']==(high[0] if high else None)
        assert same(row['peak'],peak['value']) and row['peakStartSec']==peak_start
        # Independent interval oracle from source-derived window severities.
        intervals=[]
        for index,(start,score) in enumerate(scores):
            if score['severity']!='HIGH': continue
            if not intervals or intervals[-1]['toSec']!=start:
                intervals.append(dict(fromSec=start,toSec=start+duration,status='OBSERVED_HIGH_WINDOWS',
                    leftCensored=index==0,rightCensored=False))
            else: intervals[-1]['toSec']=start+duration
            intervals[-1]['rightCensored']=index==len(scores)-1
        assert row['segments']==intervals

    return dict(heatmapCells=len(data['heatmap']),trendPoints=points,persistenceRows=len(nodes),oracle='INDEPENDENT_SOURCE_SAMPLES')


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--base-url',default='http://127.0.0.1:8081')
    parser.add_argument('--run-key',required=True)
    parser.add_argument('--evidence-dir',type=Path,required=True)
    parser.add_argument('--allocation-file',type=Path,required=True)
    parser.add_argument('--source-outbox',type=Path,required=True)
    parser.add_argument('--internal',action='store_true',help='Explicit direct Python physical scope; does not qualify public ADMIN integration')
    args=parser.parse_args()
    endpoint=urlsplit(args.base_url)
    if (endpoint.scheme!='http' or endpoint.hostname!='127.0.0.1' or endpoint.username is not None
            or endpoint.password is not None or endpoint.query or endpoint.fragment or endpoint.path not in ('','/')
            or endpoint.port is None or not 1<=endpoint.port<=65535):
        raise ValueError('Only the approved local isolated server is supported')
    output=args.evidence_dir.resolve()
    allowed=(ROOT/'.pytest_cache').resolve()
    if not output.is_relative_to(allowed) or output==allowed or output.exists():
        raise ValueError('Allocate a new evidence directory under .pytest_cache')
    if psutil.virtual_memory().available<2_500_000_000:
        raise RuntimeError('Insufficient startup reserve')
    output.mkdir(parents=True)
    checkpoint=Path(args.allocation_file.read_text().strip())
    from de.gold_runtime.business_state import IsolatedBusinessStore
    IsolatedBusinessStore._verify_isolation(checkpoint)
    # This probe requires stopped writers; hash WAL companions if present too.
    protected=[checkpoint,checkpoint.parent/'.stage-a-db-identity']+[Path(str(checkpoint)+suffix)
        for suffix in ('-wal','-shm') if Path(str(checkpoint)+suffix).exists()]
    def hashes():
        return {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in protected}
    before=hashes()
    write(output/'retained-integrity-before.json',before)
    contract=json.loads((ROOT/'contracts/gold-serving-api-v1.openapi.yaml').read_text())
    expected=json.loads((ROOT/'de/tests/gold_serving/fixtures/retained-kpi-expectations.json').read_text())
    from de.gold_runtime.stage_a_oracle import read_source,expected_windows,pressure_expectations,verify_source_lineage,_same
    from de.gold_runtime.stage_a import load_pressure_definition
    definition_root=ROOT/'de/gold/pressure_definitions'
    definition=load_pressure_definition(definition_root/'traffic_pressure_e2_stage_a_v1.json',
                                        definition_root/'traffic_pressure_e2_stage_a_v1.holdout.json')
    source_schedule,cutoff,source_samples,source_counts=read_source(args.source_outbox)
    write(output/'source-lineage.json',verify_source_lineage(args.source_outbox,checkpoint,args.run_key))
    independent={}
    for duration in (60,300):
        windows=list(expected_windows(source_schedule,cutoff,source_samples,duration))
        pressure_expectations(windows,definition,duration)
        independent[duration]=windows
    samples=[]
    def check_memory():
        if psutil.virtual_memory().available<1024**3:
            raise RuntimeError('Runtime memory floor reached')
    def schema(name,data):
        jsonschema.Draft202012Validator(dict(contract,**{'$ref':'#/components/schemas/'+name})).validate(data)
    with httpx.Client(base_url=args.base_url,timeout=15,
            headers={'Authorization':'Bearer '+os.environ['GOLD_SERVING_INTERNAL_TOKEN']} if args.internal else {}) as client:
        if not args.internal:
            login=client.post('/api/auth/login',json={'username':os.environ['STAGE_B_ADMIN_USERNAME'],
                                                    'password':os.environ['STAGE_B_ADMIN_PASSWORD']})
            login.raise_for_status()
        # Login response/cookie is deliberately not saved.
        def get(path,params=None):
            check_memory()
            started=time.perf_counter()
            response=client.get(('/internal/gold/v1' if args.internal else '/api/analytics/v1')+path,params=params)
            samples.append(dict(path=path,seconds=time.perf_counter()-started,status=response.status_code,
                responseBytes=len(response.content),probeRss=psutil.Process().memory_info().rss,
                availableMemory=psutil.virtual_memory().available))
            response.raise_for_status()
            return response.json() if args.internal else response.json()['data']
        catalog=get('/runs')
        schema('RunPage',catalog)
        write(output/'catalog.json',catalog)
        run=get('/runs/'+args.run_key)
        schema('RunDetail',run)
        write(output/'run.json',run)
        for duration in (60,300):
            params=dict(runKey=args.run_key,duration=duration,range='CUSTOM',fromSec=0,toSec=600)
            for behavior in ('cold','warm'):
                data=get('/overview',params)
                schema('OverviewPage',data)
                latest=expected[str(duration)]
                assert data['selected']['startSec']==latest['startSec']
                assert data['selected']['endSec']==latest['endSec']
                assert data['definition']['pressure']['state']=='ACTIVE'
                for name in ('highPressureCount','movingSpeed','stoppedRatio','queueP95'):
                    metric=data['kpis'][name]
                    assert metric['status']=='OK'
                    assert math.isclose(metric['value'],latest[name],rel_tol=1e-9,abs_tol=1e-9)
                    assert metric['valid']==metric['expected']==(latest['expectedIntersections']
                        if name=='highPressureCount' else latest['expectedSourceSlots'])
                assert data['kpis']['queueP95']['worstQueueDirection']==latest['worstQueueDirection']
                selected_oracle=dict(independent[duration])[data['selected']['startSec']]['network',None,None]
                load=data['kpis']['observedLoad']
                for field,value in selected_oracle['observed_load'].items():
                    assert _same(load[field],value),('observedLoad',duration,field)
                assert load['unit']=='vehicles' and load['delta']['absoluteUnit']=='vehicles'
                assert data['quality']['status']=='COMPLETE' and data['quality']['physicalVerification']=='VERIFIED'
                chart_check=verify_chart_oracle(data,independent[duration],duration,_same)
                write(output/f'chart-oracle-{duration}-{behavior}.json',chart_check)
                write(output/f'overview-{duration}-{behavior}.json',data)
                samples[-1].update(duration=duration,behavior=behavior)
            for node in ('A','M'):
                detail=get('/intersections/'+node,dict(selectionToken=data['selectionToken']))
                schema('IntersectionDetailPage',detail)
                assert len(detail['directions'])==(3 if node=='A' else 4)
                write(output/f'detail-{duration}-{node}.json',detail)
            names=dict(moving_speed='movingSpeed',stopped_ratio='stoppedRatio',observed_load='observedLoad',
                queue_mean='queueMean',queue_p95='queueP95',queue_max='queueMax',occupancy_mean='occupancyMean',
                pressure_score='pressureScore',high_pressure_count='highPressureCount')
            compared=0
            for start,scopes in independent[duration]:
                window=get('/overview',dict(params,mode='HISTORICAL',selectedStartSec=start))
                schema('OverviewPage',window)
                network=scopes['network',None,None]
                for old,public in names.items():
                    if public not in window['kpis']:
                        continue
                    reference=network.get(old)
                    if reference is not None:
                        for field,value in reference.items():
                            observed=window['kpis'][public]['highIntersectionIds'] if field=='high_intersections' else window['kpis'][public][field]
                            assert _same(value,observed),(duration,start,old,field)
                rank={r['intersectionId']:r for r in window['ranking']['rows']}
                wanted=sorted(rank,key=lambda node:(-scopes['intersection',node,None]['pressure_score']['value'],node))
                assert [r['intersectionId'] for r in window['ranking']['rows']]==wanted
                assert [r['rank'] for r in window['ranking']['rows']]==list(range(1,len(wanted)+1))
                for node in rank:
                    reference=scopes['intersection',node,None]
                    for field,value in reference['pressure_score'].items():
                        assert _same(value,rank[node]['score'][field])
                    assert reference['worst_pressure_direction']==([rank[node]['worstPressureDirection'][k]
                        for k in ('intersectionId','directionId')] if rank[node]['worstPressureDirection'] else None)
                    assert reference['worst_queue_direction']==([rank[node]['worstQueueDirection'][k]
                        for k in ('intersectionId','directionId')] if rank[node]['worstQueueDirection'] else None)
                    direction=scopes['direction',*reference['worst_pressure_direction']]
                    for old,public in names.items():
                        if public in rank[node]['worstPressureMetrics']:
                            for field,value in direction[old].items():
                                assert _same(value,rank[node]['worstPressureMetrics'][public][field])
                    detail=get('/intersections/'+node,dict(selectionToken=window['selectionToken']))
                    schema('IntersectionDetailPage',detail)
                    for direction in detail['selectedDirections']:
                        reference=scopes['direction',node,direction['directionId']]
                        for old,public in names.items():
                            if old not in reference or public not in direction['metrics']:
                                continue
                            for field,value in reference[old].items():
                                assert _same(value,direction['metrics'][public][field]),(duration,start,node,public,field)
                compared+=1
                write(output/f'window-{duration}-{start}.json',window)
            write(output/f'oracle-{duration}.json',dict(windowsCompared=compared,sourceEvents=source_counts['events'],
                reference='Independent stage_a_oracle source reconstruction; no new capture/materialization'))
            for range_name in ('LAST_5M','LAST_15M','LAST_30M'):
                get('/overview',dict(runKey=args.run_key,duration=duration,range=range_name))
                samples[-1]['requestedRange']=range_name
                # Retained source clamps these requests to 600s; this is not
                # long-range capacity evidence.
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures=[executor.submit(get,'/overview',dict(runKey=args.run_key,duration=60,range='LAST_5M')) for _ in range(2)]
            for future in futures:
                schema('OverviewPage',future.result())
    after=hashes()
    write(output/'retained-integrity-after.json',after)
    write(output/'request-diagnostics.json',samples)
    if before!=after:
        raise RuntimeError('Retained files changed during probe; inspect writer/service inventory')
    write(output/'probe-result.json',dict(status='PROBE_PASS',scope='Both-duration latest KPI/schema/all-window independent oracle/direction detail and finite requests',
        transport='DIRECT_INTERNAL_PYTHON' if args.internal else 'AUTHENTICATED_PUBLIC_SPRING',
        longRangePhysicalCapacity='NOT_VERIFIED',remaining='Physical failure fixtures, process/container memory and full B-AC evidence remain separate gates'))
    print('Scoped physical probe passed; complete B-AC acceptance is a separate gate.')


if __name__=='__main__':
    main()
