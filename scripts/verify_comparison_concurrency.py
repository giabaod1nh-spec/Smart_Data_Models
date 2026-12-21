"""Authenticated comparison acceptance using the two runs from the reported error."""
import concurrent.futures
import http.cookiejar
import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE='http://localhost:5173'
FIXED='f9a224d5-0218-41b1-9de3-807356f2ada1'
ADAPTIVE='ff7f76ef-8f49-4ac5-baed-692b80ee46d1'


def main():
    jar=http.cookiejar.CookieJar()
    opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    login=json.dumps(dict(username=os.getenv('ANALYTICS_TEST_USER','admin'),
                         password=os.getenv('ANALYTICS_TEST_PASSWORD','admin123'))).encode()
    with opener.open(urllib.request.Request(BASE+'/api/auth/login',data=login,
                    headers={'Content-Type':'application/json'}),timeout=15) as response:
        assert json.load(response)['status']==200
    cookie='; '.join(c.name+'='+c.value for c in jar)
    def get(label,path,params=None):
        started=time.monotonic()
        url=BASE+path+('?' + urllib.parse.urlencode(params) if params else '')
        try:
            with urllib.request.urlopen(urllib.request.Request(url,headers={'Cookie':cookie}),timeout=15) as response:
                data=json.load(response)
        except Exception as error:
            raise AssertionError(f'{label} failed after {time.monotonic()-started:.3f}s: {error}') from error
        elapsed=round(time.monotonic()-started,3)
        assert data['status']==200 and elapsed<15,(label,elapsed)
        return dict(label=label,status=200,seconds=elapsed,data=data['data'])
    compare=('/api/analytics/compare',dict(fixedRunId=FIXED,adaptiveRunId=ADAPTIVE))
    # Include two identical comparison calls before the successful comparison
    # cache is populated, alongside the catalog and four OFFICIAL datasets.
    jobs=[('compare-first',*compare),('compare-concurrent',*compare),('catalog','/api/analytics/runs',None)]
    for name,run in (('fixed',FIXED),('adaptive',ADAPTIVE)):
        for dataset in ('evaluation','network'):
            jobs.append((name+'-'+dataset,f'/api/analytics/runs/{run}/{dataset}',dict(purpose='OFFICIAL')))
    with concurrent.futures.ThreadPoolExecutor(max_workers=7) as pool:
        results=list(pool.map(lambda args:get(*args),jobs))
    results.append(get('compare-repeated',*compare))
    for r in results:
        if r['label'].startswith('compare'):
            assert r['data']['compatible'] is True,r['data']
            assert len(r['data']['metrics'])==5
            assert r['data']['fixed']['publication']['runId']==FIXED
            assert r['data']['adaptive']['publication']['runId']==ADAPTIVE
            for mode in ('fixed','adaptive'):
                assert r['data'][mode]['publication']['status']=='PUBLISHED'
    # A missing publication should return an explicit incompatible comparison,
    # without inventing values or failing the HTTP request.
    missing=get('missing-publication','/api/analytics/compare',
                dict(fixedRunId=FIXED,adaptiveRunId='codex-absent-comparison-run'))
    assert missing['data']['compatible'] is False
    assert missing['data']['adaptive']['publication']['status']=='NOT_MATERIALIZED'
    assert not missing['data']['metrics']
    results.append(missing)
    report=dict(passed=True,fixed=FIXED,adaptive=ADAPTIVE,requests=len(results),
                max_request_seconds=max(r['seconds'] for r in results),responses=results)
    evidence=Path(__file__).resolve().parents[2]/'gold-memory-evidence-20261215/comparison-concurrent-acceptance.json'
    evidence.write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(dict(passed=True,requests=len(results),max_request_seconds=report['max_request_seconds'],
                         results=[{k:r[k] for k in ('label','status','seconds')} for r in results]),indent=2))


if __name__=='__main__':
    main()
