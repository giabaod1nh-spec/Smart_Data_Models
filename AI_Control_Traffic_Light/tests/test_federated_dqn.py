"""Unit tests and Stage-2 Sanity Checks for PyTorch FedDQN & GlobalCoordinator."""
from __future__ import annotations

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from AI_Control_Traffic_Light.agents.agent_manager import AgentManager
from AI_Control_Traffic_Light.agents.dqn_agent import DQNAgent
from AI_Control_Traffic_Light.config.settings import RLConfig
from AI_Control_Traffic_Light.federated.global_coordinator import GlobalCoordinator


def test_global_coordinator_sanity_check_1_to_5():
    """Stage 2 sanity check: dummy client weights 1, 2, 3, 4, 5 -> exact average 3.0."""
    cfg = RLConfig(fed_alpha=0.0, fed_weight_mode="uniform", device="cpu")
    nodes = ["A", "B", "C", "D", "M"]
    coord = GlobalCoordinator(cfg, nodes)
    template = coord.get_global_state_dict()
    clients = {
        nid: {k: torch.full_like(v, float(i)) for k, v in template.items()}
        for i, nid in enumerate(nodes, start=1)
    }
    agg = coord.aggregate(clients)
    assert set(agg.keys()) == set(template.keys())
    for k, tensor in agg.items():
        assert tensor.dtype == torch.float32
        assert torch.allclose(tensor, torch.full_like(tensor, 3.0))
    assert coord.round_count == 1
    assert coord.total_comm_bytes == 2 * len(nodes) * coord.model_size_bytes()


def test_global_coordinator_soft_fedavg_and_positive_reward_weights():
    cfg = RLConfig(fed_alpha=0.2, fed_weight_mode="positive_reward", fed_min_weight=0.05, device="cpu")
    nodes = ["A", "B"]
    coord = GlobalCoordinator(cfg, nodes)
    # Initialize global weights to 10.0
    coord.set_global_state_dict({k: torch.full_like(v, 10.0) for k, v in coord.get_global_state_dict().items()})
    template = coord.get_global_state_dict()
    clients = {
        "A": {k: torch.full_like(v, 0.0) for k, v in template.items()},
        "B": {k: torch.full_like(v, 20.0) for k, v in template.items()},
    }
    stats = {
        "A": {"positive_rewards": 0, "samples": 10},
        "B": {"positive_rewards": 10, "samples": 10},
    }
    # p_A = 0.05 (floor), p_B = 0.95 -> weighted avg = 0.95 * 20 = 19.0
    # W_new = 0.2 * 10.0 + 0.8 * 19.0 = 2.0 + 15.2 = 17.2
    agg = coord.aggregate(clients, agent_stats=stats)
    for tensor in agg.values():
        assert torch.allclose(tensor, torch.full_like(tensor, 17.2), atol=1e-5)


def test_federated_round_distribute_and_save_load(tmp_path):
    cfg = RLConfig(
        batch_size=2,
        memory_size=50,
        fed_alpha=0.1,
        fed_target_sync="hard",
        fed_reset_optimizer=True,
        device="cpu",
    )
    mgr = AgentManager(cfg, node_ids=["A", "B"], federated=True)
    for nid in ("A", "B"):
        for i in range(4):
            s = np.full(cfg.state_dim, float(i), dtype=np.float32)
            mgr.agents[nid].remember(s, i % 2, 1.0, s, done=False, next_mask=[1, 1])
        loss = mgr.agents[nid].replay()
        assert loss is not None and np.isfinite(loss)

    summary = mgr.federated_round(next_round_idx=2, total_rounds=10)
    assert summary["round"] == 1
    assert summary["comm_bytes_round"] > 0
    # After hard sync + optimizer reset, both agents match global_q_net and have cleared Adam state
    global_sd = mgr.coordinator.get_global_state_dict()
    for nid in ("A", "B"):
        assert len(mgr.agents[nid].optimizer.state) == 0
        for k, v in global_sd.items():
            assert torch.allclose(mgr.agents[nid].q_net.state_dict()[k], v)
            assert torch.allclose(mgr.agents[nid].target_net.state_dict()[k], v)

    mgr.save_models(tmp_path)
    assert (tmp_path / "global_q_net.pt").is_file()
    assert (tmp_path / "global_q_net.meta.json").is_file()

    mgr2 = AgentManager(cfg, node_ids=["A", "B"], federated=True, trainable=False)
    mgr2.load_models(tmp_path, strict=True)
    for k, v in global_sd.items():
        assert torch.allclose(mgr2.agents["A"].q_net.state_dict()[k], v)


def test_centralized_mode_shares_single_agent_and_buffer(tmp_path):
    cfg = RLConfig(batch_size=2, memory_size=50, device="cpu")
    mgr = AgentManager(cfg, node_ids=["A", "B"], centralized=True)
    assert mgr.agents["A"] is mgr.agents["B"]
    s = np.zeros(cfg.state_dim, dtype=np.float32)
    mgr.agents["A"].remember(s, 0, 1.0, s)
    mgr.agents["B"].remember(s, 1, 2.0, s)
    assert len(mgr.agents["A"].memory) == 2
    mgr.save_models(tmp_path)
    assert (tmp_path / "agent_central.pt").is_file()
    mgr2 = AgentManager(cfg, node_ids=["A", "B"], centralized=True, trainable=False)
    mgr2.load_models(tmp_path, strict=True)
