"""Exercise the authenticated Analytics page requests through the Vite proxy."""
import concurrent.futures
import http.cookiejar
import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE = 'http://localhost:5173'
RUN = '668f45ab-c548-46af-91ab-3400190d0458'
REPORT = Path(__file__).resolve().parents[2] / 'gold-memory-evidence-20261215/analytics-concurrent-acceptance.json'


def main():
    cookies = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookies))
    credentials = json.dumps({'username':os.getenv('ANALYTICS_TEST_USER','admin'),
                              'password':os.getenv('ANALYTICS_TEST_PASSWORD','admin123')}).encode()
    with opener.open(urllib.request.Request(BASE+'/api/auth/login',data=credentials,
            headers={'Content-Type':'application/json'}),timeout=15) as response:
        assert json.load(response)['status']==200
    cookie = '; '.join(c.name+'='+c.value for c in cookies)
    def get(path, params=None):
        url=BASE+path+('?' + urllib.parse.urlencode(params) if params else '')
        start=time.monotonic()
        with urllib.request.urlopen(urllib.request.Request(url,headers={'Cookie':cookie}),timeout=15) as response:
            data=json.load(response)
        elapsed=round(time.monotonic()-start,3)
        assert data['status']==200 and elapsed<15,(path,elapsed,data.get('message'))
        return data['data'],dict(path=path,params=params,status=200,seconds=elapsed)
    def dataset(name, filters=None):
        pages=[]
        items=[]
        publication=None
        for page in range(50):
            data,record=get(f'/api/analytics/runs/{RUN}/{name}',
                dict(purpose='OPERATIONAL_60',page=page,**(filters or {})))
            if publication is None: publication=data['publication']
            assert publication==data['publication'],'Publication changed during pagination'
            pages.append(record)
            items.extend(data['items'])
            if not data['hasMore']:
                return dict(dataset=name,items=len(items),pages=pages,publication=publication),items
        raise AssertionError('Dataset exceeds frontend pagination limit')
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        catalog=pool.submit(get,'/api/analytics/runs')
        metadata=pool.submit(get,f'/api/analytics/runs/{RUN}')
        jobs={name:pool.submit(dataset,name) for name in
              ('network','evaluation','intersections','directions','lanes','movements')}
        results={name:job.result() for name,job in jobs.items()}
        catalog_data,catalog_record=catalog.result()
        _,metadata_record=metadata.result()
    intersections=results['intersections'][1]
    assert intersections,'Expected published intersection windows in the fixture run'
    chosen=intersections[0]
    filters=dict(intersectionId=chosen['scopeId'],startTime=chosen['startTime'],endTime=chosen['endTime'])
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        filtered=list(pool.map(lambda name:dataset(name,filters)[0],('directions','lanes','movements')))
    records=[record for summary,_ in results.values() for record in summary['pages']]
    records += [record for summary in filtered for record in summary['pages']]
    records += [catalog_record,metadata_record]
    report=dict(passed=True,run=RUN,requests=len(records),max_request_seconds=max(r['seconds'] for r in records),
        catalog_items=len(catalog_data['items']),datasets=[summary for summary,_ in results.values()],
        filtered=filtered,catalog=catalog_record,metadata=metadata_record)
    REPORT.write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(dict(passed=True,requests=report['requests'],max_request_seconds=report['max_request_seconds'],
        datasets={name:summary['items'] for name,(summary,_) in results.items()},
        filtered={summary['dataset']:summary['items'] for summary in filtered}),indent=2))


if __name__=='__main__':
    main()
