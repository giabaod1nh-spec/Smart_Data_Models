import datetime
import http.cookiejar
import json
from pathlib import Path
import urllib.request

ROOT = Path(__file__).resolve().parent
RUN = '0d9d4495-4744-41d5-87f6-c44b6e2784a7'
BASE = 'http://127.0.0.1:8085'
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
request = urllib.request.Request(BASE + '/api/auth/login',
    data=json.dumps({'username': 'admin', 'password': 'admin123'}).encode(),
    headers={'Content-Type': 'application/json'})
with opener.open(request, timeout=10) as response:
    assert response.status == 200
result = {'run': RUN, 'checked_at': datetime.datetime.now(datetime.timezone.utc).isoformat()}
for name, suffix in [('metadata', ''), ('network', '/network?purpose=OPERATIONAL_60'),
                     ('evaluation', '/evaluation?purpose=OFFICIAL')]:
    with opener.open(BASE + '/api/analytics/runs/' + RUN + suffix, timeout=30) as response:
        result[name] = json.load(response)['data']
metadata = result['metadata']['metadata']
summary = dict(run=RUN, checked_at=result['checked_at'],
    publication=result['metadata']['publication'], cutoff=metadata.get('actual_cutoff'),
    stage=metadata.get('publication_stage'), provisional=metadata.get('provisional'),
    official_status=metadata.get('official_evaluation_status'),
    network_publication=result['network']['publication'],
    network_windows=[{'start': r['startTime'], 'end': r['endTime'], 'metrics': r['metrics']}
                     for r in result['network']['items']],
    evaluation_publication=result['evaluation']['publication'],
    evaluation_items=len(result['evaluation']['items']))
result['summary'] = summary
(ROOT / 'analytics.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
print(json.dumps(summary, indent=2), flush=True)
