import json
from pathlib import Path

import pytest

from de.gold_serving.registry import Registry
from de.gold_runtime.processing_ledger import canonical_run_identity
from de.silver.incremental_contract import canonical_hash


def entry():
    identity = canonical_run_identity('fixture', 1, 'v1:sha256:' + 'a' * 64, 'b' * 64)
    target = dict(host='127.0.0.1', port=18125, database='stage_a_probe_' + '0' * 16,
                  secure=False, usernameEnv='GOLD_CH_USER', passwordEnv='GOLD_CH_PASSWORD')
    return dict(entryId='fixture', checkpoint=str(Path.cwd()/'.pytest_cache/stage-a-gold-fixture/checkpoint.sqlite3'), expectedRunKey=canonical_hash(identity),
        expectedRunIdentity=identity, namespace='live', clickhouseTarget=target,
        expectedPublishTarget=canonical_hash([target['host'], target['port'], target['database'], target['secure']]),
        expectedPressureDefinitionDigest=None, sourceApplicability=None)


def load(tmp_path, entries):
    path = tmp_path / 'registry.json'
    path.write_text(json.dumps(dict(version=1, entries=entries)))
    return Registry(path)


def test_registry_does_not_open_missing_authority_during_structural_parse(tmp_path):
    config = entry()
    registry = load(tmp_path, [config])
    assert list(registry.entries) == [config['expectedRunKey']]
    assert registry.entries[config['expectedRunKey']].qualification()['status'] == 'UNKNOWN'


@pytest.mark.parametrize('mutate', [
    lambda x: x.update(namespace='replay'),
    lambda x: x.update(checkpoint='relative/checkpoint.sqlite3'),
    lambda x: x.update(expectedRunKey='f' * 64),
    lambda x: x['clickhouseTarget'].update(host='example.com'),
    lambda x: x['clickhouseTarget'].update(database='smart_traffic'),
    lambda x: x['clickhouseTarget'].update(passwordEnv='secret=value'),
    lambda x: x.update(expectedPublishTarget='f' * 64),
    lambda x: x.update(expectedPressureDefinitionDigest='f' * 64),
])
def test_unsafe_registry_rejected(tmp_path, mutate):
    config = entry()
    mutate(config)
    with pytest.raises(ValueError):
        load(tmp_path, [config])


def test_duplicate_authorities_and_entry_count(tmp_path):
    with pytest.raises(ValueError):
        load(tmp_path, [entry(), entry()])
    with pytest.raises(ValueError):
        load(tmp_path, [entry()] * 33)


def test_owned_http_pool_enforces_fractional_bounds_and_disables_urllib_retries(monkeypatch):
    from urllib3 import PoolManager
    from de.gold_serving.registry import bounded_http_pool
    observed={}
    def request(self,*args,**kwargs):
        observed.update(kwargs)
        return 'response'
    monkeypatch.setattr(PoolManager,'request',request)
    pool=bounded_http_pool()
    try:
        assert pool.request('POST','http://127.0.0.1',timeout=99,retries=99)=='response'
        assert observed['timeout'].connect_timeout==0.5
        assert observed['timeout'].read_timeout==2
        assert observed['retries'] is False
    finally:
        pool.clear()


@pytest.mark.parametrize('failure',[None,'connect','grants'])
def test_registry_connect_owns_pool_and_cleans_every_failure(monkeypatch,failure):
    from types import SimpleNamespace
    import clickhouse_connect
    import de.gold_serving.registry as module
    config=entry()['clickhouseTarget']
    cleared=[]
    closed=[]
    pool=SimpleNamespace(clear=lambda:cleared.append(True))
    raw=SimpleNamespace(query=lambda *args:'rows',ping=lambda:True,close=lambda:closed.append(True))
    monkeypatch.setenv(config['usernameEnv'],'fixture')
    monkeypatch.setenv(config['passwordEnv'],'fixture-only')
    monkeypatch.setattr(module,'bounded_http_pool',lambda:pool)
    def connect(**kwargs):
        assert kwargs['pool_mgr'] is pool
        assert kwargs['connect_timeout']==1 and kwargs['send_receive_timeout']==2
        assert kwargs['query_retries']==0 and kwargs['settings']['readonly']==1
        if failure=='connect': raise ConnectionError('fixture only')
        return raw
    def grants(client,database):
        assert client.client is raw and database==config['database']
        if failure=='grants': raise ValueError('fixture only')
    monkeypatch.setattr(clickhouse_connect,'get_client',connect)
    monkeypatch.setattr('de.gold_serving.privileges.verify_read_only',grants)
    if failure:
        with pytest.raises((ValueError,ConnectionError)):
            module.Entry.connect(SimpleNamespace(target=config))
    else:
        client=module.Entry.connect(SimpleNamespace(target=config))
        assert not closed and not cleared
        assert client.ping() and client.query('fixture')=='rows'
        client.close()
    assert cleared==[True]
    assert len(closed)==(0 if failure=='connect' else 1)
