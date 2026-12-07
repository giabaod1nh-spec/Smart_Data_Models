"""Launcher control flow only: these tests never start SUMO or contact services."""
import json
import sqlite3
from types import SimpleNamespace

import pytest

from scripts import run_official_comparison as pair


@pytest.fixture
def models(tmp_path):
    # Temporary format fixtures, never installed as the project policy.
    from AI_Control_Traffic_Light.agents.agent_manager import AgentManager
    from AI_Control_Traffic_Light.config.settings import load_rl_config
    folder = tmp_path / 'test-models'
    AgentManager(load_rl_config(), trainable=False).save_models(folder)
    return folder


def test_validate_only_never_starts_a_runtime_or_contacts_services(models, monkeypatch, capsys):
    def forbidden(*args, **kwargs):
        pytest.fail('Preflight must not start SUMO or contact services')
    monkeypatch.setattr(pair.subprocess, 'Popen', forbidden)
    monkeypatch.setattr(pair.requests, 'Session', forbidden)
    monkeypatch.setattr(pair, 'SpringSession', forbidden)
    assert pair.main(['--validate-only', '--models', str(models)]) == 0
    output = capsys.readouterr().out
    assert '-ControlMode FIXED' in output and '-ControlMode ADAPTIVE' in output
    assert output.count('-MaxSimTime 420') == 2


def test_terminal_diagnostic_publication_does_not_pass_as_official(tmp_path, monkeypatch):
    run = {'publication': {'status': 'PUBLISHED'}, 'metadata': {'provisional': False, 'official_evaluation_status': 'NOT_APPLICABLE'}}
    monkeypatch.setattr(pair, 'api', lambda *args: run)
    with pytest.raises(RuntimeError, match='no OFFICIAL'):
        pair.wait_official(None, '', 'run', 10, tmp_path)


def test_progress_reports_real_lag_without_changing_eligibility(monkeypatch):
    responses = iter([
        {'status': 'RETRYING', 'metrics': {'source_lag': {'changes': 4206}}, 'fault_message': 'missing archive'},
        {'state': 'DEGRADED', 'progress': {'gold_change': 30015, 'silver_change': 30015}},
    ])
    monkeypatch.setattr(pair.requests, 'get', lambda *a, **k: SimpleNamespace(raise_for_status=lambda: None, json=lambda: next(responses)))
    result = pair.pipeline_progress()
    assert 'pending=4206' in result and 'missing archive' in result
    assert 'Gold=DEGRADED' in result


def test_waits_for_final_official_publication(tmp_path, monkeypatch):
    pending = {'publication': {'status': 'WRITING'}, 'metadata': {'provisional': True}}
    final = {'publication': {'status': 'PUBLISHED'}, 'metadata': {'provisional': False, 'official_evaluation_status': 'AVAILABLE'}}
    states = iter([pending, final])
    monkeypatch.setattr(pair, 'api', lambda *args: next(states))
    monkeypatch.setattr(pair.time, 'sleep', lambda _: None)
    assert pair.wait_official(None, '', 'run', 10, tmp_path) == final


def test_transient_publication_api_failure_is_retried_without_rerunning(tmp_path, monkeypatch):
    response = pair.requests.Response()
    response.status_code = 503
    error = pair.requests.HTTPError(response=response)
    final = {'publication': {'status': 'PUBLISHED'}, 'metadata': {'provisional': False, 'official_evaluation_status': 'AVAILABLE'}}
    states = iter([error, final])
    def query(*args):
        result = next(states)
        if isinstance(result, Exception):
            raise result
        return result
    monkeypatch.setattr(pair, 'api', query)
    monkeypatch.setattr(pair.time, 'sleep', lambda _: None)
    monkeypatch.setattr(pair.subprocess, 'Popen', lambda *a, **k: pytest.fail('No simulation may be started while retrying publication'))
    assert pair.wait_official(None, '', 'run', 10, tmp_path) == final


def test_authentication_failure_is_not_hidden_as_publication_wait(tmp_path, monkeypatch):
    response = pair.requests.Response()
    response.status_code = 401
    def unauthorized(*args):
        raise pair.requests.HTTPError(response=response)
    monkeypatch.setattr(pair, 'api', unauthorized)
    with pytest.raises(pair.requests.HTTPError):
        pair.wait_official(None, '', 'run', 10, tmp_path)


def test_outdated_spring_fails_before_any_simulation(models, monkeypatch):
    monkeypatch.setattr(pair, 'SpringSession', lambda *a: SimpleNamespace(login=lambda: None))
    monkeypatch.setattr(pair, 'api', lambda session, base, path: {})
    monkeypatch.setattr(pair.subprocess, 'Popen', lambda *a, **k: pytest.fail('Must fail before SUMO'))
    with pytest.raises(RuntimeError, match='outdated'):
        pair.main(['--models', str(models)])


@pytest.fixture
def saved_pair(tmp_path, models, monkeypatch):
    output = tmp_path / 'saved-pair'
    output.mkdir()
    ids = {'FIXED': '11111111-1111-4111-8111-111111111111', 'ADAPTIVE': '22222222-2222-4222-8222-222222222222'}
    (output / 'pair.json').write_text(json.dumps({'runs': ids, 'checkpoint_hashes': pair.checkpoint_hashes(models),
        'sumo_seed': 42, 'warmup_sec': 120, 'end_sec': 420, 'step_sec': .01}))
    runs = tmp_path / 'runs'
    runs.mkdir()
    with sqlite3.connect(runs / 'active_run.sqlite3') as db:
        db.execute('CREATE TABLE runs(status TEXT)')
    for mode, run_id in ids.items():
        (runs / run_id).mkdir()
        (runs / run_id / 'run_manifest.json').write_text(json.dumps({'runStatus': 'COMPLETE', 'control_mode': mode}))
    monkeypatch.setattr(pair, 'SpringSession', lambda *a: SimpleNamespace(login=lambda: None))
    monkeypatch.setattr(pair, 'api', lambda session, base, path: {'compatible': True} if path.startswith('/api/analytics/compare?') else {'routeGenerationPolicy': 'deterministic-runtime-preparation-v1'})
    monkeypatch.setattr(pair.subprocess, 'check_output', lambda *a, **k: json.dumps([{'Mounts': [{'Source': str(runs), 'Destination': '/app/Visualize/artifacts/runs', 'Type': 'bind'}]}]))
    monkeypatch.setattr(pair.subprocess, 'Popen', lambda *a, **k: pytest.fail('Completed runs must not be repeated'))
    waited = []
    monkeypatch.setattr(pair, 'wait_official', lambda session, base, run_id, *args: waited.append(run_id))
    return models, output, ids, waited, runs


@pytest.mark.parametrize('results_only', [False, True])
def test_resume_keeps_completed_runs_without_repeating_them(saved_pair, results_only):
    models, output, ids, waited, _ = saved_pair
    arguments = ['--models', str(models), '--resume', str(output)]
    if results_only:
        arguments.append('--results-only')
    assert pair.main(arguments) == 0
    assert waited == list(ids.values())
    assert f"fixed={ids['FIXED']}" in (output / 'dashboard-url.txt').read_text()


def test_results_only_refuses_missing_adaptive_without_starting_sumO(saved_pair):
    models, output, ids, waited, runs = saved_pair
    (runs / ids['ADAPTIVE'] / 'run_manifest.json').unlink()
    with pytest.raises(RuntimeError, match='Results-only requires a completed ADAPTIVE'):
        pair.main(['--models', str(models), '--resume', str(output), '--results-only'])
    assert waited == []


def response(status, data=None):
    result = pair.requests.Response()
    result.status_code = status
    result._content = json.dumps({'data': data}).encode()
    return result


def test_expired_read_session_reauthenticates_once(monkeypatch):
    replies = iter([response(401), response(200), response(200, {'items': []})])
    calls = []
    def request(self, method, url, **kwargs):
        calls.append((method, url))
        return next(replies)
    monkeypatch.setattr(pair.requests.Session, 'request', request)
    session = pair.SpringSession('http://localhost:8085', 'user', 'password')
    assert pair.api(session, session.base, '/api/analytics/runs') == {'items': []}
    assert [method for method, _ in calls] == ['GET', 'POST', 'GET']
    assert calls[1][1] == 'http://localhost:8085/api/auth/login'


def test_invalid_login_is_not_retried_forever(monkeypatch):
    replies = iter([response(401), response(401)])
    calls = []
    def request(self, method, url, **kwargs):
        calls.append(method)
        return next(replies)
    monkeypatch.setattr(pair.requests.Session, 'request', request)
    session = pair.SpringSession('http://localhost:8085', 'user', 'wrong')
    with pytest.raises(pair.requests.HTTPError):
        pair.api(session, session.base, '/api/analytics/runs')
    assert calls == ['GET', 'POST']


def test_still_unauthorized_after_login_stops_after_one_refresh(monkeypatch):
    replies = iter([response(401), response(200), response(401)])
    calls = []
    def request(self, method, url, **kwargs):
        calls.append(method)
        return next(replies)
    monkeypatch.setattr(pair.requests.Session, 'request', request)
    session = pair.SpringSession('http://localhost:8085', 'user', 'password')
    with pytest.raises(pair.requests.HTTPError):
        pair.api(session, session.base, '/api/analytics/runs')
    assert calls == ['GET', 'POST', 'GET']


@pytest.mark.parametrize('method,url', [
    ('POST', 'http://localhost:8085/api/control/control-mode'),
    ('GET', 'http://another-host/api/analytics/runs'),
    ('GET', 'http://localhost:8085/not-an-api'),
])
def test_mutations_and_other_origins_do_not_trigger_reauthentication(monkeypatch, method, url):
    calls = []
    def request(self, request_method, request_url, **kwargs):
        calls.append(request_method)
        return response(401)
    monkeypatch.setattr(pair.requests.Session, 'request', request)
    result = pair.SpringSession('http://localhost:8085', 'user', 'password').request(method, url)
    assert result.status_code == 401 and calls == [method]
