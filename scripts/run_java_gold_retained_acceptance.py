"""Read-only Java acceptance against an existing accepted authority and physical Gold.
Only a temporary SELECT-only account/registry are created. No authority copying,
Gold inserts, migrations, service startup, or retained publication changes.
"""
import argparse,json,os,secrets,subprocess,hashlib,socket,sys,sqlite3,shutil,xml.etree.ElementTree as ET
from pathlib import Path

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--registry',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--container',default='de-clickhouse')
    p.add_argument('--reader-port',type=int,help='Test-only port alias to the same retained database; authority target identity is preserved')
    a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    registry=json.loads(a.registry.read_text());assert len(registry['entries'])==1
    entry=registry['entries'][0];database=entry['clickhouseTarget']['database']
    import re
    assert re.fullmatch('stage_a_probe_[0-9a-f]{16}',database)
    user='java_retained_reader_'+secrets.token_hex(8);password=secrets.token_hex(32)
    def docker(sql):
        r=subprocess.run(['docker','exec','-i',a.container,'clickhouse-client','--multiquery'],
            input=sql,text=True,capture_output=True,timeout=20)
        if r.returncode:raise RuntimeError('Owned reader account or physical inventory command failed')
        return r.stdout
    def inventory():
        sql=' UNION ALL '.join("SELECT '"+g+"' AS grain,result_id,row_key,row_hash,hex(SHA256(payload_json)) AS hash FROM "+database+
            '.gold_v1_'+g+'_window' for g in ('direction','intersection','network'))
        rows=docker('SELECT * FROM ('+sql+') ORDER BY grain,result_id,row_key,row_hash,hash FORMAT TSV')
        return dict(rows=len(rows.splitlines()),sha256=hashlib.sha256(rows.encode()).hexdigest())
    checkpoint=Path(entry['checkpoint']);before=hashlib.sha256(checkpoint.read_bytes()).hexdigest()
    with sqlite3.connect(checkpoint.as_uri()+'?mode=ro',uri=True) as authority:
        schema=authority.execute('PRAGMA user_version').fetchone()[0]
    result=dict(status='BLOCKED',scope='retained canonical-source; actual SQLite and ClickHouse',sqlite_schema=schema,
        identity='legacy_v1' if schema==2 else 'v1_v2_versioned')
    try:
        physical_before=inventory()
        sql="CREATE USER "+user+" IDENTIFIED WITH sha256_password BY '"+password+"';\n"
        sql+='\n'.join('GRANT SELECT ON '+database+'.gold_v1_'+g+'_window TO '+user+';' for g in ('direction','intersection','network'))
        docker(sql)
        entry['clickhouseTarget']['usernameEnv']='JAVA_GOLD_READ_USER'
        entry['clickhouseTarget']['passwordEnv']='JAVA_GOLD_READ_PASSWORD'
        registry_file=a.output/'registry.json';registry_file.write_text(json.dumps(registry),encoding='utf-8')
        expected_file=a.output/'python-projections.json'
        from scripts.export_java_gold_projection_fixtures import main as export_projections
        saved_argv=sys.argv
        try:
            sys.argv=[saved_argv[0],'--registry',str(registry_file),'--output',str(expected_file)]
            export_projections()
        finally:
            sys.argv=saved_argv
        env=dict(os.environ,JAVA_GOLD_READ_USER=user,JAVA_GOLD_READ_PASSWORD=password,
            GOLD_JAVA_RETAINED_REGISTRY=str(registry_file.resolve()),GOLD_JAVA_RETAINED_EXPECTED=str(expected_file.resolve()))
        if a.reader_port:env['GOLD_JAVA_RETAINED_PORT']=str(a.reader_port)
        with (a.output/'java-retained.log').open('w',encoding='utf-8') as log:
            r=subprocess.run(['cmd','/c','mvnw.cmd','-q','-Dtest=GoldRetainedPhysicalTest','test'],
                cwd=Path(__file__).resolve().parents[1]/'server',env=env,stdout=log,stderr=subprocess.STDOUT,timeout=180)
        physical_after=inventory()
        report=Path(__file__).resolve().parents[1]/'server/target/surefire-reports/TEST-com.traffic.server.analytics.serving.direct.GoldRetainedPhysicalTest.xml'
        shutil.copyfile(report,a.output/'java-retained-tests.xml')
        suite=ET.parse(report).getroot()
        counts={key:int(suite.get(key,0)) for key in ('tests','failures','errors','skipped')}
        if counts['tests']!=1 or counts['skipped']!=0:raise RuntimeError('Retained physical test did not execute')
        after=hashlib.sha256(checkpoint.read_bytes()).hexdigest()
        result.update(status='PASS' if r.returncode==0 and before==after and physical_before==physical_after else 'FAIL',
            returncode=r.returncode,authority_unchanged=before==after,physical_unchanged=physical_before==physical_after,
            physical_before=physical_before,physical_after=physical_after,test_counts=counts)
    except Exception as e:
        result['reason']=type(e).__name__
    finally:
        docker('DROP USER IF EXISTS '+user+';')
        (a.output/'result.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result))
    return 0 if result['status']=='PASS' else 1
if __name__=='__main__':raise SystemExit(main())
