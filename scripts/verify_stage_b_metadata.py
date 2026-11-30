"""Read-only HTTP metadata probe against an operator registry; no CH access."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import secrets

import httpx
import jsonschema

from de.gold_serving.app import create_app
from de.gold_serving.registry import Registry

ROOT=Path(__file__).resolve().parents[1]


async def probe(registry_path):
    registry=Registry(registry_path)
    secret=secrets.token_urlsafe(48)
    app=create_app(registry,internal_token=secret,cursor_key=secrets.token_urlsafe(48))
    contract=json.loads((ROOT/'contracts/gold-serving-internal-v1.openapi.yaml').read_text())
    def validate(name,value):
        jsonschema.Draft202012Validator(dict(contract,**{'$ref':'#/components/schemas/'+name})).validate(value)
    def hashes():
        values={}
        for key,entry in registry.entries.items():
            paths=[entry.checkpoint,entry.checkpoint.parent/'.stage-a-db-identity']
            wal=Path(str(entry.checkpoint)+'-wal')
            if wal.exists(): paths.append(wal)
            values[key]={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
        return values
    before=hashes()
    results={}
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test',
                                    headers={'Authorization':'Bearer '+secret}) as client:
            catalog=await client.get('/internal/gold/v1/runs')
            assert catalog.status_code==200,catalog.text
            validate('RunPage',catalog.json())
            results['catalog']=catalog.json()
            for key in registry.entries:
                detail=await client.get('/internal/gold/v1/runs/'+key)
                assert detail.status_code==200,detail.text
                validate('RunDetail',detail.json())
                results[key]={}
                for duration in (60,300):
                    params=dict(runKey=key,duration=duration,range='CUSTOM',fromSec=0,toSec=600)
                    result=await client.get('/internal/gold/v1/publication',params=params)
                    assert result.status_code==200,result.text
                    validate('Publication',result.json())
                    conditioned=await client.get('/internal/gold/v1/publication',params=params,
                                                  headers={'If-None-Match':result.headers['etag']})
                    assert conditioned.status_code==304
                    results[key][duration]=dict(publication=result.json(),conditionalStatus=304)
    after=hashes()
    assert before==after,'Retained authority file hashes changed during metadata probe'
    return dict(status='METADATA_PROBE_PASS',physicalRowsRead=0,physicalVerification='NOT_RUN',
                authorityHashesBefore=before,authorityHashesAfter=after,results=results)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--registry',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    output=args.output.resolve()
    if not output.is_relative_to((ROOT/'.pytest_cache').resolve()) or output.exists():
        raise ValueError('Choose a new ignored metadata evidence path')
    result=asyncio.run(probe(args.registry))
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(result,indent=2)+'\n')
    print('Retained catalog and 60s/300s publication metadata passed; zero physical rows read; authority hashes unchanged.')


if __name__=='__main__':
    main()
