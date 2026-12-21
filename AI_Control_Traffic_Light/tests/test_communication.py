"""Unit tests for AI_Control_Traffic_Light communication and state building."""
from __future__ import annotations

import numpy as np

from AI_Control_Traffic_Light.communication.communication_bus import CommunicationBus
from AI_Control_Traffic_Light.communication.message import AgentMessage
from AI_Control_Traffic_Light.config.settings import load_rl_config
from AI_Control_Traffic_Light.environment.state_builder import StateBuilder
from AI_Control_Traffic_Light.environment.topology import NEIGHBOR_GRAPH


def test_neighbor_graph_selected_nodes():
    assert set(NEIGHBOR_GRAPH.keys()) == {"A", "B", "C", "D", "M"}
    assert "B" in NEIGHBOR_GRAPH["A"]
    assert "A" in NEIGHBOR_GRAPH["B"]


def test_communication_bus_deliver():
    bus = CommunicationBus()
    msg = AgentMessage(sender_id="A", timestamp=1.0, total_waiting=10.0)
    bus.send("A", "B", msg)
    received = bus.receive("B")
    assert len(received) == 1
    assert received[0].sender_id == "A"
    assert received[0].total_waiting == 10.0
    bus.clear_messages()
    assert bus.receive("B") == []


def test_state_builder_dimensions():
    cfg = load_rl_config()
    snap = {
        "phase": "NS_GREEN",
        "phase_elapsed": 20,
        "directions": {
            d: {
                "vehicle_count": 10,
                "queue_length_vehicles": 5,
                "waiting_vehicle_count": 2,
                "estimated_density_veh_per_km": 80,
                "average_speed_kmh": 25.0,
                "occupancy_pct": 30,
            }
            for d in ("North", "South", "East", "West")
        },
    }
    # Pure FedDQN default: 21-dim local state (queue, waiting, density, speed)
    sb_local = StateBuilder(cfg)
    local = sb_local.local_vector(snap)
    assert local.shape == (21,)
    assert local[2] > 0.0  # normalized density
    assert abs(local[3] - 0.5) < 1e-6  # 25 / 50 km/h
    assert sb_local.full_observation("B", snap, []).shape == (21,)

    # Cooperative neighbor-message mode: 77-dim state
    cfg.use_neighbor_messages = True
    sb = StateBuilder(cfg)
    full = sb.full_observation("B", snap, [], cooperative=True)
    assert full.shape == (cfg.state_dim,)
    blocks = full[21:].reshape(cfg.max_neighbors, cfg.neighbor_block_dim)
    assert blocks[0, 11] == 1  # known neighbor, missing data
    assert blocks[0, 12] == 0
    assert np.all(blocks[-1] == 0)  # no neighbor in this slot
