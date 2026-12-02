"""Prepare an owned disposable Gold authority/CH database and run Java physical tests.

Requires a running local ClickHouse and private administrator env credentials.
Creates only a fresh stage_a_probe_* database and temporary SELECT-only user.
Never starts services and never copies or changes a retained authority.
"""
import argparse,json,os,secrets,sqlite3,subprocess,threading,socket,shutil,xml.etree.ElementTree as ET
from pathlib import Path
from de.gold_runtime.business_state import IsolatedBusinessStore,BusinessState
from de.gold_runtime.business_publication import BusinessPublisher
from de.gold_runtime.business_clickhouse import IsolatedClickHouseRows
from de.tests.gold_runtime.test_stage_a_business_state import staged_v1,opened
from de.gold.business import WindowSpec,Claim,DirectionSample,compute_fixture_window,VERIFIED_DEFINITION
from de.silver.incremental_contract import canonical_bytes,canonical_hash
from contracts.observation_schedule import ObservationSchedule

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--host',default='127.0.0.1')
    parser.add_argument('--port',type=int,default=8123)
    parser.add_argument('--docker-admin-container',help='Provision a temporary acceptance administrator through this local container')
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    result=dict(status='BLOCKED',scope='owned synthetic published v1/v2 fixture; not canonical-source acceptance')
    admin=None
    database='stage_a_probe_'+secrets.token_hex(8)
    user='java_gold_reader_'+secrets.token_hex(8)
    user_created=database_created=False
    temporary_admin=None
    stop=threading.Event()
    try:
        try:
            with socket.create_connection((args.host,args.port),timeout=.5):
                pass
        except OSError:
            result['reason']='CLICKHOUSE_UNREACHABLE'
            return_code=1
            return return_code
        if args.docker_admin_container:
            temporary_admin='java_acceptance_admin_'+secrets.token_hex(8)
            admin_password=secrets.token_hex(32)
            sql="CREATE USER "+temporary_admin+" IDENTIFIED WITH sha256_password BY '"+admin_password+"';\nGRANT SELECT, INSERT, ALTER, CREATE, DROP, ACCESS MANAGEMENT ON *.* TO "+temporary_admin+" WITH GRANT OPTION;"
            provision=subprocess.run(['docker','exec','-i',args.docker_admin_container,'clickhouse-client','--multiquery'],
                input=sql,text=True,capture_output=True,timeout=15)
            if provision.returncode:
                import re
                code=re.search(r'Code: (\d+)',provision.stderr)
                result['provision_error_code']=code.group(1) if code else 'unavailable'
                result['provision_error']=provision.stderr.replace(admin_password,'<redacted>')[-1200:]
                raise RuntimeError('Temporary acceptance administrator provisioning failed')
            os.environ['GOLD_TEST_CH_ADMIN_USER']=temporary_admin
            os.environ['GOLD_TEST_CH_ADMIN_PASSWORD']=admin_password
        missing=[key for key in ('GOLD_TEST_CH_ADMIN_USER','GOLD_TEST_CH_ADMIN_PASSWORD') if key not in os.environ]
        if missing:
            result['reason']='Missing administrator environment references: '+','.join(missing)
            return 1
        import clickhouse_connect
        admin=clickhouse_connect.get_client(host=args.host,port=args.port,
            username=os.environ['GOLD_TEST_CH_ADMIN_USER'],password=os.environ['GOLD_TEST_CH_ADMIN_PASSWORD'],
            connect_timeout=1,send_receive_timeout=3)
        admin.command('CREATE DATABASE '+database)
        database_created=True
        target=IsolatedClickHouseRows(admin,database);target.initialize()
        for table in ('gold_verified_direction_fact_v1','gold_verified_window_manifest_v1','gold_verified_window_member_v1','java_unrelated_input'):
            admin.command('CREATE TABLE '+database+'.'+table+' (fixture UInt8) ENGINE=Memory')
        root=staged_v1.__wrapped__(args.output)
        identity=dict(source_namespace='live',simulation_run_id='java-physical-'+secrets.token_hex(8),
            run_generation=1,topology_digest='v1:sha256:'+'c'*64,manifest_identity='a'*64)
        run=canonical_hash(identity)
        target_identity=canonical_hash([args.host,args.port,database,False])
        with opened(root,IsolatedBusinessStore) as (store,ledger):
            state=BusinessState(store,'live',ledger.token)
            schedule=ObservationSchedule(identity['simulation_run_id'],1,'a'*64,'b'*64,identity['topology_digest'],
                (('A',('east',)),),0,30000000,1000000,1)
            with state._tx() as db:
                db.execute('PRAGMA journal_mode')
                db.execute('INSERT INTO core_run(id,identity) VALUES (?,?)',(run,canonical_bytes(identity)))
                db.execute('UPDATE core_window SET run_key=?',(run,))
                db.execute("DELETE FROM core_run WHERE id='r'")
                db.execute("UPDATE core_window SET duration=300,start=300,end=600 WHERE id='w2'")
                db.execute('INSERT INTO business_observation_schedule VALUES (?,?,?,?,?,?,?)',
                    (run,schedule.schedule_id,schedule.canonical_bytes(),'ENDED',600000000,0,600000000))
                receipt=canonical_hash(['java-acceptance-schedule',run])
                db.execute('INSERT INTO business_metadata_receipt VALUES (?,?,?)',(receipt,run,canonical_bytes({'fixture':True})))
                db.execute('INSERT INTO business_metadata_cursor VALUES (?,?,?,?,?,?,?)',
                    (run,'SCHEDULE',schedule.schedule_id,20,receipt,19,None))
                for ordinal in range(20):
                    outcome=dict(outcome='DELIVERED',events=[dict(eventId=event_id,disposition='BUNDLE_VALID')
                        for event_id in schedule.event_ids(ordinal)])
                    db.execute('INSERT INTO business_observation_slot VALUES (?,?,?,?)',
                        (run,ordinal,receipt,canonical_bytes(outcome)))
                db.execute('INSERT INTO business_runtime_binding VALUES (1,?)',(canonical_bytes(dict(run_key=run,namespace='live',
                    archive_head=None,publish_target=target_identity,pressure_definition=None)),))
                db.execute('CREATE TABLE acceptance_heartbeat(value INTEGER)')
                db.execute('INSERT INTO acceptance_heartbeat VALUES (0)')
            for version in (1,2):
                work=state.reserve_next()
                window=store.conn.execute('SELECT start,duration FROM core_window WHERE id=?',(work['window_id'],)).fetchone()
                start,duration=window
                slots=tuple(range(start*1000000,(start+duration)*1000000,30000000))
                spec=WindowSpec(start*1000000,duration,slots,(('A',('east',)),),slots[-1])
                claims=[Claim(t,t,'A','event-'+str(t),(DirectionSample('east',10,2,25.0,7.0,12.0),)) for t in slots]
                payload=compute_fixture_window(spec,claims,definition_set=VERIFIED_DEFINITION).encode()
                computation=None
                if version==2:
                    computation=dict(pressure_compute_mode='disabled_v1',pressure_enabled=False,attestations=dict(
                        members=[],slots=[],population=[],slot_states=[],method_qualification=[],pressure_definition_digest=None))
                from de.gold_runtime.business_materialization import _encode_projection
                projection=_encode_projection({'version':version,'fixture':version,'verified_input':computation})
                state.finish(ledger,work,'proof-'+str(version),0,projection,definition_set=VERIFIED_DEFINITION,
                    source_semantics='silver_observation_metadata_v1',coverage_policy='isolated_strict_v1',
                    population_digest=canonical_hash([['A',['east']]]),metadata_digest=canonical_hash([]),computation=computation)
                publisher=BusinessPublisher(state,target)
                obligation=store.conn.execute('SELECT id,projection_hash FROM business_obligation WHERE window_id=?',(work['window_id'],)).fetchone()
                publisher.save_computed(obligation['id'],obligation['projection_hash'],payload)
                assert publisher.publish_once()=='PUBLISHED'
        password=secrets.token_hex(32)
        admin.command('CREATE USER '+user+" IDENTIFIED WITH sha256_password BY '"+password+"'")
        user_created=True
        for table in ('direction','intersection','network'):
            admin.command('GRANT SELECT ON '+database+'.gold_v1_'+table+'_window TO '+user)
        registry=dict(version=1,entries=[dict(entryId='java-physical',checkpoint=str((root/'checkpoint.sqlite3').resolve()),
            expectedRunKey=run,expectedRunIdentity=identity,namespace='live',
            clickhouseTarget=dict(host=args.host,port=args.port,database=database,secure=False,
                usernameEnv='JAVA_GOLD_READ_USER',passwordEnv='JAVA_GOLD_READ_PASSWORD'),
            expectedPublishTarget=target_identity,expectedPressureDefinitionDigest=None,sourceApplicability=None)])
        registry_path=args.output/'registry.json';registry_path.write_text(json.dumps(registry),encoding='utf-8')
        writer_command=args.output/'writer-command.json'
        def concurrent_writer():
            with sqlite3.connect(root/'checkpoint.sqlite3',timeout=1) as db:
                db.execute('PRAGMA journal_mode=WAL')
                while not stop.wait(.05):
                    try:
                        if writer_command.exists():
                            command=json.loads(writer_command.read_text())
                            if command.get('action')=='invalidate':
                                db.execute("UPDATE core_window SET generation=generation+1 WHERE start=0")
                                db.commit()
                                writer_command.unlink()
                                writer_command.with_suffix('.ack').write_text('invalidated')
                        db.execute('UPDATE acceptance_heartbeat SET value=value+1');db.commit()
                    except sqlite3.OperationalError:
                        db.rollback()
        writer=threading.Thread(target=concurrent_writer,daemon=True);writer.start()
        environment=dict(os.environ,JAVA_GOLD_READ_USER=user,JAVA_GOLD_READ_PASSWORD=password,
            GOLD_JAVA_PHYSICAL_REGISTRY=str(registry_path.resolve()),GOLD_JAVA_PHYSICAL_OWNED_DATABASE=database,
            GOLD_SERVING_CURSOR_SIGNING_SECRET=secrets.token_hex(32),
            GOLD_JAVA_WRITER_COMMAND=str(writer_command.resolve()),
            JAVA_GOLD_TEST_ADMIN_USER=os.environ['GOLD_TEST_CH_ADMIN_USER'],
            JAVA_GOLD_TEST_ADMIN_PASSWORD=os.environ['GOLD_TEST_CH_ADMIN_PASSWORD'])
        command=['cmd','/c','mvnw.cmd','-q','-Dtest=GoldPhysicalAcceptanceTest','test']
        with (args.output/'java-physical.log').open('w',encoding='utf-8') as log:
            execution=subprocess.run(command,cwd=Path(__file__).resolve().parents[1]/'server',
                env=environment,stdout=log,stderr=subprocess.STDOUT,timeout=240)
        stop.set();writer.join(3)
        report=Path(__file__).resolve().parents[1]/'server/target/surefire-reports/TEST-com.traffic.server.analytics.serving.direct.GoldPhysicalAcceptanceTest.xml'
        test_counts={}
        if report.exists():
            shutil.copyfile(report,args.output/'java-physical-tests.xml')
            suite=ET.parse(report).getroot()
            test_counts={key:int(suite.get(key,0)) for key in ('tests','failures','errors','skipped')}
        if execution.returncode==0 and (test_counts.get('tests',0)<5 or test_counts.get('skipped',0)>0):
            raise RuntimeError('Mandatory physical tests did not execute')
        schema_validated=0
        if execution.returncode==0:
            import jsonschema
            project=Path(__file__).resolve().parents[1]
            contract=json.loads((project/'contracts/gold-serving-api-v1.openapi.yaml').read_text())
            for response in (project/'server/target/java-gold-public-contracts').glob('*.json'):
                name=response.stem.split('-')[0]
                if name not in contract['components']['schemas']:continue
                payload=json.loads(response.read_text())
                jsonschema.Draft202012Validator(dict(contract,**{'$ref':'#/components/schemas/'+name})).validate(payload['data'])
                schema_validated+=1
        result.update(status='PASS' if execution.returncode==0 else 'FAIL',returncode=execution.returncode,
            authority=str(root/'checkpoint.sqlite3'),database=database,python_writer_active_during_java=True,
            public_contract_responses_validated=schema_validated,test_counts=test_counts)
        with sqlite3.connect(root/'checkpoint.sqlite3') as db:
            result['python_writer_commits']=db.execute('SELECT value FROM acceptance_heartbeat').fetchone()[0]
    except Exception as error:
        # Secrets and SQL never enter the public artifact.
        result.update(status='BLOCKED',reason=type(error).__name__)
        import traceback,re
        result['failure_location']=traceback.extract_tb(error.__traceback__)[-1].name
        message=str(error)
        for name in ('GOLD_TEST_CH_ADMIN_PASSWORD','JAVA_GOLD_READ_PASSWORD'):
            if os.environ.get(name):message=message.replace(os.environ[name],'<redacted>')
        result['diagnostic']=message[:1000]
    finally:
        stop.set()
        if admin is not None:
            if user_created:admin.command('DROP USER '+user)
            if database_created:admin.command('DROP DATABASE '+database)
            admin.close()
        if temporary_admin:
            subprocess.run(['docker','exec','-i',args.docker_admin_container,'clickhouse-client','--multiquery'],
                input='DROP USER IF EXISTS '+temporary_admin+';',text=True,capture_output=True,timeout=15)
        (args.output/'result.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result))
    return 0 if result['status']=='PASS' else 1
if __name__=='__main__':raise SystemExit(main())
