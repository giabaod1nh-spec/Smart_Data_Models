"""Opt-in, passive Phase 1 measurements. No Observation/Kafka dependencies.

Debug JSONL is an export, not a crash-safe journal. Event times are simulation
times; crossing times are observation brackets, never interpolated timestamps.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import json
import math
import os
import re
from pathlib import Path
import xml.etree.ElementTree as ET

import configuration.config as cfg


FAMILIES = ("lane_samples", "crossings", "signal_intervals", "residual_queues",
            "trips", "lifecycle", "scenario_events", "quality_events")


class AnalyticsAccumulator:
    def __init__(self, run_id, *, max_records=10000, max_bytes=8 * 1024 * 1024):
        self.run_id = run_id
        self.max_records, self.max_bytes = max_records, max_bytes
        self.records = {name: [] for name in FAMILIES}
        self.count = self.bytes = self.sequence = 0
        self.overflow = False
        self.totals = Counter()

    def add(self, family, record):
        # A demand callback must not interrupt insertion/accounting on overflow.
        body = json.dumps(record, sort_keys=True, allow_nan=False, separators=(",", ":"))
        size = len(body.encode("utf-8")) + 160
        if self.count >= self.max_records or self.bytes + size > self.max_bytes:
            self.overflow = True
            return False
        identity = f"{self.run_id}/{family}/{body}".encode("utf-8")
        record = dict(record, record_id=hashlib.sha256(identity).hexdigest())
        self.records[family].append(record)
        self.count += 1
        self.bytes += size
        self.totals[family] += 1
        return True

    def drain(self, simulation_time, *, terminal=False, stage="LIVE"):
        self.sequence += 1
        batch = dict(run_id=self.run_id, batch_sequence=self.sequence,
                     measurement_profile="tccs-source-v1", simulation_time=simulation_time,
                     terminal=terminal, stage=stage, overflow=self.overflow,
                     families=self.records)
        self.records = {name: [] for name in FAMILIES}
        self.count = self.bytes = 0
        return batch

    def acknowledge(self, prefixes):
        """Called only after the existing Outbox transaction committed."""
        for family, expected in prefixes.items():
            if self.records[family][:len(expected)] != expected:
                raise RuntimeError("analytics prefix changed before Outbox commit")
        for family, expected in prefixes.items():
            del self.records[family][:len(expected)]
        self.count = sum(map(len, self.records.values()))
        self.bytes = sum(len(json.dumps(r, sort_keys=True, ensure_ascii=False,
            separators=(",", ":")).encode("utf-8")) + 160 for rows in self.records.values() for r in rows)
        self.sequence += 1


class MeasurementCollector:
    def __init__(self, run_id, run_dir, net_path, nodes, trips, runtime, *, outbox_mode=False):
        import traci.constants as tc
        self.tc, self.trips, self.runtime = tc, trips, runtime
        self.accumulator = AnalyticsAccumulator(run_id)
        self.outbox_mode = outbox_mode
        self.emit_approach_loss = not outbox_mode or os.getenv("SUMO_V1_APPROACH_LOSS", "1") == "1"
        self.persist_pending = None
        self.collection_errors = []
        self.source_complete = False
        self._finalizing = False
        self.export_path = Path(run_dir) / "analytics-batches.jsonl"
        self.tripinfo_path = Path(run_dir) / "analytics-tripinfo.xml"
        self._out = self.export_path.open("x", encoding="utf-8")
        self.previous = {}
        self.routes = {}
        self.visits = {}
        self.entry_losses = {}
        self.episodes = {}
        self.teleporting = set()
        self.signals = {}
        self.states = {}
        self.time = 0.0
        self._condition_index = 0
        self._condition_profiles = {}
        self._last_lane_sample = None
        self._context = None
        self._finished = False
        self.occupancy_native_unit = "UNVERIFIED"
        self._paths = {}
        self.quality = Counter()
        self.tls_node = {tls: node for node in nodes for tls in cfg.tls_ids_for_node(node)}
        self.zones = defaultdict(set)
        for tls, node in self.tls_node.items():
            for approach, edges in cfg.SENSING_EDGES.get(tls, {}).items():
                for edge in edges:
                    self.zones[edge].add((node, approach))
        net = ET.parse(net_path).getroot()
        self.lanes = {}
        self.lane_edge = {}
        self.edges = {}
        for edge in net.findall("edge"):
            eid = edge.get("id")
            self.edges[eid] = []
            for lane in edge.findall("lane"):
                lid = lane.get("id")
                self.lane_edge[lid] = eid
                self.edges[eid].append(lid)
                if eid in self.zones:
                    self.lanes[lid] = float(lane.get("length"))
        self.graph = defaultdict(list)
        self.connections = defaultdict(list)
        for element in net.findall("connection"):
            c = dict(element.attrib)
            a, b = c["from"] + "_" + c["fromLane"], c["to"] + "_" + c["toLane"]
            target = c.get("via") or b
            controlled = None
            if c.get("tl") in self.tls_node:
                node = self.tls_node[c["tl"]]
                approach = next((d for d, e in cfg.APPROACH_EDGES[c["tl"]].items()
                                 if e == c["from"]), None)
                controlled = dict(tls_id=c["tl"], link_index=int(c["linkIndex"]),
                                  intersection_id=node, approach_id=approach,
                                  lane_id=a, outgoing_lane=b, outgoing_edge=c["to"],
                                  direction=c.get("dir"),
                                  movement_id=f"{c['tl']}/{a}>{b}/{c.get('dir')}")
                self.connections[(c["tl"], int(c["linkIndex"]))].append(controlled)
            self.graph[a].append((target, controlled))
        # Uncontrolled internal connectors between two sensing segments remain
        # *inside* the same corridor. They must not generate a second arrival.
        self.corridor_zones = {edge: set(zones) for edge, zones in self.zones.items()}
        def bridge(lane, zones, internals):
            edge = self.lane_edge.get(lane, "")
            if not edge.startswith(":"):
                overlap = zones & self.zones.get(edge, set())
                for internal in internals:
                    self.corridor_zones.setdefault(self.lane_edge[internal], set()).update(overlap)
                return
            if lane in internals or len(internals) >= 16:
                return
            for nxt, controlled in self.graph.get(lane, ()):
                if controlled is None:
                    bridge(nxt, zones, internals + [lane])
        for lane, links in self.graph.items():
            zones = self.zones.get(self.lane_edge.get(lane), set())
            if zones:
                for nxt, controlled in links:
                    if controlled is None:
                        bridge(nxt, zones, [])
        self.trips.enable_measurements(self._accept_record, runtime.demand)
        runtime.demand.measurement_sink = self.trips.on_demand_measurement

    def _accept_record(self, family, record):
        if self.outbox_mode and family == "trips" and record.get("revision") == 1:
            family = "lifecycle"  # Arrival/cutoff is a lifecycle event, not a business result.
        accepted = self.accumulator.add(family, record)
        if self._finalizing and self.outbox_mode and self.accumulator.bytes >= 1024 * 1024:
            self.export()
        return accepted

    def start(self, t, now):
        tc = self.tc
        # SUMO 1.27.1 Lane.cpp forwards MSLane::getNettoOccupancy(), a
        # length ratio, despite the Python docstring saying percent. Do not
        # guess units from the magnitude (0.5 can mean 0.5% or 50%).
        if re.search(r"(?<![\d.])1\.27\.1(?![\d.])", t.getVersion()[1]):
            self.occupancy_native_unit = "RATIO_SUMO_1_27_1"
        t.enable_shared_vehicle_subscriptions()
        for tls in self.tls_node:
            t.trafficlight.subscribe(tls, (tc.TL_RED_YELLOW_GREEN_STATE,))
        for lane in self.lanes:
            t.lane.subscribe(lane, (tc.LAST_STEP_OCCUPANCY,))
        self.time = now
        self.observe_signals(t, now, "INITIAL_AFTER_CONTROLLERS")

    def _subscribe(self, t, vid):
        tc = self.tc
        variables = (tc.VAR_SPEED, tc.VAR_LANE_ID, tc.VAR_ROAD_ID, tc.VAR_LANEPOSITION,
                     tc.VAR_LENGTH, tc.VAR_TYPE, tc.VAR_ROUTE_INDEX,
                     tc.VAR_DEPARTURE, tc.VAR_DEPART_DELAY, tc.VAR_TIMELOSS)
        t.vehicle.subscribe(vid, variables)
        self.routes[vid] = tuple(t.vehicle.getRoute(vid))
        self.trips.measurement_departed(t, vid, self.time)

    def after_step(self, t, now):
        tc = self.tc
        before = self.time
        self.time = now
        departed = tuple(t.simulation.getDepartedIDList())
        arrived = tuple(t.simulation.getArrivedIDList())
        starting = set(t.simulation.getStartingTeleportIDList())
        ending = set(t.simulation.getEndingTeleportIDList())
        self.teleporting.update(starting)
        for vid in starting:
            self.entry_losses.pop(vid, None)
        for vid in departed:
            self._subscribe(t, vid)
        raw = t.vehicle.getAllSubscriptionResults()
        states = {}
        for vid, values in raw.items():
            if vid not in self.routes or not values or not values.get(tc.VAR_LANE_ID):
                continue
            state = dict(lane=values[tc.VAR_LANE_ID], edge=values[tc.VAR_ROAD_ID],
                         time_loss=values.get(tc.VAR_TIMELOSS),
                         pos=values.get(tc.VAR_LANEPOSITION), speed=values.get(tc.VAR_SPEED),
                         length=values.get(tc.VAR_LENGTH), route_index=values.get(tc.VAR_ROUTE_INDEX),
                         vehicle_class=self.trips.measurement_class(vid))
            states[vid] = state
            self.trips.measurement_cache(vid, values, tc, now)
            if vid not in self.teleporting and vid not in ending:
                self._crossings(vid, self.previous.get(vid), state, before, now)
        self.trips.measurement_step(now, states, arrived, starting, self.teleporting)
        for vid in set(self.previous) - states.keys():
            if vid not in self.teleporting:
                self._forget(vid)
        for vid in arrived:
            self._forget(vid)
        self.teleporting.difference_update(ending)
        self.states = states
        self.previous = states
        self.observe_signals(t, now, "AFTER_SUMO_BEFORE_CONTROLLERS")
        # The normal observation cadence can drift by a few simulation steps.
        # Capture the exact inventory for both 60 s and 300 s Gold windows.
        elapsed = now - cfg.WARMUP_SEC
        if elapsed >= 0 and abs(elapsed - 60 * round(elapsed / 60)) < 1e-7:
            self.sample_lanes(t, now)
        if self.accumulator.bytes >= 1024 * 1024:
            self.export()
        if self.accumulator.overflow:
            raise RuntimeError("Analytics accumulator overflow; measurements incomplete")

    def _forget(self, vid):
        self.routes.pop(vid, None)
        self.visits.pop(vid, None)
        self.entry_losses.pop(vid, None)
        self.episodes.pop(vid, None)

    def _path(self, a, b, route):
        key = (a, b, route)
        if key in self._paths:
            return self._paths[key]
        results = []
        allowed = set(route)
        def walk(lane, path, links):
            if lane == b:
                results.append((path, links))
                return
            if len(path) >= 16 or len(results) > 8:
                return
            for nxt, link in self.graph.get(lane, ()):
                edge = self.lane_edge.get(nxt, "")
                if nxt in path or (not edge.startswith(":") and edge not in allowed):
                    continue
                walk(nxt, path + [nxt], links + ([link] if link else []))
        walk(a, [a], [])
        # Ambiguous paths must not invent movements (especially shared lanes).
        result = results[0] if len(results) == 1 else None
        if len(self._paths) < 10000:
            self._paths[key] = result
        return result

    def _crossings(self, vid, old, new, before, now):
        visits = self.visits.setdefault(vid, {})
        if old is None:
            for zone in self.corridor_zones.get(new["edge"], ()):
                visits[zone] = visits.get(zone, 0) + 1
            return  # Spawn/first sight inside a corridor is not an arrival crossing.
        if old["edge"] == new["edge"]:
            return  # Lane changes within the corridor never create arrivals.
        route = self.routes.get(vid, ())
        lo, hi = old.get("route_index"), new.get("route_index")
        relevant = route[lo:hi + 2] if isinstance(lo, int) and isinstance(hi, int) and hi >= lo else route
        path = self._path(old["lane"], new["lane"], relevant)
        if path is None:
            self.entry_losses.pop(vid, None)
            self.quality["ambiguous_or_unresolved_transition"] += 1
            self.accumulator.add("quality_events", dict(vehicle_id=vid, simulation_time=now,
                kind="UNRESOLVED_CROSSING", previous_lane=old["lane"], lane_id=new["lane"],
                time_lower_bound=before, time_upper_bound=now))
            # Forget a pending intersection traversal rather than misattribute it.
            self.episodes.pop(vid, None)
            return
        lanes, links = path
        inferred = len(lanes) > 2
        previous_zones = self.corridor_zones.get(old["edge"], set())
        for lane in lanes[1:]:
            edge = self.lane_edge[lane]
            zones = self.corridor_zones.get(edge, set())
            for node, approach in sorted(zones - previous_zones):
                zone = (node, approach)
                visits[zone] = visits.get(zone, 0) + 1
                self._cross(vid, new, "APPROACH_ARRIVAL", node, approach, lane, None,
                            visits[zone], before, now, inferred)
            previous_zones = zones
        for link in links:
            zone = (link["intersection_id"], link["approach_id"])
            visit = visits.get(zone, 0)
            self._cross(vid, new, "STOP_LINE_CROSSING", *zone, link["lane_id"], link,
                        visit, before, now, inferred)
            self.episodes[vid] = (link, visit)
        episode = self.episodes.get(vid)
        if episode and episode[0]["outgoing_edge"] == new["edge"]:
            link, visit = self.episodes.pop(vid)
            self._cross(vid, new, "INTERSECTION_DEPARTURE", link["intersection_id"],
                        link["approach_id"], new["lane"], link, visit, before, now, inferred)

    def _cross(self, vid, state, kind, node, approach, lane, link, visit, before, now, inferred):
        movement = link["movement_id"] if link else None
        # Pair only a continuous visit. Spawn inside a corridor has no baseline.
        extra = {}
        zone = (node, approach)
        loss = state.get("time_loss")
        if kind == "APPROACH_ARRIVAL":
            self.entry_losses.setdefault(vid, {})[zone] = (visit, now, loss)
        elif kind == "STOP_LINE_CROSSING":
            entry = self.entry_losses.get(vid, {}).pop(zone, None)
            if (entry and entry[0] == visit and now > entry[1] and self._number(loss)
                    and self._number(entry[2]) and loss >= entry[2]):
                if self.emit_approach_loss:
                    extra["approach_time_loss_sec"] = loss - entry[2]
        self.accumulator.add("crossings", dict(vehicle_id=vid,
            **extra,
            vehicle_class=state["vehicle_class"], source_role=self.trips.measurement_role(vid),
            crossing_type=kind, boundary_id=f"{node}/{approach}/{kind}/{movement or 'corridor'}",
            intersection_id=node, approach_id=approach, lane_id=lane, movement_id=movement,
            visit_index=visit, simulation_time=now, time_lower_bound=before, time_upper_bound=now,
            measurement_method="UNIQUE_TOPOLOGY_PATH" if inferred else "ADJACENT_LANE_TRANSITION",
            quality="BRACKETED_PATH_INFERRED" if inferred else "BRACKETED_OBSERVED"))

    def _queue(self, lane):
        population = [s for s in self.states.values() if s["lane"] == lane]
        queued = [s for s in population if self._speed(s) is not None and s["speed"] < .1]
        valid_geometry = all(self._number(s.get("pos")) and self._number(s.get("length")) for s in queued)
        rear = min((max(0, s["pos"] - s["length"]) for s in queued), default=None) if valid_geometry else None
        front = max((s["pos"] for s in queued), default=None) if valid_geometry else None
        span = front - rear if rear is not None else (0.0 if not queued else None)
        censored = rear is not None and rear <= .5
        return population, dict(actual_queued_vehicle_count=len(queued),
            queued_vehicle_count_by_class=dict(Counter(s["vehicle_class"] or "UNKNOWN" for s in queued)),
            queue_spatial_length_m=span, queue_censored=censored,
            queue_bound="LOWER_BOUND_POSSIBLE_UPSTREAM_CONTINUATION" if censored else "WITHIN_ZONE_OBSERVED",
            queue_measurement_method="HALTED_SPEED_LT_0.1_MPS_FRONT_REAR_ENVELOPE",
            queue_scope="FULL_LANE_SEGMENT_INCLUDES_ALL_SOURCE_ROLES")

    @staticmethod
    def _number(value):
        return isinstance(value, (int, float)) and math.isfinite(value) and value >= 0

    def _speed(self, state):
        return state.get("speed") if self._number(state.get("speed")) else None

    def sample_lanes(self, t, now):
        if self._last_lane_sample == now:
            return
        self._last_lane_sample = now
        occupancy = t.lane.getAllSubscriptionResults()
        for lane, length in self.lanes.items():
            population, queue = self._queue(lane)
            speeds = [self._speed(s) for s in population if self._speed(s) is not None]
            occupied = occupancy.get(lane, {}).get(self.tc.LAST_STEP_OCCUPANCY)
            self.accumulator.add("lane_samples", dict(simulation_time=now, lane_id=lane,
                measurement_zone_id=f"lane:{lane}:0:{length}", zone_length_m=length,
                scopes=[dict(intersection_id=n, approach_id=a) for n, a in sorted(self.zones[self.lane_edge[lane]])],
                vehicle_count=len(population),
                vehicle_count_by_class=dict(Counter(s["vehicle_class"] or "UNKNOWN" for s in population)),
                speed_sum_all_kmh=sum(speeds) * 3.6, valid_speed_count=len(speeds),
                **self.occupancy_fields(occupied),
                measurement_method="VEHICLE_SUBSCRIPTIONS_AT_OBSERVATION_CADENCE", **queue))

    def occupancy_fields(self, native):
        valid = self._number(native)
        return dict(occupancy_native_value=native if valid else None,
                    occupancy_native_unit=self.occupancy_native_unit,
                    occupancy_percent=(native * 100 if valid and
                        self.occupancy_native_unit == "RATIO_SUMO_1_27_1" else None),
                    occupancy_method=("SUMO_LANE_NET_LENGTH_RATIO_V1_27_1_TO_PERCENT"
                        if self.occupancy_native_unit == "RATIO_SUMO_1_27_1"
                        else "SUMO_LANE_OCCUPANCY_NATIVE_UNIT_UNVERIFIED"),
                    occupancy_scope="FULL_LANE_SEGMENT_INCLUDES_PARTIAL_VEHICLES")

    def observe_signals(self, t, now, observation_point):
        raw = t.trafficlight.getAllSubscriptionResults()
        changed = t.take_changed_tls() if observation_point != "AFTER_SUMO_BEFORE_CONTROLLERS" else set()
        # Subscription results reflect the last simulationStep, not subsequent set commands.
        for tls in self.tls_node:
            if observation_point not in ("AFTER_SUMO_BEFORE_CONTROLLERS", "INITIAL_AFTER_CONTROLLERS", "CUTOFF_BEFORE_CLEANUP") and tls not in changed:
                continue
            chars = (raw.get(tls, {}).get(self.tc.TL_RED_YELLOW_GREEN_STATE)
                     if observation_point == "AFTER_SUMO_BEFORE_CONTROLLERS"
                     else t.trafficlight.getRedYellowGreenState(tls))
            if chars is None:
                raise RuntimeError(f"Missing physical TLS state: {tls}")
            for key, connections in self.connections.items():
                if key[0] != tls:
                    continue
                char = chars[key[1]]
                old = self.signals.get(key)
                if old is None:
                    self.signals[key] = (char, now, True)
                elif old[0] != char:
                    self._close_signal(key, old, now, False, observation_point)
                    if old[0] in "Gg" and char not in "Gg":
                        for lane in sorted({c["lane_id"] for c in connections}):
                            _, queue = self._queue(lane)
                            self.accumulator.add("residual_queues", dict(tls_id=tls, link_index=key[1],
                                lane_id=lane, simulation_time=now, green_end_time=now,
                                scope="LANE_NOT_MOVEMENT_ALLOCATION", observation_point=observation_point, **queue))
                    self.signals[key] = (char, now, False)

    def _close_signal(self, key, old, now, partial, point):
        for connection in self.connections[key]:
            self.accumulator.add("signal_intervals", dict(**connection, signal_state=old[0],
                start_time=old[1], end_time=now, simulation_time=now,
                duration_sec=now-old[1], partial_interval=partial or old[2],
                left_censored=old[2], right_censored=partial, observation_point=point))

    def scenario_events(self, now, control_mode):
        for event in self.runtime._condition_events[self._condition_index:]:
            state = self.runtime._condition_states.get(event["node"], {})
            identity = (event["node"], event["condition"])
            profile = event.get("config") or self._condition_profiles.get(identity) or (
                state.get("config") if state.get("condition") == event["condition"] else None)
            if profile:
                self._condition_profiles[identity] = profile
            weather = getattr(getattr(self.runtime, "capacity", None), "weather_scopes", {})
            self.accumulator.add("scenario_events", dict(event, simulation_time=event["time_s"],
                applied_profile=profile,
                actual_start_time=event["time_s"] if event["phase"] == "ACTIVE" else None,
                actual_end_time=event["time_s"] if event["phase"] == "CLEARED" else None,
                affected_intersection=event["node"],
                affected_lane=event.get("lane") or (profile or {}).get("lane_id"),
                affected_edges=sorted(weather.get(event["node"], ())) if event["condition"] == "RAIN" else None))
        self._condition_index = len(self.runtime._condition_events)
        per_node = {node: self.runtime._condition_states.get(node, {}).get("condition", "NORMAL"
                    if self.runtime.state.per_node_demand_profiles.get(node) == "normal" else None)
                    for node in set(self.tls_node.values())}
        conditions = set(per_node.values())
        context = dict(control_strategy=control_mode,
                       traffic_condition=next(iter(conditions)) if len(conditions) == 1 else "MIXED",
                       demand_condition=self.runtime.demand._condition_name,
                       per_node_conditions=per_node,
                       demand_profile=self.runtime.state.demand_profile_id)
        if context != self._context:
            self.accumulator.add("scenario_events", dict(kind="RESEARCH_CONTEXT", simulation_time=now, **context))
            self._context = context

    def export(self, *, terminal=False, stage="LIVE"):
        if self.outbox_mode:
            if self.persist_pending is not None:
                self.persist_pending()
            return None
        batch = self.accumulator.drain(self.time, terminal=terminal, stage=stage)
        self._out.write(json.dumps(batch, ensure_ascii=False, allow_nan=False) + "\n")
        self._out.flush()
        return batch

    def finalize_before_close(self, t, now, control_mode):
        self._finalizing = True
        self.time = now
        self.observe_signals(t, now, "CUTOFF_BEFORE_CLEANUP")
        self.sample_lanes(t, now)
        self.scenario_events(now, control_mode)
        for key, old in self.signals.items():
            self._close_signal(key, old, now, True, "CUTOFF_BEFORE_CLEANUP")
        self.signals.clear()
        self.trips.measurement_cutoff(now)
        self.accumulator.add("scenario_events", dict(kind="CUTOFF", simulation_time=now,
            incident_states=self.runtime._condition_states, crossing_quality_counts=dict(self.quality)))
        self.export(terminal=True, stage="PRE_CLOSE")

    def reconcile_after_close(self):
        try:
            owned_native = 0
            context = ET.iterparse(self.tripinfo_path, events=("start", "end"))
            _, root = next(context)
            for event, element in context:
                if event == "end" and element.tag == "tripinfo":
                    owned_native += element.get("id") in self.runtime.demand._requests
                    self.trips.measurement_tripinfo(dict(element.attrib), self.time)
                    element.clear()
                    root.clear()  # Do not retain an empty XML node for every completed trip.
                    if self.accumulator.bytes >= 1024 * 1024:
                        self.export(stage="TRIPINFO_RECONCILIATION")
            if self.outbox_mode:
                native_expected = 0
                for vid, state in self.runtime.demand._research_states.items():
                    if state in ("running", "arrived", "removed", "sumo_pending"):
                        native_expected += 1
                    else:
                        outcome = {"application_pending": "REQUESTED_PENDING", "rejected": "FAILED_INSERTION",
                                   "cancelled": "CANCELLED", "overflow": "OVERFLOW"}.get(state, "UNKNOWN")
                        self._accept_record("trips", dict(self.trips._measurement_base(vid),
                            outcome=outcome, simulation_time=self.time, cutoff=self.time,
                            revision=2, quality="NOT_DEPARTED_FINAL", demand_state=state))
                if owned_native != native_expected:
                    raise ValueError(f"TripInfo owned coverage {owned_native} != {native_expected}")
            self.source_complete = not self.collection_errors and not self.accumulator.overflow
            self.export(terminal=True, stage="FINAL")
        except Exception as exc:
            self.collection_errors.append(str(exc))
            raise
        finally:
            self._out.close()
            self.runtime.demand.measurement_sink = None
            self._finished = True
