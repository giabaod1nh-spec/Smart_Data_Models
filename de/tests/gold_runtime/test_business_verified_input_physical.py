"""Real first-materialization corruption/ambiguous-insert tests on owned rows."""

import os,secrets

import pytest

from de.gold_runtime.business_publication import DivergentResult
from de.gold_runtime.business_session import computation_session
from de.gold_runtime.business_state import BusinessState,IsolatedBusinessStore
from de.gold_runtime.business_verified_input import VerifiedInputMaterializer,analytical_object,initialize_verified_tables
from de.tests.gold_runtime.test_business_sql_engine import connection,restricted_writer
from de.tests.gold_runtime.test_business_verified_input import fact
from de.tests.gold_runtime.test_stage_a_business_state import staged_v1,opened


pytestmark=pytest.mark.skipif(os.environ.get('STAGE_A_CH_PROBE')!='1',reason='requires disposable physical ClickHouse')


@pytest.mark.parametrize('fault',['altered_value','nonfinite_value','identical_duplicate','conflicting_duplicate','ambiguous_insert'])
def test_physical_first_write_attestation_and_reconciliation(staged_v1,fault):
    database=os.environ['STAGE_A_CH_PROBE_DATABASE']
    content=dict(fact(),event_id=secrets.token_hex(32))
    _,_,physical=analytical_object('FACT',content)
    table=database+'.gold_verified_direction_fact_v1'
    with computation_session(connection(),database) as admin,restricted_writer(admin,database) as roles:
        initialize_verified_tables(admin,database)
        if fault!='ambiguous_insert':
            changed=dict(physical,vehicle_count=123)
            if fault=='nonfinite_value': changed=dict(physical,moving_speed_kmh=float('nan'))
            rows=([changed] if fault in ('altered_value','nonfinite_value') else [physical,physical]
                  if fault=='identical_duplicate' else [physical,changed])
            admin.insert(table,[[r[c] for c in physical] for r in rows],column_names=list(physical))
        with opened(staged_v1,IsolatedBusinessStore) as (store,ledger),computation_session(roles[0],database) as writer:
            state=BusinessState(store,'live',ledger.token)
            target=VerifiedInputMaterializer(state,writer,database)
            if fault=='ambiguous_insert':
                original=writer.insert
                def ambiguous(*args,**kwargs):
                    original(*args,**kwargs)
                    raise ConnectionError('INSERT outcome unknown')
                writer.insert=ambiguous
                with pytest.raises(ConnectionError): target.ensure('FACT',content)
                assert store.conn.execute('SELECT state FROM business_materialization').fetchone()[0]=='WRITING'
                writer.insert=original
                target=VerifiedInputMaterializer(state,writer,database)
                identity=target.ensure('FACT',content)
                assert target.ensure('FACT',content)==identity
                assert store.conn.execute('SELECT state FROM business_materialization').fetchone()[0]=='VERIFIED'
                assert admin.query('SELECT count() FROM '+table+' WHERE fact_version_id={id:String}',
                                   parameters={'id':identity}).result_rows==[(1,)]
            else:
                with pytest.raises(DivergentResult): target.ensure('FACT',content)
                assert store.conn.execute('SELECT state FROM business_materialization').fetchone()[0]=='BLOCKED'
