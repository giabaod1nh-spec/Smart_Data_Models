import sys
from pathlib import Path
import xml.etree.ElementTree as ET
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"Visualize"))
from configuration.vehicle_behavior import apply_vehicle_behavior, compile_attributes
from observation.behavior_research import Distribution


def test_safe_overrides_remove_alternate_pushy_gap_and_preserve_ids():
    root=ET.fromstring('<routes><vType id="motorcycle" vClass="motorcycle" lcPushyGap="0.4" jmIgnoreFoeProb="0.45"/><vType id="ambulance"/></routes>')
    apply_vehicle_behavior(root,"safe")
    mc=root.find("vType")
    assert mc.get("id")=="motorcycle" and mc.get("vClass")=="motorcycle"
    assert mc.get("jmDriveAfterRedTime")=="-1"
    assert mc.get("jmIgnoreFoeProb")=="0"
    assert "lcPushyGap" not in mc.attrib
    assert root.findall("vType")[1].attrib=={"id":"ambulance"}


def test_stages_change_only_their_groups_and_preserve_speed_limits():
    dims=compile_attributes("dimensions","motorcycle")
    assert dims["width"]=="0.7" and "tau" not in dims
    lateral=compile_attributes("lateral","motorcycle")
    assert lateral["laneChangeModel"]=="SL2015" and "accel" not in lateral
    combined=compile_attributes("integrated","motorcycle")
    assert combined["tau"]=="0.8" and combined["actionStepLength"]=="0.1"
    assert "maxSpeed" not in combined
    assert compile_attributes("lateral","motorcycle",sublane=False)["laneChangeModel"]=="LC2013"


def test_candidate_rejects_duplicate_types_and_inconsistent_braking():
    with pytest.raises(ValueError):
        apply_vehicle_behavior(ET.fromstring('<routes><vType id="car"/><vType id="car"/></routes>'),"safe")
    with pytest.raises(ValueError):
        compile_attributes("integrated","motorcycle",{"motorcycle":{"emergencyDecel":1}})


def test_distribution_records_negative_clearance_without_clipping():
    d=Distribution()
    for value in [-.2, 0, .3]: d.add(value)
    assert d.export()["n"]==3
    assert d.export()["min"]==-.2


def test_parallel_episode_uses_overlap_clearance_and_duration():
    from types import SimpleNamespace
    import configuration.config as cfg
    cfg.ensure_sumo_tools_on_path()
    from observation.behavior_research import BehaviorResearch
    import traci.constants as tc
    records = {}
    simulation=SimpleNamespace(getOption=lambda _:".4", getDepartedIDList=lambda:[],
        getArrivedIDList=lambda:[], getCollisions=lambda:[],
        getEmergencyStoppingVehiclesIDList=lambda:[], getStartingTeleportIDList=lambda:[])
    vehicle=SimpleNamespace(getAllSubscriptionResults=lambda:records)
    observer=BehaviorResearch(SimpleNamespace(simulation=simulation,vehicle=vehicle),
                              {"motorcycle":(1.9,.7)},warmup=0)
    observer.types={"a":"motorcycle","b":"motorcycle"}
    for vid, position, lateral in (("a",10,-.5),("b",11,.5)):
        records[vid]={tc.VAR_SPEED:4,tc.VAR_ACCELERATION:0,tc.VAR_LANE_ID:"edge_0",
                      tc.VAR_LANEPOSITION:position,tc.VAR_LANEPOSITION_LAT:lateral,
                      tc.VAR_ACCUMULATED_WAITING_TIME:0}
    for instant in (0,.2,.4,.6,.8,1.0): observer.tick(instant)
    records.pop("b")
    observer.tick(1.2)
    result=observer.export()
    assert result["counts"]["parallel_episodes_ge_1s"]==1
    assert result["distributions"]["parallel.overlap_m"]["mean"]==pytest.approx(.9)


def test_first_demand_tick_uses_effective_sumo_step():
    from runtime.network_controller import NetworkRuntimeController
    from types import SimpleNamespace
    runtime=NetworkRuntimeController(["A"])
    observed=[]
    runtime.demand.tick=lambda traci,dt:observed.append(dt)
    runtime.incident.tick=lambda _:None
    runtime.capacity.tick_expiry=lambda *args:None
    runtime.emergency.tick=lambda *args:None
    traci=SimpleNamespace(simulation=SimpleNamespace(getDeltaT=lambda:.1))
    runtime.pre_step_actuators(traci,0)
    assert observed==[.1]


def test_older_registry_configuration_remains_legacy_compatible(monkeypatch):
    from types import SimpleNamespace
    import configuration.vehicle_behavior as module
    monkeypatch.setattr(module,"get_registry",lambda:SimpleNamespace(export_effective_config=lambda:{}))
    assert module.behavior_config()["active_profile"]=="legacy"
    assert module.compile_attributes("legacy","motorcycle")=={}
    with pytest.raises(ValueError,match="not configured"):
        module.compile_attributes("safe","motorcycle")
