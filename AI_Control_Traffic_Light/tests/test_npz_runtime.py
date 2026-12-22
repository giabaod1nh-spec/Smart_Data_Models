"""Local checkpoint acceptance. SUMO test requires explicit opt-in and isolated artifacts."""
import json
import os
from types import SimpleNamespace

import numpy as np
import pytest

from AI_Control_Traffic_Light.runtime.multi_agent_controller import MultiAgentController
from AI_Control_Traffic_Light.runtime.npz.policy import load_policies
from AI_Control_Traffic_Light.runtime.npz.settings import RLConfig


def test_greedy_and_action_masks():
    cfg = RLConfig()
    policies = load_policies(cfg.models_dir)
    assert set(policies) == set("ABCDM")
    x = np.linspace(0, 1, 73, dtype=np.float32)
    for node, policy in policies.items():
        with np.load(cfg.models_dir / f"agent_{node}.npz", allow_pickle=False) as data:
            y = x
            for i in range(4):
                y = y @ data[f"w_{i}"] + data[f"b_{i}"]
                if i < 3:
                    y = y.clip(min=0)
        np.testing.assert_allclose(policy.predict(x), y[0])
        assert policy.act(x, [True, True]) == y.argmax()
        assert policy.act(x, [True, False]) == 0
        assert policy.act(x, [False, True]) == 1


def test_bad_checkpoint_before_takeover(monkeypatch, tmp_path):
    cfg = RLConfig()
    meta = json.loads((cfg.models_dir / "agent_A.meta.json").read_text())
    monkeypatch.setenv("RL_MODELS_DIR", str(tmp_path))
    controller = MultiAgentController()
    backend = SimpleNamespace(control_mode="FIXED")
    with pytest.raises(FileNotFoundError):
        controller.enable(backend)
    path = tmp_path / "agent_A.meta.json"
    path.write_text(json.dumps(dict(meta, agent_id="B")))
    with pytest.raises(ValueError, match="agent_id"):
        controller.enable(backend)
    path.write_text(json.dumps(meta))
    np.savez(tmp_path / "agent_A.npz", w_0=np.zeros(1))
    with pytest.raises(ValueError, match="Invalid keys"):
        controller.enable(backend)
    assert not controller.enabled and backend.control_mode == "FIXED"


@pytest.mark.skipif(os.getenv("RUN_SUMO_RL_INTEGRATION") != "1", reason="local SUMO only")
def test_sumo_npz(tmp_path, monkeypatch):
    monkeypatch.setenv("SUMO_ARTIFACT_ROOT", str(tmp_path))
    from simulation.backend import SumoBackend
    from configuration import config
    assert config.ARTIFACT_ROOT == tmp_path.resolve()
    backend = SumoBackend(use_gui=False, publish_nodes=list("ABCDM"), seed=42, demand_seed=42)
    try:
        backend.start(control_mode="FIXED")
        backend.set_control_mode("ADAPTIVE")
        controller = backend._rl_controller
        phases = set()
        start = backend.simulation_time_sec
        for i in range(1, 15):
            while backend.simulation_time_sec < start + 5*i - 1e-7:
                assert backend.step()
            assert controller.enabled and backend.control_mode == "ADAPTIVE"
            rows = controller.get_agent_status()
            assert len(rows) == 5
            assert all(np.isfinite([r["q_keep"], r["q_switch"]]).all() for r in rows)
            assert any(r["directions"] for r in rows)
            phases.add(rows[0]["phase"])
            assert controller.get_decision_history()[0]["simulation_time_sec"] == pytest.approx(start + i*5)
            json.dumps([rows, controller.get_global_metrics(), controller.get_decision_history()], allow_nan=False)
        assert {"EW_GREEN", "NS_GREEN"} <= phases
        backend.set_control_mode("FIXED")
        assert not controller.enabled and all(not s.manual_mode for s in backend.signals.values())
        assert backend.step()
        backend.set_control_mode("ADAPTIVE")
        assert controller.get_decision_history() == []
    finally:
        backend.stop()
