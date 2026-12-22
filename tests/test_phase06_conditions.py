import copy
import sys
from pathlib import Path
from types import SimpleNamespace
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"Visualize"))
import configuration.config as cfg
from configuration.model_params import get_registry
from runtime.network_controller import NetworkRuntimeController
from runtime.scenario_runtime import tick_conditions


class Vehicles:
    defaults=dict(SpeedFactor=1.07,Accel=2,Decel=4,Tau=1,MinGap=2,MaxSpeedLat=1,
                  EmergencyDecel=8,ActionStepLength=.01)
    def __init__(self):
        self.data={"v":dict(self.defaults,edge="408246393#6",lane="408246393#6_0",pos=10,length=4.5)}
        self.calls=[]
    def __getattr__(self,name):
        if name.startswith("get") and name[3:] in self.defaults:
            return lambda vid:self.data[vid][name[3:]]
        if name.startswith("set") and name[3:] in self.defaults:
            def put(vid,value):self.data[vid][name[3:]]=value;self.calls.append((name,vid,value))
            return put
        raise AttributeError(name)
    def getIDList(self):return list(self.data)
    def getRoadID(self,vid):return self.data[vid]["edge"]
    def getLanePosition(self,vid):return self.data[vid]["pos"]
    def getLength(self,vid):return self.data[vid]["length"]
    def updateBestLanes(self,vid):pass
    def add(self,vid,rid,**kw):
        assert vid not in self.data
        self.data[vid]=dict(self.defaults,edge="408246393#6",lane="408246393#6_"+kw["departLane"],
                            pos=float(kw["departPos"]),length=4.5)
    def setStop(self,*a,**kw):self.calls.append(("setStop",a,kw))
    def isStopped(self,vid):return True
    def remove(self,vid):self.data.pop(vid,None)


def fake():
    vehicle=Vehicles();permissions={};speeds={};routes={}
    def allowed(lid):return permissions.get(lid,([],[]))[0]
    def denied(lid):return permissions.get(lid,([],[]))[1]
    def set_allowed(lid,classes):permissions[lid]=(list(classes),[])
    def set_denied(lid,classes):permissions[lid]=([],list(classes))
    t=SimpleNamespace(vehicle=vehicle,permissions=permissions,speeds=speeds,
        simulation=SimpleNamespace(getTime=lambda:0,getDepartedIDList=lambda:[],getDeltaT=lambda:.01),
        lane=SimpleNamespace(getIDList=lambda:[f"408246393#6_{i}" for i in range(3)],getLength=lambda _:100,
            getAllowed=allowed,getDisallowed=denied,setAllowed=set_allowed,setDisallowed=set_denied,
            getMaxSpeed=lambda lid:speeds.get(lid,10),setMaxSpeed=lambda lid,s:speeds.update({lid:s}),
            getLastStepVehicleIDs=lambda lid:[v for v,d in vehicle.data.items() if d["lane"]==lid]),
        edge=SimpleNamespace(getLaneNumber=lambda e:3 if e=="408246393#6" else 1),
        route=SimpleNamespace(getIDList=lambda:list(routes),add=lambda rid,edges:routes.update({rid:edges})),
        vehicletype=SimpleNamespace(getLength=lambda _:4.5))
    return t


def runtime():
    r=NetworkRuntimeController(["A"])
    r.incident._apply_markers=lambda *args:None
    r.condition_overrides={k:dict(start_s=2,duration_s=4) for k in ("RAIN","ACCIDENT","CONSTRUCTION")}
    return r


def test_dashboard_catalog_and_observed_scenario(monkeypatch):
    from api import control_api
    from simulation.backend import SumoBackend
    backend = SumoBackend(use_gui=False, publish_nodes=["A", "M"])
    monkeypatch.setattr(control_api, "engine", backend)
    catalog = control_api.get_scenario()
    assert [item["id"] for item in catalog["available"]] == [
        "normal", "morning_peak", "evening_peak", "rain", "accident", "construction"]
    assert catalog["demand_targets"] == ["A", "B", "C", "D"]
    backend._traci = fake()
    backend._started = True
    backend.runtime.condition_overrides = runtime().condition_overrides
    for name in (*cfg.DASHBOARD_SCENARIOS, "normal", "peak", "incident"):
        result = backend.set_scenario(name, "A", dashboard=True)
        assert result["scenarioId"] == name
        assert backend._attach_publish_identity("A", {})["scenario"] == name
        assert backend.scenarios["A"].current_scenario == name
        assert backend.runtime.state.per_node_scenarios["A"] == name
        assert backend.per_node_scenario["M"] == "normal"
    tick_conditions(backend.runtime, backend._traci, 7)
    backend._sync_recovered_scenarios()
    assert backend._attach_publish_identity("A", {})["scenario"] == "normal"
    assert backend.current_scenario == "normal"
    with pytest.raises(ValueError, match="nguồn cấp xe"):
        backend.set_scenario("morning_peak", "M", dashboard=True)
    assert backend.per_node_scenario["M"] == "normal"


@pytest.mark.parametrize("mixed", [False, True])
def test_dashboard_peak_sources_and_switching(mixed):
    from de.los23.profiles import StudyRegistry, private_actuator
    reg = get_registry()
    r = NetworkRuntimeController(["A", "B", "C", "D", "M"])
    if mixed:
        r.demand = private_actuator(StudyRegistry(reg, "mixed"), fallback_registry=reg)
    t = fake()
    for name in ("morning_peak", "evening_peak", "normal"):
        expected = reg.demand_profile(name)["source_targets"]
        totals, turns = {
            "morning_peak": ([3400, 4500, 2700, 1400], [.40, .45, .15]),
            "evening_peak": ([2000, 4600, 3100, 2800], [.15, .45, .40]),
            "normal": ([1200, 2100, 900, 600], [.28, .42, .30]),
        }[name]
        for node in "ABCD":
            r.apply_node_scenario(t, node, name, 1, dashboard=True)
            assert r.state.per_node_demand_profiles[node] == name
        sources = reg.boundary_sources()
        for node, total in zip("ABCD", totals):
            assert sum(rate for sid, rate in expected.items()
                       if sources[sid]["demand_scope_node"] == node) == pytest.approx(total)
        for sid, od in r.demand._od_by_source.items():
            if sid in sources:
                assert od.at(599)["movements"][sid] == pytest.approx(dict(zip(("left", "straight", "right"), turns)))
            row = od.at(1)
            assert row["total_vph"] == pytest.approx(sum(expected.values()))
            rate = row["total_vph"] * row["sources"][sid]
            assert rate > 0
            assert rate == pytest.approx(r.demand._buckets[sid].target_delta_vph +
                reg.boundary_sources().get(sid, {}).get("baseline_veh_per_hour", 0))
        assert row["sources"]["a_main"] * row["total_vph"] == pytest.approx(expected["a_main"])
        if mixed:
            assert len(row["sources"]) == 12
            assert row["movements"]["a_west_local_branch"] == {"straight": 1.0}


def test_exact_six_research_mappings_and_legacy_aliases():
    assert len(cfg.RESEARCH_TRAFFIC_CONDITIONS)==6
    for name in cfg.RESEARCH_TRAFFIC_CONDITIONS:
        demand,disturbance=cfg.condition_profiles(name)
        assert (demand,disturbance)==((name,"NONE") if name in {"NORMAL","MORNING_PEAK","EVENING_PEAK"} else ("NORMAL",name))
        assert cfg.is_known_scenario_id(name)
    assert cfg.normalize_scenario_id("accident")=="incident"
    assert cfg.is_known_scenario_id("oversaturated")
    with pytest.raises(ValueError):cfg.condition_profiles("MORNING_PEAK+RAIN")


@pytest.mark.parametrize("peak",["MORNING_PEAK","EVENING_PEAK"])
@pytest.mark.parametrize("disturbance",["RAIN","ACCIDENT","CONSTRUCTION"])
def test_peak_to_disturbance_changes_new_owned_requests_to_normal(peak,disturbance):
    r,t=runtime(),fake()
    r.apply_node_scenario(t,"A",peak,0)
    source="a_main"
    assert r.demand._od_by_source[source].at(0)["total_vph"]==16000
    r.apply_node_scenario(t,"A",disturbance,1)
    normal=r.demand._od_by_source[source].at(1)
    assert normal["total_vph"]==4800
    assert normal["movements"][source]=={"left":.28,"straight":.42,"right":.30}
    assert normal["composition"]==get_registry().export_effective_config()["composition"]["weights"]
    assert r._condition_states["A"]["demand"]=="NORMAL"


def test_rain_idempotent_new_vehicle_and_exact_restore():
    r,t=runtime(),fake();original=copy.deepcopy(t.vehicle.data["v"])
    r.apply_node_scenario(t,"A","RAIN",0);tick_conditions(r,t,2)
    assert t.vehicle.data["v"]["SpeedFactor"]==pytest.approx(1.07*.85)
    assert t.vehicle.data["v"]["EmergencyDecel"]==8
    r.apply_node_scenario(t,"A","RAIN",3)
    assert r._condition_states["A"]["start_s"]==2
    assert t.vehicle.data["v"]["Tau"]==1.2
    t.vehicle.data["new"]=dict(original,SpeedFactor=.93)
    t.simulation.getDepartedIDList=lambda:["new"]
    r.post_step_conditions(t,2.01)
    assert t.vehicle.data["new"]["SpeedFactor"]==pytest.approx(.93*.85)
    tick_conditions(r,t,6)
    assert t.vehicle.data["v"]==original
    assert t.vehicle.data["new"]["SpeedFactor"]==.93
    assert not r.capacity.weather_originals
    assert r._condition_states["A"]["phase"]=="RECOVERY"


def test_incident_safety_defer_idempotency_and_owned_clearance():
    r,t=runtime(),fake()
    r.apply_node_scenario(t,"A","ACCIDENT",0)
    t.vehicle.data["normal_blocker"]=dict(t.vehicle.data["v"],lane="408246393#6_1",pos=70)
    tick_conditions(r,t,2)
    assert not r.incident.vehicle_ids("A")
    t.vehicle.data["normal_blocker"]["pos"]=90
    tick_conditions(r,t,2.1);tick_conditions(r,t,2.2)
    assert r.incident.vehicle_ids("A")==["incident_A_0"]
    assert sum(c[0]=="setStop" for c in t.vehicle.calls)==1
    tick_conditions(r,t,6)
    assert "incident_A_0" not in t.vehicle.data and "normal_blocker" in t.vehicle.data
    assert r._condition_states["A"]["phase"]=="RECOVERY"


def test_incident_markers_follow_car_instead_of_stop_line():
    r,t=NetworkRuntimeController(["A"]),fake()
    polygons={}
    t.lane.getShape=lambda _: [(0,0),(100,0)]
    t.lane.getWidth=lambda _: 3.2
    t.polygon=SimpleNamespace(getIDList=lambda: list(polygons), remove=polygons.pop,
        add=lambda name,shape,**kwargs: polygons.update({name:shape}))
    for pos in (35,70,96):
        vid,=r.incident.stage_safe(t,"A","408246393#6_1",pos,300)
        front=t.vehicle.getLanePosition(vid)
        rear=front-t.vehicle.getLength(vid)
        zone=[x for x,y in polygons["incident_zone_A"]]
        sign=[x for x,y in polygons["incident_sign_border_A"]]
        assert 0 <= min(zone) < min(sign) < max(sign) < rear < front < max(zone) <= 100
        assert max(zone)-min(zone)==pytest.approx(25)
        if pos<90:
            assert (min(zone)+max(zone))/2==pytest.approx((front+rear)/2)
        r.incident.clear(t,"A")
        assert not polygons


def test_marker_uses_lane_distance_along_bends_and_clips_short_lanes():
    from actuators.incident import _lane_zone_shape, _sign_anchor
    t=fake()
    t.lane.getShape=lambda _: [(0,0),(10,0),(10,10)]
    t.lane.getWidth=lambda _: 3
    t.lane.getLength=lambda _: 40
    # Lane positions 15..35 cross the bend at 20 on a 20 m polyline.
    band=_lane_zone_shape(t,"lane",20,25)
    midpoints=[((a+c)/2,(b+d)/2) for (a,b),(c,d) in zip(band[:len(band)//2],reversed(band))]
    assert midpoints==[(7.5,0),(10,0),(10,7.5)]
    assert _sign_anchor(t,"lane",30)==pytest.approx((10,5,90))
    t.lane.getLength=lambda _: 20
    band=_lane_zone_shape(t,"lane",25,3)
    assert band[0][0]==band[-1][0]==0
    assert band[2][1]==band[3][1]==10


def test_construction_waits_for_empty_lane_and_restores_restricted_permissions():
    r,t=runtime(),fake();lane="408246393#6_1"
    t.permissions[lane]=(["motorcycle","passenger"],[])
    t.vehicle.data["v"]["lane"]=lane
    r.apply_node_scenario(t,"A","CONSTRUCTION",0);tick_conditions(r,t,2)
    assert not r.capacity.workzones["A"]["closed"]
    assert t.lane.getMaxSpeed(lane)==7
    t.vehicle.data["v"]["lane"]="408246393#6_0"
    tick_conditions(r,t,2.1)
    assert t.lane.getDisallowed(lane)==["all"]
    tick_conditions(r,t,6)
    assert t.lane.getAllowed(lane)==["motorcycle","passenger"]
    assert t.lane.getMaxSpeed(lane)==10
    assert "v" in t.vehicle.data


@pytest.mark.parametrize("before,after",[("RAIN","ACCIDENT"),("ACCIDENT","CONSTRUCTION"),("CONSTRUCTION","NORMAL"),("RAIN","NORMAL"),("ACCIDENT","NORMAL")])
def test_transitions_cleanup_previous_resources(before,after):
    r,t=runtime(),fake();r.apply_node_scenario(t,"A",before,0);tick_conditions(r,t,2)
    r.apply_node_scenario(t,"A",after,3)
    assert not r.capacity.weather_originals
    assert not r.capacity.workzones
    assert not r.incident.active_by_node
    assert t.vehicle.data["v"]["SpeedFactor"]==1.07
    r.clear_conditions(t)
    assert not r._condition_states


def test_config_validation_rejects_invalid_modifiers_and_timings():
    from configuration.parameter_registry import ParameterRegistry,YamlParameterBackend
    for modify in (lambda c:c["rain"]["modifiers"].update(Tau=-1),
                   lambda c:c["accident"].update(duration_s=0),
                   lambda c:c["construction"].update(work_speed_factor=2)):
        raw=YamlParameterBackend().load_raw();modify(raw["traffic_conditions"])
        with pytest.raises(ValueError):ParameterRegistry(raw).validate()


def test_paired_conditions_have_identical_scheduled_requests_and_conservation():
    fingerprints=[]
    for name in ("NORMAL","RAIN","ACCIDENT","CONSTRUCTION"):
        r,t=runtime(),fake();r.apply_node_scenario(t,"A",name,0)
        r.demand._baseline_owned=True;r.demand._try_insert=lambda *args:False
        r.demand.tick(None,15)
        fingerprints.append(list(r.demand._requests.values()))
        assert r.demand.research_snapshot()["conserved"]
    assert all(f==fingerprints[0] for f in fingerprints)


def test_temporary_route_failure_defers_identity_without_source_fifo_block():
    from actuators.demand import ScenarioDemandActuator
    a=ScenarioDemandActuator();a.set_profile("normal")
    for sid in a._buckets:a._profiles[(sid,True)]=[(0,7200 if sid=="a_main" else 0)]
    a._temporary_restrictions={"408246393#6_1"}
    accepted=[]
    def submit(t,sid,bucket):
        r=a._retry_requests[sid];vid=f"d_{sid}_{r.sequence}"
        if r.sequence==1 and a._temporary_restrictions:
            a._request_errors[vid]={"category":"temporary_route_restriction"}
            return False
        accepted.append(r);a._research_states[vid]="sumo_pending";a._research_accepted+=1
        return True
    a._try_insert=submit
    a.tick(None,1)
    held=a._requests["d_a_main_1"]
    assert len(accepted)==1 and accepted[0].sequence==2
    assert list(a._queues["a_main"])==[held]
    a._temporary_restrictions.clear();a.tick(None,.3)
    assert accepted[-1] is held and a.research_snapshot()["conserved"]


def test_synthetic_obstruction_is_not_an_owned_traffic_entry():
    from observation.capacity_research import CapacityResearch
    t=fake()
    t.vehicle.getAllSubscriptionResults=lambda:{}
    t.vehicle.getTypeID=lambda _:"car"
    t.vehicle.subscribe=lambda *a:None
    t.trafficlight=SimpleNamespace(getAllSubscriptionResults=lambda:{},subscribe=lambda *a:None)
    t.simulation.getDepartedIDList=lambda:["incident_A_0"]
    t.simulation.getArrivedIDList=lambda:[]
    t.simulation.getStartingTeleportIDList=lambda:[]
    t.simulation.getEndingTeleportIDList=lambda:[]
    t.simulation.getCollisions=lambda:[]
    observer=CapacityResearch(t,dict(connections=[],lane_groups={},edges={},lanes={}),{},warmup=0)
    observer.tick(.01,{},["incident_A_0"])
    assert [e["kind"] for e in observer.events]==["synthetic_entry"]


def test_combined_conditions_rejected_before_previous_effects_change():
    r,t=runtime(),fake()
    r.apply_node_scenario(t,"A","RAIN",0)
    with pytest.raises(ValueError,match="combined"):
        r.apply_node_scenario(t,"B","ACCIDENT",1)
    with pytest.raises(ValueError,match="combined"):
        r.apply_node_scenario(t,"B","MORNING_PEAK",1)
    assert r._condition_states["A"]["condition"]=="RAIN"


def test_weather_private_native_types_do_not_change_public_vehicle_identity():
    from simulation.traci_adapter import TraCIAdapter
    native_id=["motorcycle"]
    module=SimpleNamespace(vehicle=SimpleNamespace(getTypeID=lambda _:native_id[0],
        setAccel=lambda *a:None,remove=lambda *a:None),simulation=SimpleNamespace(getArrivedIDList=lambda:["v"]),
        simulationStep=lambda:None)
    port=TraCIAdapter(module)
    port.preserve_vehicle_type_identity("v")
    native_id[0]="motorcycle@v"
    assert port.vehicle.getTypeID("v")=="motorcycle"
    port.vehicle.setAccel("v",2)
    port._connected=True;port.simulation_step()
    assert not port._vehicle_type_identity


def test_rain_rejects_unsafe_effective_timestep_relation_without_mutating_vehicle():
    r,t=runtime(),fake()
    original=copy.deepcopy(t.vehicle.data["v"])
    t.vehicle.data["v"]["ActionStepLength"]=2
    before=copy.deepcopy(t.vehicle.data["v"])
    with pytest.raises(ValueError,match="incompatible"):
        r.capacity.set_rain(t,"A",True)
    assert t.vehicle.data["v"]==before
    assert not r.capacity.weather_originals


def test_existing_backend_demand_selector_cleans_up_rain():
    from simulation.backend import SumoBackend
    b=SumoBackend(use_gui=False,publish_nodes=["A"])
    t=fake();b._traci=t;b._started=True
    b.runtime.condition_overrides={"RAIN":dict(start_s=0)}
    b.set_scenario("RAIN",target_intersection="A")
    assert t.vehicle.data["v"]["SpeedFactor"]!=1.07
    b.set_demand_profile("NORMAL")
    assert t.vehicle.data["v"]["SpeedFactor"]==1.07
    assert not b.runtime._condition_states


def test_pending_incident_cleanup_does_not_depend_on_subscription():
    r,t=runtime(),fake()
    r.incident.active_by_node["A"]=["incident_A_0"]
    removed=[]
    def unavailable(vid):raise RuntimeError("pending vehicle not subscribed")
    t.vehicle.unsubscribe=unavailable
    t.vehicle.remove=lambda vid:removed.append(vid)
    r.incident.clear(t,"A")
    assert removed==["incident_A_0"]
    assert not r.incident.active_by_node
