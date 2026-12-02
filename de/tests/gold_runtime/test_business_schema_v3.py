"""Isolated schema migration, preserved legacy data and immutable v2 identity."""

import sqlite3

import pytest

from de.gold_runtime.business_identity import obligation_identity, validate_mode
from de.gold_runtime.business_schema_v3 import migrate
from de.gold_runtime.business_state import (
    BusinessState, IsolatedBusinessStore, _SCHEMA, _PUBLICATION_VERIFICATION, _COVERAGE_INDEX, _RUNTIME_BINDING,
)
from de.gold_runtime.checkpoint_store import GoldCoreStore
from de.tests.gold_runtime.test_stage_a_business_state import staged_v1, opened, commit_projection


def make_v2(root):
    class LegacyV2(IsolatedBusinessStore):
        def _upgrade(self, db, version):
            assert version == 1
            db.executescript(_SCHEMA + _PUBLICATION_VERIFICATION + _COVERAGE_INDEX + _RUNTIME_BINDING
                             + "PRAGMA user_version=2;")
    with opened(root, LegacyV2) as (store, ledger):
        store.conn.execute("INSERT INTO business_obligation VALUES "
            "('legacy','w1',1,'work','input','binding','scope','fixture','source','coverage',"
            "'population','metadata',1,'PENDING',?,'hash',0,0)", (b'{}',))
        store.conn.execute("INSERT INTO business_scope VALUES ('scope',2,'result',7)")
        store.conn.execute("INSERT INTO business_result VALUES ('result','legacy','scope',1,?,'payload-hash',?,'manifest-hash',1)",
                           (b'{"legacy":true}',b'[["legacy"]]'))
        store.conn.execute("INSERT INTO business_publication VALUES ('result','PUBLISHED',1,NULL,0)")
        store.conn.execute("INSERT INTO business_publication_verification VALUES ('result','claim','manifest-hash',7,1)")
        return dict(store.conn.execute("SELECT * FROM business_obligation").fetchone())


def test_v2_rebuild_rollback_and_exact_legacy_copy(staged_v1):
    before = make_v2(staged_v1)
    with sqlite3.connect(staged_v1 / 'checkpoint.sqlite3') as db:
        db.isolation_level = None
        db.row_factory = sqlite3.Row
        def interrupt(connection):
            connection.execute("UPDATE business_obligation SET metadata_digest='changed'")
        with pytest.raises(Exception, match="legacy Business bytes"):
            migrate(db, staged_v1 / 'checkpoint.sqlite3', barrier=interrupt)
        assert db.execute("PRAGMA user_version").fetchone()[0] == 2
        assert dict(db.execute("SELECT * FROM business_obligation").fetchone()) == before
        migrate(db, staged_v1 / 'checkpoint.sqlite3')
        row = dict(db.execute("SELECT * FROM business_obligation").fetchone())
        assert {k: row[k] for k in before} == before
        assert row['identity_version'] == 1 and row['pressure_compute_mode'] is None
        assert tuple(db.execute('SELECT * FROM business_scope').fetchone())==('scope',2,'result',7)
        assert db.execute('SELECT payload FROM business_result').fetchone()[0]==b'{"legacy":true}'
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        from de.silver.incremental_contract import canonical_hash
        for mode in (None, 'unsupported','disabled_v1','sql_decimal_v1','python_decimal_v1'):
            candidate=dict(row,id='candidate-'+str(mode),identity_version=2,computation_version='clickhouse_gold_v1',
                           sealed_input_hash=canonical_hash([mode]),pressure_compute_mode=mode)
            sql='INSERT INTO business_obligation ('+','.join(candidate)+') VALUES ('+','.join('?' for _ in candidate)+')'
            if mode in (None,'unsupported'):
                with pytest.raises(sqlite3.IntegrityError): db.execute(sql,tuple(candidate.values()))
            else:
                db.execute(sql,tuple(candidate.values()))
        for mode in ('disabled_v1','sql_decimal_v1','python_decimal_v1'):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute("UPDATE business_obligation SET pressure_compute_mode='python_decimal_v1' "
                           "WHERE id=?",('candidate-'+mode if mode!='python_decimal_v1' else 'legacy',))


@pytest.mark.parametrize('mode,enabled', [('disabled_v1',False),('sql_decimal_v1',True),('python_decimal_v1',True)])
def test_mode_definition_consistency(mode, enabled):
    assert validate_mode(mode, enabled) == mode
    with pytest.raises(ValueError):
        validate_mode(mode, not enabled)


def test_v1_identity_bytes_unchanged_and_v2_versioned():
    from de.silver.incremental_contract import canonical_hash
    row = dict(binding_id='b',window_id='w',generation=1,work_id='work',input_hash='input',definition_set='d',
               source_semantics='s',coverage_policy='c',population_digest='p',metadata_digest='m',identity_version=1)
    old = canonical_hash(['stage-a-obligation-v1','live','b','w',1,'work','input','d','s','c','p','m',1])
    assert obligation_identity('live',row) == old
    row.update(identity_version=2, computation_version='clickhouse_gold_v1',sealed_input_hash='a'*64,
               pressure_compute_mode='disabled_v1')
    assert obligation_identity('live',row) != old
    assert obligation_identity('live',row) == obligation_identity('live',row)


@pytest.mark.parametrize('mode', ['disabled_v1','sql_decimal_v1','python_decimal_v1'])
def test_v2_seal_pins_mode_and_retains_attestations(staged_v1,mode):
    from de.gold_runtime.business_materialization import _encode_projection, _decode_projection
    from de.silver.incremental_contract import canonical_hash
    computation = dict(pressure_compute_mode=mode,pressure_enabled=mode!='disabled_v1',
        attestations=dict(members=[],slots=[],population=[],slot_states=[],method_qualification=[],
                          pressure_definition_digest=None))
    projection = _encode_projection(dict(version=2,verified_input=computation))
    with opened(staged_v1,IsolatedBusinessStore) as (store,ledger):
        state=BusinessState(store,'live',ledger.token)
        assert state.finish(ledger,state.reserve_next(),'proof-hash',0,projection,
            definition_set='stage_a_verified_v2',source_semantics='silver_observation_metadata_v1',
            coverage_policy='isolated_strict_v1',population_digest=canonical_hash([]),metadata_digest='metadata',
            computation=computation)
        row=store.conn.execute('SELECT * FROM business_obligation').fetchone()
        assert row['identity_version']==2 and row['pressure_compute_mode']==mode
        assert obligation_identity('live',row)==row['id']
        assert _decode_projection(row['projection'],2)['verified_input']==computation
        from de.gold_runtime.business_materialization import compute_business_once
        from de.gold_runtime.business_publication import BusinessPublisher
        from de.gold_runtime.checkpoint_store import CoreStateFault
        with pytest.raises(CoreStateFault,match='pinned ClickHouse engine'):
            compute_business_once(BusinessPublisher(state,None))
