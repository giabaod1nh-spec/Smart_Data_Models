"""Historical Python equivalence reference; normal acceptance runs Java directly.

Uses the existing retained CH and local PostgreSQL. No source services, Gold
writers, migrations or metric data writes. The only CH mutation is provisioning
and removing this runner's uniquely named SELECT-only service account.
"""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import threading
import time

import httpx
import psutil

ROOT=Path(__file__).resolve().parents[1]
CONTAINER='stage-a-physical-e2-8d902990'
DATABASE='stage_a_probe_8d90299081254468'
RUN='ef54f19d13faa88557383f1841e39480c98270021af89ba9e9eb46d065ac9ebb'
DOCKER=['docker']+(['--context',os.environ['STAGE_B_DOCKER_CONTEXT']] if os.environ.get('STAGE_B_DOCKER_CONTEXT') else [])


def docker(*args,input=None):
    result=subprocess.run(DOCKER+list(args),input=input,text=True,capture_output=True,check=False)
    if result.returncode:
        raise RuntimeError('Docker operation failed: '+args[0])
    return result.stdout.strip()


def write(path,data):
    path.write_text(json.dumps(data,indent=2,allow_nan=False)+'\n',encoding='utf-8')


def retained_physical_integrity():
    selections=["SELECT '"+grain+"' AS grain,result_id,row_key,row_hash,hex(SHA256(payload_json)) AS actual_hash FROM "+
        DATABASE+'.gold_v1_'+grain+'_window' for grain in ('direction','intersection','network')]
    sql='SELECT * FROM ('+' UNION ALL '.join(selections)+') ORDER BY grain,result_id,row_key,row_hash,actual_hash FORMAT TSV'
    rows=docker('exec',CONTAINER,'clickhouse-client','--query',sql)
    return dict(rows=len(rows.splitlines()),sha256=hashlib.sha256(rows.encode()).hexdigest(),
        scope='Sorted immutable physical row identities, stored hashes and SHA256 of each actual payload, including duplicates')


def main():
    global CONTAINER,DATABASE
    parser=argparse.ArgumentParser()
    parser.add_argument('--evidence-dir',type=Path,required=True)
    parser.add_argument('--registry',type=Path,required=True)
    parser.add_argument('--python-reference',action='store_true',
        help='Explicit historical Python reference only; normal serving is Spring-only')
    parser.add_argument('--internal-only',action='store_true',help='Verify physical Python path; public ADMIN chain remains unverified')
    parser.add_argument('--failure-checks',action='store_true',help='Exercise owned retained CH stop/restart and cached internal read recovery')
    parser.add_argument('--connection-file',type=Path,help='Private JSON with existing local datasource/admin environment overrides; never copied to evidence')
    parser.add_argument('--container',default=CONTAINER,help='Explicit owned disposable ClickHouse container')
    parser.add_argument('--database',default=DATABASE,help='Explicit isolated Gold database')
    parser.add_argument('--allocation-file',type=Path,
        default=ROOT/'.pytest_cache/stage-a-e2e-e2-8d902990-isolated/gold-checkpoint.txt')
    parser.add_argument('--public-cases',action='store_true',help='Finite public negatives/navigation on an additional disposable physical fixture; reuses prior all-window oracle evidence')
    args=parser.parse_args()
    if not args.python_reference:
        from scripts.run_java_gold_retained_acceptance import main as java_acceptance
        sys.argv=[sys.argv[0],'--registry',str(args.registry),'--output',str(args.evidence_dir),'--container',args.container]
        raise SystemExit(java_acceptance())
    import re
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}',args.container) or not re.fullmatch(r'stage_a_probe_[0-9a-f]{16}',args.database):
        raise ValueError('Expected a named isolated container and Stage A database')
    CONTAINER,DATABASE=args.container,args.database
    if args.public_cases and args.internal_only:
        raise ValueError('Public cases require the actual ADMIN/Spring path')
    output=args.evidence_dir.resolve()
    if not output.is_relative_to((ROOT/'.pytest_cache').resolve()) or output.exists():
        raise ValueError('Choose a new evidence directory under .pytest_cache')
    if psutil.virtual_memory().available<2_500_000_000:
        raise RuntimeError('Approved startup memory reserve is unavailable')
    # Never take over or terminate a listener this runner did not launch.
    for port in ((18095,) if args.internal_only else (8081,18095)):
        import socket
        with socket.socket() as probe:
            if probe.connect_ex(('127.0.0.1',port))==0:
                raise RuntimeError('Required owned service port is occupied')
    if docker('inspect',CONTAINER,'--format','{{.State.Status}}')!='running':
        raise RuntimeError('Retained ClickHouse must already be available')
    output.mkdir(parents=True)
    properties=dict(line.split('=',1) for line in (ROOT/'server/src/main/resources/application.properties').read_text().splitlines()
        if '=' in line and not line.startswith('#'))
    environment=dict(os.environ,GOLD_SERVING_REFERENCE_ONLY='1')
    user='stage_b_serving_'+secrets.token_hex(6)
    password=secrets.token_hex(32)
    environment.update(GOLD_SERVING_CH_USER=user,GOLD_SERVING_CH_PASSWORD=password,
        GOLD_SERVING_INTERNAL_TOKEN=secrets.token_hex(32),GOLD_SERVING_CURSOR_KEY=secrets.token_hex(32),
        GOLD_SERVING_REGISTRY_FILE=str(args.registry.resolve()),APP_GOLD_SERVING_ENABLED='true',
        APP_ANALYTICS_ENABLED='false',APP_ANALYTICS_NETWORK_OVERVIEW_ENABLED='false',
        APP_CONTROL_COMMAND_DOMAIN_ENABLED='false',APP_CONTROL_OBSERVATION_CONFIRMATION_ENABLED='false',
        APP_CONTROL_COMPATIBILITY_ADAPTERS_ENABLED='false',SPRING_JPA_HIBERNATE_DDL_AUTO='validate',
        SERVER_ADDRESS='127.0.0.1',SERVER_PORT='8081',
        STAGE_B_ADMIN_USERNAME=os.environ.get('STAGE_B_ADMIN_USERNAME',properties['app.security.admin.username']),
        STAGE_B_ADMIN_PASSWORD=os.environ.get('STAGE_B_ADMIN_PASSWORD',properties['app.security.admin.password']))
    if args.connection_file:
        from de.gold_serving.registry import read_json
        overrides,_=read_json(args.connection_file,16*1024)
        allowed={'SPRING_DATASOURCE_URL','SPRING_DATASOURCE_USERNAME','SPRING_DATASOURCE_PASSWORD',
            'STAGE_B_ADMIN_USERNAME','STAGE_B_ADMIN_PASSWORD'}
        if not set(overrides)<=allowed or not all(isinstance(value,str) for value in overrides.values()):
            raise ValueError('Private connection file accepts datasource/admin string overrides only')
        environment.update(overrides)
    if not args.internal_only:
        # Acceptance must not let startup/authentication mutate existing PG
        # business state. Hibernate validates only, and the driver/pool keep
        # every connection read-only even outside an explicit transaction.
        from urllib.parse import urlencode
        url=environment.get('SPRING_DATASOURCE_URL',properties['spring.datasource.url'])
        environment['SPRING_DATASOURCE_URL']=url+('&' if '?' in url else '?')+urlencode(dict(
            readOnly='true',readOnlyMode='always',options='-c default_transaction_read_only=on'))
        environment['SPRING_DATASOURCE_HIKARI_READ_ONLY']='true'
    config=json.loads((ROOT/'.pytest_cache/stage-a-e2e-e2-8d902990-isolated/physical-config.json').read_text())
    registry=json.loads(args.registry.read_text())
    protected=[]
    for item in registry['entries']:
        path=Path(item['checkpoint'])
        protected.extend([path,path.parent/'.stage-a-db-identity'])
        protected.extend(Path(str(path)+s) for s in ('-wal','-shm') if Path(str(path)+s).exists())
    hashes=lambda:{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in protected}
    before=hashes()
    physical_before=retained_physical_integrity()
    processes=[]
    samples=[]
    finished=threading.Event()
    def monitor():
        while not finished.wait(0.2):
            sample=dict(monotonic=time.monotonic(),availableMemory=psutil.virtual_memory().available)
            for label,process in processes:
                try:
                    memory=psutil.Process(process.pid).memory_info()
                    sample[label+'Rss']=memory.rss
                    sample[label+'LifetimePeakRss']=getattr(memory,'peak_wset',None)
                except psutil.Error: pass
            samples.append(sample)
    monitor_thread=threading.Thread(target=monitor,daemon=True)
    account_created=False
    fixtures=ExitStack()
    status='RUN_FAILED'
    try:
        docker('exec','-i',CONTAINER,'clickhouse-client','--multiquery',input=
            "CREATE USER "+user+" IDENTIFIED WITH sha256_password BY '"+password+"';\n")
        account_created=True
        sql='\n'.join('GRANT SELECT ON '+DATABASE+'.gold_v1_'+grain+'_window TO '+user+';'
            for grain in ('direction','intersection','network'))
        docker('exec','-i',CONTAINER,'clickhouse-client','--multiquery',input=sql)
        case_context=None
        if args.public_cases:
            from scripts.verify_stage_b_public_cases import fixture
            case_context=fixtures.enter_context(fixture(output))
            environment.update(case_context.environment)
            combined=dict(registry,entries=registry['entries']+[case_context.entry])
            private_registry=output/'registry-with-disposable.json'
            write(private_registry,combined)
            environment['GOLD_SERVING_REGISTRY_FILE']=str(private_registry)
        with ExitStack() as stack:
            def launch(label,command,*,cwd=ROOT):
                log=stack.enter_context((output/(label+'.log')).open('w',encoding='utf-8'))
                process=subprocess.Popen(command,cwd=cwd,env=environment,stdout=log,stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                processes.append((label,process))
                return process
            launch('python',[sys.executable,'-B','-m','de.gold_serving.main'])
            if not args.internal_only:
                java_home=environment.get('JAVA_HOME')
                java=str(Path(java_home)/'bin'/('java.exe' if os.name=='nt' else 'java')) if java_home else shutil.which('java')
                if not java or not Path(java).is_file():
                    raise RuntimeError('Configure a Java21 JDK with JAVA_HOME or PATH')
                launch('spring',[java,'-Xms64m','-Xmx384m',
                    '-jar',str(ROOT/'server/target/server-0.0.1-SNAPSHOT.jar')],cwd=output)
            monitor_thread.start()
            until=time.monotonic()+60
            with httpx.Client(timeout=3) as http:
                while time.monotonic()<until:
                    if any(process.poll() is not None for _,process in processes):
                        raise RuntimeError('Owned acceptance service exited during startup; inspect private logs')
                    if psutil.virtual_memory().available<1024**3:
                        raise RuntimeError('Runtime memory floor reached')
                    try:
                        internal=http.get('http://127.0.0.1:18095/internal/gold/v1/health',
                            headers={'Authorization':'Bearer '+environment['GOLD_SERVING_INTERNAL_TOKEN']})
                        public=None if args.internal_only else http.get('http://127.0.0.1:8081/api/analytics/v1/runs')
                        if internal.status_code==200 and (public is None or public.status_code==401): break
                    except httpx.TransportError: pass
                    time.sleep(0.2)
                else: raise RuntimeError('Owned service startup deadline exhausted')
                if not args.internal_only:
                    login=http.post('http://127.0.0.1:8081/api/auth/login',json=dict(
                        username=environment['STAGE_B_ADMIN_USERNAME'],password=environment['STAGE_B_ADMIN_PASSWORD']))
                    if login.status_code!=200: raise RuntimeError('Configured existing ADMIN login failed')
                ready=http.get('http://127.0.0.1:18095/internal/gold/v1/ready',
                    headers={'Authorization':'Bearer '+environment['GOLD_SERVING_INTERNAL_TOKEN']}) if args.internal_only else http.get(
                        'http://127.0.0.1:8081/api/analytics/v1/readiness')
                write(output/'readiness.json',dict(status=ready.status_code,body=ready.json()))
                if ready.status_code!=200: raise RuntimeError('Physical readiness rejected')
            write(output/'service-inventory.json',dict(containers=docker('ps','--format','{{.Names}}|{{.Status}}|{{.Ports}}').splitlines(),
                ownedProcesses=[dict(label=label,pid=process.pid) for label,process in processes],
                postgres='Existing host listener on5432; Hibernate validate only',
                springExternalDatasource=True,springWorkingDirectoryIsCheckoutRoot=False,
                javaResolution='JAVA_HOME or PATH',privateConnectionFileIsOptionalHarnessInput=True,
                legacyAnalytics=False,control=False,sourcePipelineStarted=False))
            if case_context:
                from scripts.verify_stage_b_public_cases import verify
                old_token=verify(case_context,environment,output)
                old_python=next(p for label,p in processes if label=='python')
                old_python.terminate()
                old_python.wait(timeout=10)
                processes[:]=[(label,p) for label,p in processes if label!='python']
                # Keep the same secrets/registry while the in-memory session
                # instance changes; old valid-MAC handles must become410.
                restarted=launch('python-restarted',[sys.executable,'-B','-m','de.gold_serving.main'])
                until=time.monotonic()+15
                with httpx.Client(timeout=3) as http:
                    while time.monotonic()<until:
                        if restarted.poll() is not None: raise RuntimeError('Restarted adapter exited')
                        try:
                            health=http.get('http://127.0.0.1:18095/internal/gold/v1/health',headers={
                                'Authorization':'Bearer '+environment['GOLD_SERVING_INTERNAL_TOKEN']})
                            if health.status_code==200: break
                        except httpx.TransportError: pass
                        time.sleep(0.1)
                    else: raise RuntimeError('Adapter restart deadline exhausted')
                    login=http.post('http://127.0.0.1:8081/api/auth/login',json=dict(
                        username=environment['STAGE_B_ADMIN_USERNAME'],password=environment['STAGE_B_ADMIN_PASSWORD']))
                    if login.status_code!=200: raise RuntimeError('ADMIN login after adapter restart failed')
                    expired=http.get('http://127.0.0.1:8081/api/analytics/v1/intersections/A',params={'selectionToken':old_token})
                    if expired.status_code!=410: raise RuntimeError('Old session did not expire after actual adapter restart')
                    fresh=http.get('http://127.0.0.1:8081/api/analytics/v1/overview',params=dict(
                        runKey=case_context.key,duration=60,range='LAST_5M',pageSize=1))
                    if fresh.status_code!=200: raise RuntimeError('Fresh selection failed after adapter restart')
                    write(output/'public-restart.json',dict(status='PASS',oldSessionStatus=expired.status_code,freshSelectionStatus=fresh.status_code))
                    # An adapter token error must not become a dashboard401.
                    restarted.terminate()
                    restarted.wait(timeout=10)
                    processes[:]=[(label,p) for label,p in processes if label!='python-restarted']
                    original_token=environment['GOLD_SERVING_INTERNAL_TOKEN']
                    environment['GOLD_SERVING_INTERNAL_TOKEN']=secrets.token_hex(32)
                    wrong=launch('python-wrong-token',[sys.executable,'-B','-m','de.gold_serving.main'])
                    until=time.monotonic()+15
                    while time.monotonic()<until:
                        if wrong.poll() is not None: raise RuntimeError('Wrong-token fixture adapter exited')
                        try:
                            health=http.get('http://127.0.0.1:18095/internal/gold/v1/health',headers={
                                'Authorization':'Bearer '+environment['GOLD_SERVING_INTERNAL_TOKEN']})
                            if health.status_code==200: break
                        except httpx.TransportError: pass
                        time.sleep(0.1)
                    else: raise RuntimeError('Wrong-token adapter startup deadline exhausted')
                    denied=http.get('http://127.0.0.1:8081/api/analytics/v1/runs')
                    authenticated=http.get('http://127.0.0.1:8081/api/auth/me')
                    if denied.status_code!=502 or authenticated.status_code!=200:
                        raise RuntimeError('Internal authentication failure confused the public session')
                    wrong.terminate()
                    wrong.wait(timeout=10)
                    processes[:]=[(label,p) for label,p in processes if label!='python-wrong-token']
                    environment['GOLD_SERVING_INTERNAL_TOKEN']=original_token
                    restored=launch('python-restored',[sys.executable,'-B','-m','de.gold_serving.main'])
                    until=time.monotonic()+15
                    while time.monotonic()<until:
                        if restored.poll() is not None: raise RuntimeError('Restored adapter exited')
                        try:
                            good=http.get('http://127.0.0.1:8081/api/analytics/v1/runs')
                            if good.status_code==200: break
                        except httpx.TransportError: pass
                        time.sleep(0.1)
                    else: raise RuntimeError('Restored public catalog deadline exhausted')
                    write(output/'public-auth-isolation.json',dict(status='PASS',wrongInternalTokenStatus=denied.status_code,
                        dashboardSessionStatus=authenticated.status_code,restoredCatalogStatus=good.status_code,
                        wrongTokenErrorCode=denied.json()['error']['code']))
                result=type('Result',(),dict(returncode=0,stdout='Public physical cases passed; prior all-window oracle evidence reused.\n',stderr=''))()
            else:
                result=subprocess.run([sys.executable,'-B','-m','scripts.verify_stage_b_gold_serving',
                '--run-key',RUN,'--evidence-dir',str(output/'public-probe'),
                '--allocation-file',str(args.allocation_file.resolve()),
                '--source-outbox',config['outbox']]+(['--internal','--base-url','http://127.0.0.1:18095'] if args.internal_only else []),
                cwd=ROOT,env=environment,capture_output=True,text=True)
            (output/'public-probe.log').write_text(result.stdout+result.stderr,encoding='utf-8')
            write(output/'container-memory.json',dict(sample=docker('stats','--no-stream','--format','{{.Name}}|{{.MemUsage}}',CONTAINER),
                scope='Finite sample, not peak RSS'))
            if result.returncode: raise RuntimeError('Public physical probe failed; inspect private evidence')
            if args.failure_checks:
                with httpx.Client(base_url='http://127.0.0.1:18095',timeout=10,
                        headers={'Authorization':'Bearer '+environment['GOLD_SERVING_INTERNAL_TOKEN']}) as http:
                    args60=dict(runKey=RUN,duration=60,range='LAST_5M')
                    initial=http.get('/internal/gold/v1/overview',params=args60)
                    initial.raise_for_status()
                    token=initial.json()['selectionToken']
                    path='/internal/gold/v1/intersections/A'
                    try:
                        docker('stop','--time','5',CONTAINER)
                        failed=http.get(path,params={'selectionToken':token})
                        if failed.status_code!=503 or failed.json()['error']['code']!='GOLD_CLICKHOUSE_UNAVAILABLE':
                            raise RuntimeError('Cached page did not fail closed during actual CH outage')
                    finally:
                        if psutil.virtual_memory().available<2_500_000_000:
                            raise RuntimeError('Startup reserve unavailable for owned CH recovery')
                        docker('start',CONTAINER)
                    until=time.monotonic()+15
                    while time.monotonic()<until:
                        recovered=http.get(path,params={'selectionToken':token})
                        if recovered.status_code==200: break
                        if recovered.status_code!=503:
                            raise RuntimeError('Unexpected actual recovery status')
                        time.sleep(0.2)
                    else: raise RuntimeError('Actual CH recovery deadline exhausted')
                    unauthorized=http.get('/internal/gold/v1/health',headers={'Authorization':'Bearer invalid'})
                    if unauthorized.status_code!=401: raise RuntimeError('Internal authentication bypass')
                    time.sleep(0.1)
                    idle_before=(output/'python.log').stat().st_size
                    time.sleep(1)
                    idle_after=(output/'python.log').stat().st_size
                    write(output/'live-failures.json',dict(outageStatus=failed.status_code,
                        outageCode=failed.json()['error']['code'],sameSessionRecoveredStatus=recovered.status_code,
                        internalBadTokenStatus=unauthorized.status_code,idleSeconds=1,
                        idleLogBytesBefore=idle_before,idleLogBytesAfter=idle_after,
                        noScheduledActivityObserved=idle_before==idle_after))
            status='INTERNAL_PHYSICAL_PASS' if args.internal_only else 'SCOPED_PHYSICAL_PASS'
    finally:
        finished.set()
        for _,process in reversed(processes):
            if process.poll() is None:
                process.terminate()
                try: process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
        if monitor_thread.ident: monitor_thread.join(2)
        fixtures.close()
        if account_created:
            docker('exec','-i',CONTAINER,'clickhouse-client','--query','DROP USER '+user)
        after=hashes()
        physical_after=retained_physical_integrity()
        write(output/'process-memory.json',dict(samples=samples,scope='200ms sampled owned process RSS, not an exact peak'))
        write(output/'runner-result.json',dict(status=status,originalAuthorityUnchanged=before==after,
            originalPhysicalRowsUnchanged=physical_before==physical_after,
            physicalRowsBefore=physical_before,physicalRowsAfter=physical_after,
            hashesBefore=before,hashesAfter=after,ownedServicesStopped=True,temporaryAccountRemoved=account_created))
        if before!=after: raise RuntimeError('Original authority hash changed')
        if physical_before!=physical_after: raise RuntimeError('Original physical row identities/payloads changed')
    print(status+'; full mandatory acceptance remains a separate audit')


if __name__=='__main__':
    main()
