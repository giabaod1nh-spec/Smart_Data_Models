"""Contracts at the AI v2 / final runtime boundary; no SUMO process needed."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from AI_Control_Traffic_Light.utils.path_setup import ensure_paths
ensure_paths()
from actuators.demand import ScenarioDemandActuator
from simulation.backend import SumoBackend
from AI_Control_Traffic_Light.config.settings import RLConfig
from AI_Control_Traffic_Light.runtime.multi_agent_controller import MultiAgentController


def demand(seed=42, stochastic=True):
    a = ScenarioDemandActuator(seed, stochastic=stochastic)
    a.set_profile("normal")
    a._baseline_owned = True
    a._pick_route_vtype = lambda sid, n: ("route", "start", "via", "end", "car")
    a._try_insert = lambda *args: False
    return a


def requests(a):
    return sorted((r.source_id, r.public_delta, r.scheduled_departure)
                  for queue in a._queues.values() for r in queue)


def test_training_poisson_preserves_seed_and_simulation_step_independence():
    whole, split, other = demand(), demand(), demand(43)
    whole.tick(None, 60)
    split.tick(None, 4)
    split.tick(None, 56)
    other.tick(None, 60)
    left, right = requests(whole), requests(split)
    assert [r[:2] for r in left] == [r[:2] for r in right]
    assert [r[2] for r in left] == pytest.approx([r[2] for r in right], abs=1e-10)
    assert requests(whole) != requests(other)
    assert whole.research_snapshot()["conserved"]
    assert whole.research_snapshot()["application_pending"] > whole.stats["pending_total"]
    assert any(s["overdue_seconds"] > 0 for s in whole.source_stats().values())


def test_curriculum_zero_delta_preserves_baseline_and_pending_identity():
    a = demand(stochastic=False)
    a.tick(None, 40)
    owed = dict(a._requests)
    a.intensity = 0
    assert all(b.target_delta_vph == 0 for b in a._buckets.values())
    a.tick(None, 40)
    added = [r for vid, r in a._requests.items() if vid not in owed]
    assert added and all(not r.public_delta for r in added)
    assert all(a._requests[vid] is r for vid, r in owed.items())
    assert a.research_snapshot()["conserved"]


def test_curriculum_scales_explicit_delta_profiles():
    a = demand(stochastic=False)
    a._baseline_owned = False
    a.intensity = .5
    sid = next(iter(a._buckets))
    a.set_arrival_profile(sid, [(0, 3600)], model="uniform")
    a.tick(None, 10)
    actual = [r for r in a._requests.values() if r.source_id == sid and r.public_delta]
    assert len(actual) == 5


@pytest.mark.parametrize("value", [-1, float("inf"), float("nan")])
def test_invalid_curriculum_scale_is_rejected(value):
    with pytest.raises(ValueError, match="intensity"):
        demand().intensity = value


def test_failed_model_activation_retains_previous_runtime_mode():
    b = SumoBackend(use_gui=False, publish_nodes=["A"])
    b._started = True
    b._traci = object()
    def fail(backend):
        raise ValueError("incompatible checkpoint")
    b._rl_controller = SimpleNamespace(enable=fail)
    with pytest.raises(ValueError, match="checkpoint"):
        b.set_control_mode("ADAPTIVE")
    assert b.control_mode == "FIXED"
    assert b.runtime.state.control_mode == "FIXED"
    assert not b.signals["A"].manual_mode


def test_runtime_loads_configured_models_and_missing_models_do_not_hold_signals(tmp_path, monkeypatch):
    monkeypatch.setenv("RL_MODELS_DIR", str(tmp_path))
    cfg = RLConfig()
    assert cfg.models_dir == tmp_path.resolve()
    controller = MultiAgentController(cfg)
    b = SumoBackend(use_gui=False, publish_nodes=["A"])
    with pytest.raises(FileNotFoundError, match="RL_MODELS_DIR"):
        controller.enable(b)
    assert not controller.enabled
    assert not b.signals["A"].manual_mode
    controller.manager.save_models(tmp_path)
    controller.manager.load_models()
    for agent in controller.manager.agents.values():
        assert (agent.state_dim, agent.action_size) == (cfg.state_dim, 2)
