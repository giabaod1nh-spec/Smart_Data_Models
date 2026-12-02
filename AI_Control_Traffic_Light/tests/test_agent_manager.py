"""Unit tests for AgentManager."""
from __future__ import annotations

import tempfile
from pathlib import Path
import pytest

from AI_Control_Traffic_Light.config.settings import RLConfig
from AI_Control_Traffic_Light.agents.agent_manager import AgentManager


def test_agent_manager_init_and_aliases():
    cfg = RLConfig()
    manager = AgentManager(cfg, node_ids=["Node1", "Node3", "Node4", "Node6", "Node7"])
    assert set(manager.node_ids) == {"A", "M", "D", "B", "C"}
    assert len(manager.agents) == 5

    with tempfile.TemporaryDirectory() as tmpdir:
        manager.save_models(tmpdir)
        for nid in ("A", "B", "C", "D", "M"):
            assert (Path(tmpdir) / f"agent_{nid}.npz").is_file()
            assert (Path(tmpdir) / f"agent_{nid}.meta.json").is_file()

        manager.load_models(tmpdir)


def test_agent_manager_status_format():
    cfg = RLConfig()
    manager = AgentManager(cfg, node_ids=["A", "M"])
    snapshots = {
        "A": {
            "phase": "NS_GREEN",
            "directions": {
                "North": {"queue_length_vehicles": 2.0, "waiting_vehicle_count": 1.0},
                "South": {"queue_length_vehicles": 3.0, "waiting_vehicle_count": 2.0},
            },
            "spillback_detected": False,
        },
        "M": {
            "phase": "EW_GREEN",
            "directions": {
                "East": {"queue_length_vehicles": 4.0, "waiting_vehicle_count": 0.0},
            },
            "spillback_detected": False,
        },
    }
    actions = {"A": 0, "M": 1}
    local_rs = {"A": -0.5, "M": -0.4}
    manager._update_status(snapshots, actions, local_rs, global_r=-0.9, spill_pen=0.0)

    status = manager.get_agent_status()
    assert len(status) == 2
    status_a = next(s for s in status if s["id"] == "A")
    assert status_a["display_id"] == "Node1"
    assert status_a["action"] == "KEEP_CURRENT_PHASE"
    assert status_a["queue"] == 5.0
    assert status_a["waiting"] == 3.0

    status_m = next(s for s in status if s["id"] == "M")
    assert status_m["display_id"] == "Node3"
    assert status_m["action"] == "SWITCH_TO_NEXT_PHASE"
    assert status_m["queue"] == 4.0

    metrics = manager.get_global_metrics()
    assert metrics["globalReward"] == -0.9
    assert metrics["averageQueue"] == 4.5
