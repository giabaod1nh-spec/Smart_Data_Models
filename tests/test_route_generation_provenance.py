"""Prove route preparation is deterministic and its evidence is frozen in manifests."""
import json
from pathlib import Path

from AI_Control_Traffic_Light.utils.path_setup import ensure_paths
ensure_paths()
import configuration.config as cfg
from configuration.model_params import get_registry
from actuators.demand_inputs import runtime_route_files, route_generation_provenance
from configuration.vehicle_behavior import behavior_config
from runtime import run_manifest


def prepared(tmp_path):
    tmp_path.mkdir()
    profile = behavior_config()["active_profile"]
    return runtime_route_files(cfg.SUMO_CONFIG, tmp_path, get_registry().boundary_sources(),
                               behavior_profile=profile)


def test_same_input_prepares_identical_routes_in_different_runs(tmp_path):
    left = route_generation_provenance(prepared(tmp_path / 'fixed'), demand_seed=42, stochastic=False)
    right = route_generation_provenance(prepared(tmp_path / 'adaptive'), demand_seed=42, stochastic=False)
    assert left == right
    assert left['seed_applicability'] == 'NOT_APPLICABLE'
    assert left['runtime_route_hashes']


def test_changed_runtime_route_bytes_change_evidence(tmp_path):
    routes = prepared(tmp_path / 'run')
    before = route_generation_provenance(routes, demand_seed=42, stochastic=False)
    path = Path(routes.split(',')[0])
    path.write_bytes(path.read_bytes() + b'\n<!-- changed -->\n')
    after = route_generation_provenance(routes, demand_seed=42, stochastic=False)
    assert before['runtime_route_hashes'] != after['runtime_route_hashes']


def test_manifest_records_real_route_provenance_without_fabricating_seed(tmp_path, monkeypatch):
    monkeypatch.setattr(run_manifest, '_sumo_version', lambda: 'test')
    monkeypatch.setattr(run_manifest, '_git_commit', lambda: 'test')
    provenance = route_generation_provenance(prepared(tmp_path / 'prepared'), demand_seed=42, stochastic=False)
    manifest = run_manifest.build_and_write_manifest(registry=get_registry(), artifacts_root=tmp_path,
        simulation_run_id='provenance-test', route_generation_metadata=provenance)
    stored = json.loads((tmp_path / 'runs/provenance-test/run_manifest.json').read_text())
    assert stored['route_generation'] == provenance
    assert manifest['route_generation_seed'] is None
