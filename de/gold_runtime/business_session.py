"""One owned ClickHouse HTTP session per isolated SQL computation."""

from contextlib import contextmanager, suppress
import re
from uuid import uuid4

import clickhouse_connect


def verify_append_only(client,database,*,writer=True):
    """Reject runtime credentials with persistent mutation or schema privileges."""
    grants=client.query('SHOW GRANTS').result_rows
    allowed={'SELECT','CREATE TEMPORARY TABLE','USAGE'} | ({'INSERT'} if writer else set())
    selected=set()
    for row in grants:
        grant=row[0]
        match=re.fullmatch(r'GRANT (.+) ON (.+) TO .+',grant)
        if not match or 'WITH GRANT OPTION' in grant or 'WITH ADMIN OPTION' in grant:
            raise ValueError('SQL runtime requires direct append-only grants')
        privileges={p.strip() for p in match[1].split(',')}
        scope=match[2].replace('`','')
        if not privileges<=allowed or (scope!=database+'.*' and not
                (scope=='*.*' and privileges<={'CREATE TEMPORARY TABLE','USAGE'})):
            raise ValueError('SQL runtime grants exceed the isolated append-only scope')
        selected.update(privileges)
    if not ({'SELECT','CREATE TEMPORARY TABLE'} | ({'INSERT'} if writer else set()))<=selected:
        raise ValueError('SQL runtime requires SELECT, INSERT and CREATE TEMPORARY TABLE')


@contextmanager
def computation_session(connection, database):
    if not re.fullmatch(r"stage_a_probe_[0-9a-f]{16}", database):
        raise ValueError("SQL computation requires an isolated database")
    forbidden = {"session_id", "query_retries", "autogenerate_session_id", "database", "settings"}
    if forbidden.intersection(connection):
        raise ValueError("Caller cannot override computation session safeguards")
    client = clickhouse_connect.get_client(
        **connection, database=database, session_id=uuid4().hex,
        autogenerate_session_id=False, query_retries=0,
        settings=dict(max_execution_time=5,max_memory_usage=268435456,max_threads=1,
                      max_result_rows=51001,max_result_bytes=67108864,
                      result_overflow_mode='throw',join_use_nulls=1,prefer_column_name_to_alias=1))
    try:
        yield client
    finally:
        # Close the session on both success and failure. A retry owns a fresh snapshot/session.
        try:
            for name in ('tmp_direction_stats','tmp_window_rows','tmp_expected_slot','tmp_expected_member',
                         'tmp_member_fact_snapshot','tmp_manifest_snapshot'):
                with suppress(Exception):
                    client.command(f"DROP TEMPORARY TABLE IF EXISTS {name}")
        finally:
            client.close()
