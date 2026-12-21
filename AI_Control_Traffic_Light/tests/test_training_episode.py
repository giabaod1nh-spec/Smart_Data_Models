"""Regression checks for episode boundaries and decision-interval throughput."""
from types import SimpleNamespace

import numpy as np

from AI_Control_Traffic_Light.agents.agent_manager import AgentManager
from AI_Control_Traffic_Light.config.settings import RLConfig
from AI_Control_Traffic_Light.environment.reward_calculator import RewardCalculator


def test_throughput_counts_arrivals_between_decisions():
    reward = RewardCalculator(RLConfig())
    backend = SimpleNamespace(count_exited_network=lambda: 4)
    assert reward.network_throughput_delta(backend) == 4
    backend.count_exited_network = lambda: 9
    assert reward.network_throughput_delta(backend) == 5
    assert reward.network_throughput_delta(backend) == 0
    reward.reset()
    backend.count_exited_network = lambda: 2
    assert reward.network_throughput_delta(backend) == 2


def test_terminal_observation_is_learned_without_another_action():
    manager = AgentManager(RLConfig(batch_size=1), node_ids=["A"])
    manager._prev_obs["A"] = np.zeros(manager.config.state_dim, dtype=np.float32)
    manager._prev_actions["A"] = 1
    backend = SimpleNamespace(
        _traci=None,
        signals={"A": SimpleNamespace(phase_elapsed_seconds=lambda t: 15,
            current_phase_name=lambda t: "NS_GREEN", transition_pending=False)},
        count_exited_network=lambda: 3,
        get_snapshot_fresh=lambda node: {
            "node_id": node, "phase": "NS_GREEN", "directions": {},
            "simulation_time_sec": 15.0,
        },
    )
    # Controller intentionally has no force_phase: a terminal call cannot act.
    _, _, _, throughput = manager.decision_step(backend, train=True, done=True)
    transition = manager.agents["A"].memory[-1]
    assert transition[1] == 1
    assert transition[4] is True
    assert throughput == 3
    assert not manager._prev_obs
