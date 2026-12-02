"""Real ClickHouse SQL/output recovery with the existing canonical-protocol fixture.

This complements the retained-source acceptance; the fixture is not claimed as
physical Silver/source evidence.
"""

import os
import time

import pytest

from de.gold_runtime.business_clickhouse import IsolatedClickHouseRows
from de.gold_runtime.business_session import computation_session
from de.gold_runtime.business_verified_input import initialize_verified_tables
from de.tests.gold_runtime.test_business_sql_engine import connection,restricted_writer


@pytest.mark.skipif(os.environ.get('STAGE_A_CH_PROBE')!='1',reason='requires disposable physical ClickHouse')
@pytest.mark.parametrize('correction',[None,'replace','withdraw'])
def test_physical_sql_coordinator_restart_metadata_correction_and_replay(tmp_path,monkeypatch,correction):
    import de.tests.gold_runtime.test_stage_a_runtime as fixture
    database=os.environ['STAGE_A_CH_PROBE_DATABASE']
    with computation_session(connection(),database) as client, restricted_writer(client,database) as runtime_connection:
        class PhysicalRecordingRows(IsolatedClickHouseRows):
            def __init__(self):
                super().__init__(client,database)
                self.rows={}
                self.initialize()
            def insert(self,result_id,rows):
                super().insert(result_id,rows)
                self.rows[result_id]=self.read(result_id,limit=47)
            def read(self,result_id,*,limit):
                rows=super().read(result_id,limit=limit)
                if rows: self.rows[result_id]=rows
                return rows
        initialize_verified_tables(client,database)
        original=fixture.StageABusinessProcessor
        def processor(*args,**kwargs):
            kwargs['sql_connection']=runtime_connection[0]
            kwargs['sql_read_connection']=runtime_connection[1]
            kwargs['deadline']=time.monotonic()+120
            return original(*args,**kwargs)
        monkeypatch.setattr(fixture,'DisposableRows',PhysicalRecordingRows)
        monkeypatch.setattr(fixture,'StageABusinessProcessor',processor)
        fixture.test_disposable_coordinator_drains_and_replays_effective_revision(tmp_path,correction)
