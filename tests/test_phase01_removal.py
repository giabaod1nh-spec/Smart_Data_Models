import sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Visualize"))
from actuators.demand import ScenarioDemandActuator


def test_teleport_is_not_permanent_removal_and_conservation_detects_loss():
    a = ScenarioDemandActuator()
    a._research_requested = 1
    a._research_states["d_test"] = "running"
    events = SimpleNamespace(getDepartedIDList=lambda: [], getArrivedIDList=lambda: [],
                             getStartingTeleportIDList=lambda: ["d_test"],
                             getEndingTeleportIDList=lambda: [])
    traci = SimpleNamespace(simulation=events, vehicle=SimpleNamespace(getIDList=lambda: []))
    a.research_on_step(traci)
    assert a.research_snapshot()["running"] == 1
    assert a.research_snapshot()["teleporting"] == 1
    events.getStartingTeleportIDList = lambda: []
    events.getEndingTeleportIDList = lambda: ["d_test"]
    traci.vehicle.getIDList = lambda: ["d_test"]
    a.research_on_step(traci)
    assert a.research_snapshot()["removed"] == 0
    traci.vehicle.getIDList = lambda: []
    a.research_on_step(traci)
    assert a.research_snapshot()["removed"] == 1
    assert a.research_snapshot()["conserved"]
    a._research_states.clear()
    assert not a.research_snapshot()["conserved"]
