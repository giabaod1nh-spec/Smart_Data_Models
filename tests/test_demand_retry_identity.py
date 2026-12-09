"""Regression for request identity across rejected TraCI submissions."""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Visualize"))

from actuators.demand import ScenarioDemandActuator, SourceBucket


def test_retries_keep_sampled_request_and_clear_after_acceptance():
    actuator = ScenarioDemandActuator()
    samples = []

    def pick(source, sequence):
        samples.append((source, sequence))
        return ("a_main_straight", "start", "via", "end", "motorcycle")

    actuator._pick_route_vtype = pick
    calls = []
    accepting = [False]

    def add(vid, rid, **kwargs):
        calls.append((vid, rid, kwargs["typeID"]))
        if not accepting[0]:
            raise RuntimeError("submission failed")

    traci = SimpleNamespace(
        simulation=SimpleNamespace(findRoute=lambda a, b, v: SimpleNamespace(edges=[a, b])),
        route=SimpleNamespace(add=lambda *args: None),
        edge=SimpleNamespace(getLaneNumber=lambda edge: 1),
        vehicle=SimpleNamespace(add=add),
    )
    bucket = SourceBucket("a_main", 100, 36)
    assert not actuator._try_insert(traci, "a_main", bucket)
    accepting[0] = True
    assert actuator._try_insert(traci, "a_main", bucket)
    assert len(samples) == 1
    assert len(set(calls)) == 1
    assert not actuator._retry_requests
    assert actuator._try_insert(traci, "a_main", bucket)
    assert len(samples) == 2


def test_research_events_distinguish_accepted_departed_arrived():
    actuator = ScenarioDemandActuator()
    actuator._research_states["d_a_1"] = "sumo_pending"
    actuator._research_accepted = 1
    actuator._research_requested = 1
    events = SimpleNamespace(getDepartedIDList=lambda: [], getArrivedIDList=lambda: [])
    traci = SimpleNamespace(simulation=events)
    actuator.research_on_step(traci)
    assert actuator.research_snapshot()["sumo_pending"] == 1
    events.getDepartedIDList = lambda: ["other", "d_a_1"]
    actuator.research_on_step(traci)
    assert actuator.research_snapshot()["running"] == 1
    assert actuator.research_snapshot()["departed"] == 1
    events.getDepartedIDList = lambda: []
    events.getArrivedIDList = lambda: ["d_a_1"]
    actuator.research_on_step(traci)
    snap = actuator.research_snapshot()
    expected = {"accepted": 1, "departed": 1, "sumo_pending": 0, "running": 0, "arrived": 1}
    assert {key: snap[key] for key in expected} == expected
    assert snap["conserved"]
