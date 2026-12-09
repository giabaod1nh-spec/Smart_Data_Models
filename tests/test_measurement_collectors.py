"""Focused Phase 1 semantic checks; no SUMO process or downstream services."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Visualize"))
import configuration.config as cfg
cfg.ensure_sumo_tools_on_path()
from observation.analytics_collector import AnalyticsAccumulator, MeasurementCollector
from observation.trip_collector import TripCollector
from simulation.traci_adapter import TraCIAdapter


@pytest.fixture
def collector(tmp_path):
    demand = SimpleNamespace(_requests={}, _research_states={})
    runtime = SimpleNamespace(demand=demand)
    c = MeasurementCollector("unit", tmp_path, cfg.SUMO_ASSET_ROOT / "intersection.net.xml",
                             cfg.PUBLISH_NODES, TripCollector(), runtime)
    yield c
    c._out.close()


def test_bounded_accumulator_preserves_event_time_and_identity():
    a = AnalyticsAccumulator("r", max_records=1)
    assert a.add("crossings", {"simulation_time": .01, "vehicle_id": "v"})
    assert not a.add("crossings", {"simulation_time": .02})
    batch = a.drain(2)
    assert batch["overflow"] and batch["families"]["crossings"][0]["simulation_time"] == .01
    b = AnalyticsAccumulator("r")
    b.add("crossings", {"vehicle_id": "v", "simulation_time": .01})
    assert b.drain(5)["families"]["crossings"][0]["record_id"] == batch["families"]["crossings"][0]["record_id"]


def test_lane_zero_speed_is_included_and_queue_is_counted(collector):
    c = collector
    lane = next(iter(c.lanes))
    c.states = {"a": dict(lane=lane, speed=0, length=2, pos=2, vehicle_class="motorcycle"),
                "b": dict(lane=lane, speed=0, length=4, pos=10, vehicle_class="car"),
                "c": dict(lane=lane, speed=5, length=4, pos=20, vehicle_class="car")}
    t = SimpleNamespace(lane=SimpleNamespace(getAllSubscriptionResults=lambda: {}))
    c.sample_lanes(t, 1)
    sample = next(r for r in c.accumulator.records["lane_samples"] if r["lane_id"] == lane)
    assert sample["valid_speed_count"] == 3 and sample["speed_sum_all_kmh"] == 18
    assert sample["actual_queued_vehicle_count"] == 2 and sample["queue_spatial_length_m"] == 10
    assert sample["queue_censored"] and sample["occupancy_percent"] is None
    c.occupancy_native_unit = "RATIO_SUMO_1_27_1"
    assert c.occupancy_fields(.061701509872241586)["occupancy_percent"] == pytest.approx(6.170150987224159)
    c.occupancy_native_unit = "UNVERIFIED"
    assert c.occupancy_fields(.5)["occupancy_percent"] is None
    # TraCI's native server version can be "SUMO1.27.1" without whitespace.
    t.getVersion = lambda: (22, "SUMO1.27.1")
    t.enable_shared_vehicle_subscriptions = lambda: None
    t.take_changed_tls = lambda: set()
    t.lane.subscribe = lambda *args: None
    t.trafficlight = SimpleNamespace(subscribe=lambda *args: None,
        getAllSubscriptionResults=lambda: {}, getRedYellowGreenState=lambda tls: "r" * 100)
    c.start(t, 0)
    assert c.occupancy_native_unit == "RATIO_SUMO_1_27_1"


def test_short_c_west_lane_not_missed_and_corridor_connector_not_new_arrival(collector):
    c = collector
    link = next(link for links in c.connections.values() for link in links
                if link["intersection_id"] == "C" and link["approach_id"] == "West")
    assert c.lanes[link["lane_id"]] == .2
    upstream = cfg.SENSING_EDGES[link["tls_id"]]["West"][0]
    old_lane = c.edges[upstream][0]
    via = next(lane for lane, item in c.graph[link["lane_id"]] if item == link)
    c.routes["v"] = (upstream, c.lane_edge[link["lane_id"]], link["outgoing_edge"])
    c.trips._measurement_active["v"] = dict(vehicle_class="car", source_role="RUNTIME_DEMAND")
    old = dict(edge=upstream, lane=old_lane, route_index=0, vehicle_class="car")
    new = dict(edge=c.lane_edge[via], lane=via, route_index=1, vehicle_class="car")
    c._crossings("v", None, old, 0, .01)
    c._crossings("v", old, dict(old, lane=old_lane), .01, .02)
    c._crossings("v", old, new, .02, .03)
    events = c.accumulator.records["crossings"]
    assert [r["crossing_type"] for r in events] == ["STOP_LINE_CROSSING"]
    assert events[0]["quality"] == "BRACKETED_PATH_INFERRED"
    assert events[0]["time_lower_bound"] == .02
    # A later legitimate visit by the same vehicle remains measurable.
    c.lane_edge["outside_lane"] = "outside"
    c.graph["outside_lane"] = [(old_lane, None)]
    c.routes["v"] = ("outside",) + c.routes["v"]
    old = dict(old, route_index=1)
    new = dict(new, route_index=2)
    outside = dict(edge="outside", lane="outside_lane", route_index=0, vehicle_class="car")
    c._crossings("v", outside, old, 9, 9.01)
    c._crossings("v", old, new, 10, 10.01)
    events = c.accumulator.records["crossings"]
    assert [r["visit_index"] for r in events if r["crossing_type"] == "STOP_LINE_CROSSING"] == [1, 2]
    assert len({r["record_id"] for r in events}) == len(events)


def test_protected_permissive_intervals_and_green_end_residual(collector):
    c = collector
    key = next(iter(c.connections))
    c.connections = {key: c.connections[key]}
    c.tls_node = {key[0]: c.tls_node[key[0]]}
    char = ["G"]
    t = SimpleNamespace(take_changed_tls=lambda: {key[0]}, trafficlight=SimpleNamespace(
        getAllSubscriptionResults=lambda: {},
        getRedYellowGreenState=lambda tls: "r" * key[1] + char[0]))
    c.observe_signals(t, 0, "INITIAL_AFTER_CONTROLLERS")
    char[0] = "g"
    c.observe_signals(t, 2, "AFTER_POST_STEP_CONTROLLERS")
    assert not c.accumulator.records["residual_queues"]
    char[0] = "r"
    c.observe_signals(t, 5, "AFTER_POST_STEP_CONTROLLERS")
    intervals = c.accumulator.records["signal_intervals"]
    assert {r["signal_state"] for r in intervals} == {"G", "g"}
    assert {r["duration_sec"] for r in intervals} == {2, 3}
    assert c.accumulator.records["residual_queues"][0]["green_end_time"] == 5


def test_trip_totals_native_reconciliation_and_unfinished_separation():
    records = []
    trips = TripCollector(max_records=1)
    demand = SimpleNamespace(_requests={"v": SimpleNamespace(vehicle_type="car", scheduled_departure=1)},
                             _research_states={"pending": "application_pending"})
    trips.enable_measurements(lambda family, record: records.append((family, record)), demand)
    trips._measurement_active["active"] = dict(trips._measurement_base("active"))
    trips.measurement_cutoff(10)
    assert {r["outcome"] for f, r in records} == {"UNFINISHED", "REQUESTED_PENDING"}
    trips.measurement_tripinfo(dict(id="v", depart="2", arrival="8", duration="6", waitingTime="3.5",
                                    timeLoss="4", departDelay="0", vType="car", vaporized=""), 10)
    final = records[-1][1]
    assert final["outcome"] == "COMPLETED" and final["waiting_time_sec"] == 3.5
    assert final["travel_time_sec"] == 6 and final["departure_delay_sec"] == 1
    assert final["sumo_departure_delay_sec"] == 0
    trips.measurement_tripinfo(dict(id="cut", depart="2", arrival="-1", duration="8",
                                    waitingTime="3", timeLoss="4", vType="car", vaporized="end"), 10)
    assert records[-1][1]["outcome"] == "UNFINISHED"


def test_live_stream_and_measurement_subscription_union():
    calls = []
    native = SimpleNamespace(vehicle=SimpleNamespace(subscribe=lambda vid, variables: calls.append(set(variables))),
                             trafficlight=SimpleNamespace())
    t = TraCIAdapter(native)
    t.enable_shared_vehicle_subscriptions()
    t.vehicle.subscribe("v", (1, 2))
    t.vehicle.subscribe("v", (3, 4))
    assert calls[-1] == {1, 2, 3, 4}


def test_research_conditions_do_not_collapse_into_peak_alias(collector):
    c = collector
    c.runtime._condition_events = []
    c.runtime.state = SimpleNamespace(demand_profile_id="peak", per_node_demand_profiles={n: "peak" for n in cfg.PUBLISH_NODES})
    c.runtime.demand._condition_name = "MORNING_PEAK"
    for condition in ("MORNING_PEAK", "EVENING_PEAK", "RAIN"):
        c.runtime._condition_states = {n: dict(condition=condition, config={}) for n in cfg.PUBLISH_NODES}
        c.scenario_events(1, "FIXED")
    events = c.accumulator.records["scenario_events"]
    assert [r["traffic_condition"] for r in events] == ["MORNING_PEAK", "EVENING_PEAK", "RAIN"]
