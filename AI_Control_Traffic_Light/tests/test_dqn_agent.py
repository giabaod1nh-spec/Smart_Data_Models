"""Unit tests for DQNAgent operations and training loop."""
from __future__ import annotations

import tempfile
from pathlib import Path
import numpy as np
import pytest

from AI_Control_Traffic_Light.config.settings import RLConfig
from AI_Control_Traffic_Light.agents.dqn_agent import DQNAgent
from AI_Control_Traffic_Light.environment.topology import resolve_node_id, display_node_id, neighbors_of


def test_node_aliases():
    assert resolve_node_id("Node1") == "A"
    assert resolve_node_id("Node3") == "M"
    assert resolve_node_id("Node4") == "D"
    assert resolve_node_id("Node6") == "B"
    assert resolve_node_id("Node7") == "C"

    assert display_node_id("A") == "Node1"
    assert display_node_id("M") == "Node3"
    assert display_node_id("D") == "Node4"
    assert display_node_id("B") == "Node6"
    assert display_node_id("C") == "Node7"

    assert "M" in neighbors_of("Node1")
    assert "A" in neighbors_of("Node3")


def test_dqn_agent_lifecycle():
    cfg = RLConfig(
        batch_size=4,
        memory_size=100,
        hidden_layers=[32, 16],
        epsilon_start=1.0,
        epsilon_decay=0.9,
        epsilon_min=0.1,
    )
    agent = DQNAgent("test_A", cfg, state_dim=10)
    assert agent.state_size == 10
    assert agent.action_size == 2

    # Test action selection
    s = np.zeros(10, dtype=np.float32)
    a_random = agent.act(s, greedy=False)
    assert 0 <= a_random < 2
    a_greedy = agent.act(s, greedy=True)
    assert 0 <= a_greedy < 2

    # Test remember & replay
    for i in range(10):
        s_i = np.random.randn(10).astype(np.float32)
        s_next = np.random.randn(10).astype(np.float32)
        agent.remember(s_i, i % 2, float(i), s_next, done=False)

    loss = agent.replay(batch_size=4)
    assert loss is not None
    assert loss >= 0.0

    # Test target update
    agent.update_target()
    agent.update_target_model()

    # Test epsilon decay
    prev_eps = agent.epsilon
    agent.decay_epsilon()
    assert agent.epsilon < prev_eps

    # Test save and load
    with tempfile.TemporaryDirectory() as tmpdir:
        save_path = Path(tmpdir) / "test_agent.keras"
        agent.save(save_path)
        assert save_path.is_file()

        agent2 = DQNAgent("test_A", cfg, state_dim=10)
        agent2.load(save_path)
        assert agent2.epsilon == agent.epsilon
