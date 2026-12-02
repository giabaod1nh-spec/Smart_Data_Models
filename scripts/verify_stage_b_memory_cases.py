"""Finite per-case high-water memory checks; each case owns fresh processes.

No password literals, source workers, original data mutations or broad test
reruns. The existing retained CH is restarted between five finite workloads so
its kernel VmHWM belongs to the stated case (including service startup).
"""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import time
from urllib.parse import urlencode

import httpx
import psutil

from de.gold_serving.registry import read_json
from scripts.run_stage_b_retained_acceptance import ROOT,CONTAINER,docker,retained_physical_integrity,write
from scripts.verify_stage_b_public_cases import fixture


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--connection-file',type=Path)
    parser.add_argument('--evidence-dir',type=Path,required=True)
    parser.add_argument('--python-reference',action='store_true',help='Opt in to the historical Python capacity reference')
    args=parser.parse_args()
    if not args.python_reference:
        parser.error('Historical Python capacity runner is retired. Use scripts.run_java_gold_physical_acceptance for Spring-only functional acceptance.')
    output=args.evidence_dir.resolve()
    if not output.is_relative_to((ROOT/'.pytest_cache').resolve()) or output.exists():
        raise ValueError('Choose a fresh ignored evidence directory')
    if psutil.virtual_memory().available<2_500_000_000: raise RuntimeError('Startup reserve unavailable')
    output.mkdir(parents=True)
    environment=dict(os.environ,GOLD_SERVING_REFERENCE_ONLY='1')
    if args.connection_file:
        config,_=read_json(args.connection_file,16384)
        allowed={'SPRING_DATASOURCE_URL','SPRING_DATASOURCE_USERNAME','SPRING_DATASOURCE_PASSWORD','STAGE_B_ADMIN_USERNAME','STAGE_B_ADMIN_PASSWORD'}
        if not set(config)<=allowed or not all(isinstance(v,str) for v in config.values()): raise ValueError('Invalid private override')
        environment.update(config)
    required=('SPRING_DATASOURCE_URL','SPRING_DATASOURCE_USERNAME','SPRING_DATASOURCE_PASSWORD')
    if not all(environment.get(k) for k in required): raise RuntimeError('Configure an external datasource; no credential fallback')
    source=dict(line.split('=',1) for line in (ROOT/'server/src/main/resources/application.properties').read_text().splitlines()
        if '=' in line and not line.startswith('#'))
    environment.update(STAGE_B_ADMIN_USERNAME=environment.get('STAGE_B_ADMIN_USERNAME',source['app.security.admin.username']),
        STAGE_B_ADMIN_PASSWORD=environment.get('STAGE_B_ADMIN_PASSWORD',source['app.security.admin.password']),
        GOLD_SERVING_INTERNAL_TOKEN=secrets.token_hex(32),GOLD_SERVING_CURSOR_KEY=secrets.token_hex(32),
        SERVER_ADDRESS='127.0.0.1',SERVER_PORT='8081',APP_GOLD_SERVING_ENABLED='true',
        APP_ANALYTICS_ENABLED='false',APP_ANALYTICS_NETWORK_OVERVIEW_ENABLED='false',
        APP_CONTROL_COMMAND_DOMAIN_ENABLED='false',APP_CONTROL_OBSERVATION_CONFIRMATION_ENABLED='false',
        APP_CONTROL_COMPATIBILITY_ADAPTERS_ENABLED='false',SPRING_JPA_HIBERNATE_DDL_AUTO='validate',
        SPRING_DATASOURCE_HIKARI_READ_ONLY='true')
    url=environment['SPRING_DATASOURCE_URL']
    environment['SPRING_DATASOURCE_URL']=url+('&' if '?' in url else '?')+urlencode(dict(
        readOnly='true',readOnlyMode='always',options='-c default_transaction_read_only=on'))
    home=environment.get('JAVA_HOME')
    java=str(Path(home)/'bin'/('java.exe' if os.name=='nt' else 'java')) if home else shutil.which('java')
    if not java or not Path(java).is_file(): raise RuntimeError('Configure Java21 with JAVA_HOME or PATH')
    original=retained_physical_integrity()
    results=[]
    with ExitStack() as fixtures:
        folder60=output/'fixture-60'; folder60.mkdir()
        folder300=output/'fixture-300'; folder300.mkdir()
        small=fixtures.enter_context(fixture(folder60,duration=60,count=30,directions=('East',),cutoff=1800))
        near=fixtures.enter_context(fixture(folder300,duration=300,count=120,directions=('East',),cutoff=36000))
        for name,case,duration,selector in (
            ('selected-60',small,60,dict(range='CUSTOM',fromSec=1740,toSec=1800)),
            ('last5m-60',small,60,dict(range='LAST_5M')),
            ('last15m-60',small,60,dict(range='LAST_15M')),
            ('last30m-60',small,60,dict(range='LAST_30M')),
            ('nearcap-300',near,300,dict(range='FULL_RUN'))):
            case_dir=output/name; case_dir.mkdir()
            registry=case_dir/'registry.json'
            write(registry,dict(version=1,entries=[case.entry]))
            child=dict(environment,**case.environment,GOLD_SERVING_REGISTRY_FILE=str(registry))
            docker('stop','--timeout','5',CONTAINER)
            if psutil.virtual_memory().available<2_500_000_000: raise RuntimeError('Startup reserve unavailable')
            docker('start',CONTAINER)
            # Wait for the actual HTTP listener; sandbox absence is not host state.
            with httpx.Client(timeout=1) as ready:
                until=time.monotonic()+15
                while time.monotonic()<until:
                    try:
                        if ready.get('http://127.0.0.1:18125/ping').status_code==200: break
                    except httpx.TransportError: pass
                    time.sleep(0.1)
                else: raise RuntimeError('Owned CH restart deadline exhausted')
            processes=[]
            try:
                with ExitStack() as files:
                    for label,command,cwd in (
                        ('python',[sys.executable,'-B','-m','de.gold_serving.main'],ROOT),
                        ('spring',[java,'-Xms64m','-Xmx384m','-jar',str(ROOT/'server/target/server-0.0.1-SNAPSHOT.jar')],case_dir)):
                        log=files.enter_context((case_dir/(label+'.log')).open('w',encoding='utf-8'))
                        processes.append((label,subprocess.Popen(command,cwd=cwd,env=child,stdout=log,stderr=subprocess.STDOUT,
                            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))))
                    with httpx.Client(base_url='http://127.0.0.1:8081',timeout=12) as http:
                        until=time.monotonic()+45
                        while time.monotonic()<until:
                            if any(p.poll() is not None for _,p in processes): raise RuntimeError('Owned case service exited')
                            if psutil.virtual_memory().available<1024**3: raise RuntimeError('Runtime memory floor reached')
                            try:
                                if http.get('/api/analytics/v1/runs',timeout=1).status_code==401: break
                            except httpx.TransportError: pass
                            time.sleep(0.1)
                        else: raise RuntimeError('Case startup deadline exhausted')
                        login=http.post('/api/auth/login',json=dict(username=child['STAGE_B_ADMIN_USERNAME'],password=child['STAGE_B_ADMIN_PASSWORD']))
                        if login.status_code!=200: raise RuntimeError('Existing ADMIN login failed')
                        calls=[]
                        for temperature in ('cold','warm'):
                            started=time.perf_counter()
                            response=http.get('/api/analytics/v1/overview',params=dict(runKey=case.key,duration=duration,pageSize=12,**selector))
                            if response.status_code!=200: raise RuntimeError('Finite case request failed: '+str(response.status_code))
                            calls.append(dict(kind=temperature,seconds=time.perf_counter()-started,responseBytes=len(response.content),
                                expectedWindows=response.json()['data']['analysis']['expectedWindows']))
                        memory={}
                        for label,process in processes:
                            info=psutil.Process(process.pid).memory_info()
                            memory[label]=dict(rss=info.rss,lifetimePeakRss=getattr(info,'peak_wset',None))
                        proc=docker('exec',CONTAINER,'cat','/proc/1/status')
                        kernel={k:v.strip() for line in proc.splitlines() if ':' in line for k,v in [line.split(':',1)] if k in ('Name','VmRSS','VmHWM')}
                        row=dict(case=name,status='PASS',duration=duration,calls=calls,ownedProcessMemory=memory,
                            clickhouse=kernel,hostAvailable=psutil.virtual_memory().available,
                            peakScope='Fresh Python/Spring/CH processes for this cold+warm case, including startup; one-intersection fixture')
                        write(case_dir/'result.json',row)
                        results.append(row)
                        print(json.dumps(dict(case=name,status='PASS')),flush=True)
            finally:
                for _,process in reversed(processes):
                    if process.poll() is None:
                        process.terminate()
                        try: process.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            process.kill(); process.wait(timeout=5)
    after=retained_physical_integrity()
    if after!=original: raise RuntimeError('Original retained physical rows changed')
    write(output/'result.json',dict(status='PASS',cases=results,retainedPhysicalBefore=original,
        retainedPhysicalAfter=after,retainedPhysicalUnchanged=True,postgresReadOnly=True,
        scope='Five finite isolated serving cases; no source-ingestion or sustained benchmark'))


if __name__=='__main__': main()
