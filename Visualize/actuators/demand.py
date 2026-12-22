"""ScenarioDemandActuator — deterministic bucket scheduler; owns profile−baseline only."""
from __future__ import annotations

import hashlib
import logging
import math
from collections import deque
from actuators.arrival import ArrivalClock
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

from configuration.lane_policy import movement_from_route_key, preferred_depart_lane
from configuration.model_params import get_registry
from configuration.turn_routes import to_edge_for_route_key, turn_edge_for_route_key

log = logging.getLogger(__name__)

# Try freer departure placements when the entry edge is contested.
_DEPART_TRIES = (
    ("free", "base"),
    ("free", "free"),
    ("best", "random_free"),
)

# Higher rank wins when a source feeds multiple intersections with different profiles.
_PROFILE_SEVERITY = {
    "normal": 0,
    "peak": 2,
    "morning_peak": 2,
    "evening_peak": 2,
    "heavy_traffic": 2,
    "oversaturated": 3,
}


@dataclass
class SourceBucket:
    source_id: str
    target_delta_vph: float
    interval_s: float
    accumulator_s: float = 0.0
    scheduled: int = 0
    inserted: int = 0
    failed: int = 0
    pending: int = 0


@dataclass(frozen=True)
class VehicleRequest:
    """Identity and sampled attributes of a submission retained across retries."""
    sequence: int
    source_id: str
    route_key: str
    origin: str
    via: str
    destination: str
    vehicle_type: str
    scheduled_departure: float = 0.0
    public_delta: bool = True


class ScenarioDemandActuator:
    """
    Hybrid ownership: static rou owns baseline_veh_per_hour;
    this actuator inserts only max(0, profile_target - baseline).

    Demand can be scoped per intersection via each source's demand_scope_node.
    A source keeps its existing route even if it travels through other nodes.
    """

    def __init__(self, seed: int = 42, *, stochastic: bool = False):
        self.seed = int(seed)
        self.stochastic = bool(stochastic)
        self._intensity = 1.0
        self.measurement_sink = None  # Passive opt-in lifecycle observer.
        self.profile_id: str = "normal"
        self.default_profile_id: str = "normal"
        self.node_profiles: Dict[str, str] = {}
        self._buckets: Dict[str, SourceBucket] = {}
        self._seq = 0
        self._retry_requests: Dict[str, VehicleRequest] = {}
        # Private research state: never included in public insertion_stats.
        self._research_states: Dict[str, str] = {}
        self._research_accepted = 0
        self._research_requested = 0
        self._research_departed = 0
        self._clock = 0.0
        self._clocks = {}
        self._queues = {}
        self._requests = {}
        self._attempts = {}
        self._next_attempt = {}
        self._delay = []
        self._route_cache = {}
        self._route_epoch = None
        self._route_failures = 0
        self._route_validated = set()
        self._temporary_restrictions = set()
        self._deferred_until = {}
        self._teleports = set()
        self._teleported_ids = set()
        self._baseline_owned = False
        self._profiles = {}
        self._od = None
        self._od_by_source = {}
        self._condition_name = None
        self._sampling_time = 0.0
        self._failure_classes = {}
        self._request_errors = {}
        self._movement_requested = {}
        self._movement_departed = {}
        self.enabled = True
        self._last_logged_failed = 0
        self.stats: Dict[str, Any] = {
            "inserted_total": 0,
            "failed_total": 0,
            "pending_total": 0,
            "scheduled_total": 0,
        }

    @property
    def intensity(self) -> float:
        """Scale profile-minus-baseline demand; preserve baseline ownership."""
        return self._intensity

    @intensity.setter
    def intensity(self, value: float) -> None:
        value = float(value)
        if not math.isfinite(value) or value < 0:
            raise ValueError("Demand intensity must be finite and non-negative")
        self._intensity = value
        if self._buckets:
            self._rebuild_buckets(active_profile=self.profile_id, scope=None)

    def set_profile(
        self,
        profile_id: str,
        target_intersection: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not target_intersection:
            self._od = None
            self._od_by_source.clear()
        else:
            sources = get_registry().boundary_sources()
            for sid in list(self._od_by_source):
                if sources[sid]["demand_scope_node"] == target_intersection:
                    self._od_by_source.pop(sid)
        if target_intersection:
            self.node_profiles[str(target_intersection)] = profile_id
            self.profile_id = profile_id
        else:
            # Network-wide: one default profile for every source.
            self.default_profile_id = profile_id
            self.profile_id = profile_id
            self.node_profiles.clear()
        return self._rebuild_buckets(active_profile=profile_id, scope=target_intersection)

    def demand_targets(self):
        return {src["demand_scope_node"] for src in get_registry().boundary_sources().values()}

    def source_deltas_for_node(self, node_id: str) -> Dict[str, float]:
        """Use the same registry that built the buckets, including mixed LOS feeders."""
        sources = get_registry().boundary_sources()
        return {
            sid: float(bucket.target_delta_vph)
            for sid, bucket in self._buckets.items()
            if sources[sid]["demand_scope_node"] == node_id
        }

    def _profile_for_node(self, node_id: str) -> str:
        return self.node_profiles.get(node_id, self.default_profile_id)

    def _effective_target_vph(
        self,
        source_id: str,
        src: Dict[str, Any],
        profile_targets: Dict[str, Dict[str, float]],
    ) -> Tuple[float, str]:
        """
        Return (target_vph, winning_profile_id) for a boundary source.

        Per-intersection profiles apply to the source's declared logical owner.
        """
        base_pid = self.default_profile_id
        best_pid = base_pid
        best_tgt = float(
            profile_targets.get(base_pid, {}).get(source_id, src["baseline_veh_per_hour"])
        )
        best_sev = _PROFILE_SEVERITY.get(base_pid, 0)
        src_node = str(src["demand_scope_node"])

        for node_id, pid in self.node_profiles.items():
            if src_node != str(node_id):
                continue
            tgt = float(profile_targets.get(pid, {}).get(source_id, src["baseline_veh_per_hour"]))
            sev = _PROFILE_SEVERITY.get(pid, 0)
            if sev > best_sev or (sev == best_sev and tgt > best_tgt):
                best_sev = sev
                best_tgt = tgt
                best_pid = pid
        return best_tgt, best_pid

    def _rebuild_buckets(
        self,
        *,
        active_profile: str,
        scope: Optional[str],
    ) -> Dict[str, Any]:
        reg = get_registry()
        sources = reg.boundary_sources()
        # Collect all profiles we might need.
        needed = {self.default_profile_id, *self.node_profiles.values(), active_profile}
        profile_targets: Dict[str, Dict[str, float]] = {}
        for pid in needed:
            prof = reg.demand_profile(pid)
            profile_targets[pid] = {
                k: float(v) for k, v in (prof.get("source_targets") or {}).items()
            }

        prev_pending = {sid: b.pending for sid, b in self._buckets.items()}
        prev_acc = {sid: b.accumulator_s for sid, b in self._buckets.items()}
        self._buckets.clear()
        self._last_logged_failed = 0
        winning: Dict[str, str] = {}
        ordered_sources = sorted(sources.items())
        source_count = max(1, len(ordered_sources))
        for source_index, (sid, src) in enumerate(ordered_sources):
            base = float(src["baseline_veh_per_hour"])
            tgt_f, win_pid = self._effective_target_vph(sid, src, profile_targets)
            if tgt_f < base:
                raise ValueError(
                    f"Reject profile mix: {sid} target {tgt_f} < baseline {base}"
                )
            delta = (tgt_f - base) * self.intensity
            interval = 3600.0 / delta if delta > 0 else 1e9
            bucket = SourceBucket(
                source_id=sid,
                target_delta_vph=delta,
                interval_s=interval,
            )
            # Preserve owed inserts / accumulator across profile rebuilds. On
            # cold start, stagger source phases so all boundary sources do not
            # insert on the same simulation step.
            bucket.pending = int(prev_pending.get(sid, 0))
            if sid in prev_acc:
                bucket.accumulator_s = float(prev_acc[sid])
            elif delta > 0:
                # Source 0 is due on the first tick; remaining sources are
                # spaced uniformly across one insertion interval. This gives
                # continuous traffic from startup without a synchronized burst.
                phase_fraction = (source_count - source_index) / source_count
                bucket.accumulator_s = interval * phase_fraction
            self._buckets[sid] = bucket
            winning[sid] = win_pid

        log.info(
            "Demand rebuild active=%s scope=%s node_profiles=%s deltas=%s winners=%s",
            active_profile,
            scope or "network",
            dict(self.node_profiles),
            {k: round(v.target_delta_vph, 1) for k, v in self._buckets.items()},
            winning,
        )
        return {
            "profile_id": active_profile,
            "scope": scope or "network",
            "node_profiles": dict(self.node_profiles),
            "deltas": {k: v.target_delta_vph for k, v in self._buckets.items()},
            "source_profile_winners": winning,
        }

    def _pick_route_vtype(self, source_id: str, n: int) -> Tuple[str, str, str, str, str]:
        reg = get_registry()
        src = reg.boundary_sources()[source_id]
        comp = reg.export_effective_config().get("composition") or {}
        weights = dict(comp.get("weights") or {})
        h = int(hashlib.md5(f"{self.seed}:{source_id}:{n}".encode()).hexdigest()[:8], 16)
        rd = src.get("route_distribution") or {source_id: 1.0}
        od = self._od_by_source.get(source_id, self._od)
        if od is not None:
            row = od.at(self._sampling_time)
            rd = {f"{source_id}_{mov}": weight for mov, weight in row["movements"][source_id].items()}
            weights = row["composition"]
        items = list(rd.items())
        r = (h % 10000) / 10000.0
        cum = 0.0
        route_key = items[-1][0]
        for k, p in items:
            cum += float(p)
            if r <= cum:
                route_key = k
                break
        wv = list(weights.items()) or [("motorcycle", 1.0)]
        r2 = ((h // 10000) % 10000) / 10000.0
        cum = 0.0
        vtype = wv[-1][0]
        for k, p in wv:
            cum += float(p)
            if r2 <= cum:
                vtype = k
                break
        return (
            route_key,
            src["source_edge"],
            turn_edge_for_route_key(source_id, route_key, src),
            to_edge_for_route_key(source_id, route_key, src),
            vtype,
        )

    def tick(self, traci_module, dt: float) -> int:
        if not self.enabled or dt <= 0:
            return 0
        policy = get_registry().insertion_policy()
        end = self._clock + dt
        # Reuse only during this step. Overlay/permission changes are applied
        # before the next tick; never retain routes across restriction changes.
        self._route_cache.clear()
        inserted = 0
        for sid, bucket in self._buckets.items():
            queue = self._queues.setdefault(sid, deque())
            baseline = float(get_registry().boundary_sources()[sid]["baseline_veh_per_hour"])
            for public_delta, rate in ((True, bucket.target_delta_vph), (False, baseline)):
                if not public_delta and not self._baseline_owned:
                    continue
                key = (sid, public_delta)
                clock = self._clocks.setdefault(key, ArrivalClock(f"{self.seed}:{sid}:{public_delta}", "poisson" if self.stochastic else policy.get("arrival_model", "uniform")))
                profile = self._profiles.get(key)
                od = self._od_by_source.get(sid, self._od)
                if od is not None:
                    profile = od.rate_profile(sid, baseline, public_delta)
                if profile and public_delta:
                    profile = [(start, value * self.intensity) for start, value in profile]
                due = clock.advance_profile(end, profile) if profile else clock.advance(end, rate)
                for scheduled in due:
                    self._seq += 1
                    self._sampling_time = scheduled
                    attrs = self._pick_route_vtype(sid, self._seq)
                    request = VehicleRequest(self._seq, sid, *attrs, scheduled, public_delta)
                    queue.append(request)
                    vid = f"d_{sid}_{request.sequence}"
                    self._requests[vid] = request
                    self._research_requested += 1
                    self._movement_requested[request.route_key] = self._movement_requested.get(request.route_key, 0) + 1
                    self._research_states[vid] = "application_pending"
                    if self.measurement_sink is not None:
                        self.measurement_sink(vid, "REQUESTED_PENDING", self._clock,
                                              scheduled_departure_time=scheduled)
                    if public_delta:
                        bucket.scheduled += 1
                        bucket.pending += 1
                        self.stats["scheduled_total"] += 1
            for _ in range(max(1, int(policy.get("max_retries", 3)) * 2)):
                if not queue:
                    break
                request = queue[0]
                vid = f"d_{request.source_id}_{request.sequence}"
                if self._clock < self._deferred_until.get(vid,0):
                    queue.rotate(-1)
                    continue
                if self._clock < self._next_attempt.get(sid, 0.0):
                    break
                self._retry_requests[sid] = request
                if self._try_insert(traci_module, sid, bucket):
                    if self.measurement_sink is not None:
                        self.measurement_sink(vid, "INSERTION_PENDING", self._clock,
                                              attempt=self._attempts.get(vid))
                    queue.popleft()
                    self._deferred_until.pop(vid,None)
                    inserted += 1
                    if request.public_delta:
                        bucket.pending -= 1
                        bucket.inserted += 1
                        self.stats["inserted_total"] += 1
                else:
                    if self.measurement_sink is not None:
                        self.measurement_sink(vid, "INSERTION_ATTEMPT_FAILED", self._clock,
                            attempt=self._attempts.get(vid), retryable=True,
                            error=self._request_errors.get(vid))
                    backoff = float(policy.get("retry_backoff_s", .25))
                    temporary = bool(self._temporary_restrictions) and self._request_errors.get(vid,{}).get("category")=="temporary_route_restriction"
                    if temporary:
                        self._deferred_until[vid] = self._clock + backoff
                        queue.rotate(-1)  # Retain identity; other OD requests can proceed.
                    else:
                        self._next_attempt[sid] = self._clock + backoff
                    if request.public_delta:
                        bucket.failed += 1
                        self.stats["failed_total"] += 1
                    if not temporary:break
        self._clock = end
        self.stats["pending_total"] = sum(b.pending for b in self._buckets.values())
        failed = int(self.stats["failed_total"])
        if failed - self._last_logged_failed >= 250:
            log.warning(
                "Demand insert pressure profile=%s inserted=%s failed=%s pending=%s",
                self.profile_id,
                self.stats["inserted_total"],
                failed,
                self.stats["pending_total"],
            )
            self._last_logged_failed = failed
        return inserted

    def _try_insert(self, traci_module, source_id: str, bucket: SourceBucket) -> bool:
        request = self._retry_requests.get(source_id)
        if request is None:
            self._seq += 1
            route_key, fr, via, to, vtype = self._pick_route_vtype(source_id, self._seq)
            request = VehicleRequest(self._seq, source_id, route_key, fr, via, to, vtype)
            self._retry_requests[source_id] = request
        route_key, fr, via, to, vtype = (request.route_key, request.origin, request.via,
                                         request.destination, request.vehicle_type)
        rid = f"r_{source_id}_{request.sequence}"
        vid = f"d_{source_id}_{request.sequence}"
        self._attempts[vid] = self._attempts.get(vid, 0) + 1
        try:
            # A lane restriction change invalidates reuse. Types/permissions are
            # represented by vType, restrictions by the current lane signature.
            from configuration.network_topology import EDGE_BY_ID
            key = (fr, via, to, vtype, self._route_epoch)
            cached = self._route_cache.get(key)
            if cached is None:
                from configuration.network_topology import CONNECTIONS, TURN_BY_OD
                if fr in EDGE_BY_ID:
                    source = get_registry().boundary_sources()[source_id]
                    incoming = source["turn_from_edge"]
                    movement = movement_from_route_key(route_key)
                    prefix = list(traci_module.simulation.findRoute(fr, incoming, vtype).edges)
                    edges = []
                    for outgoing in sorted({edge for (edge_in, edge), mov in TURN_BY_OD.items() if edge_in == incoming and mov == movement}):
                        goal = to if via == incoming else via
                        leg = list(traci_module.simulation.findRoute(outgoing, goal, vtype).edges)
                        tail = list(traci_module.simulation.findRoute(goal, to, vtype).edges)
                        if prefix and leg and tail:
                            candidate = prefix + leg + tail[1:]
                            # A connected SUMO route may revisit an edge. The
                            # configured upstream origin and downstream waypoint
                            # can require a loop; rejecting it blocks the source
                            # FIFO without changing the sampled request's OD.
                            edges = candidate
                            break
                    if not edges:
                        raise ValueError("no permitted route for sampled movement")
                else:
                    first = list(traci_module.simulation.findRoute(fr, via, vtype).edges)
                    second = list(traci_module.simulation.findRoute(via, to, vtype).edges)
                    if not first or not second or first[-1] != second[0]:
                        raise ValueError("no connected route through requested waypoint")
                    edges = first + second[1:]
                links = {(c["from"], c["to"]) for c in CONNECTIONS}
                if fr in EDGE_BY_ID and any((x, y) not in links for x, y in zip(edges, edges[1:])):
                    raise ValueError("route contains disconnected edges")
                if fr in EDGE_BY_ID:
                    source = get_registry().boundary_sources()[source_id]
                    incoming = source["turn_from_edge"]
                    index = edges.index(incoming)
                    if index + 1 >= len(edges) or TURN_BY_OD.get((incoming, edges[index + 1])) != movement_from_route_key(route_key):
                        raise ValueError("resolved route violates sampled turning movement")
                if hasattr(traci_module.route, "getIDList") and rid in traci_module.route.getIDList():
                    if list(traci_module.route.getEdges(rid)) != edges:
                        rid = f"{rid}_retry_{self._attempts[vid]}"
                        traci_module.route.add(rid, edges)
                else:
                    traci_module.route.add(rid, edges)
                self._route_cache[key] = rid
            else:
                rid = cached
        except Exception as error:
            self._route_failures += 1
            category = "invalid_route" if isinstance(error, (ValueError, KeyError)) else "traci_route_error"
            if self._temporary_restrictions:
                # Native permission closures are temporary; retry the unchanged
                # request after clearance without holding unrelated OD in FIFO.
                category = "temporary_route_restriction"
            self._failure_classes[category] = self._failure_classes.get(category, 0) + 1
            self._request_errors[vid] = {"category": category, "message": str(error)}
            if self._temporary_restrictions:
                self._request_errors[vid].update(cause_verified=False,
                    restriction_lanes=sorted(self._temporary_restrictions),
                    note="failure during temporary restrictions; revalidate unchanged OD after clearance")
            log.debug("route failure %s: %s", vid, error)
            return False
        try:
            lane_count = int(traci_module.edge.getLaneNumber(fr))
        except Exception:
            lane_count = 1
        self._route_validated.add(vid)
        preferred_lane = preferred_depart_lane(
            vtype, movement_from_route_key(route_key), lane_count
        )
        departure_tries = ((preferred_lane, "base"),) + _DEPART_TRIES

        last_err: Exception | None = None
        for depart_lane, depart_pos in departure_tries:
            try:
                traci_module.vehicle.add(
                    vid,
                    rid,
                    typeID=vtype,
                    depart="now",
                    departLane=depart_lane,
                    departPos=depart_pos,
                    departSpeed="0",
                )
                self._research_states[vid] = "sumo_pending"
                self._research_accepted += 1
                self._retry_requests.pop(source_id, None)
                return True
            except Exception as e:
                last_err = e
                continue
        log.debug("insert fail %s route=%s: %s", vid, route_key, last_err)
        if self._temporary_restrictions:
            self._request_errors[vid]=dict(category="temporary_route_restriction",cause_verified=False,
                stage="vehicle.add",message=str(last_err),restriction_lanes=sorted(self._temporary_restrictions))
            key="insertion_failure_during_restriction"
            self._failure_classes[key]=self._failure_classes.get(key,0)+1
        return False

    def set_traffic_condition(self, condition, *, total_vph=None, target_node=None):
        from configuration.od_demand import condition_demand
        profile = self.node_profiles.get(target_node)
        od = condition_demand(condition, get_registry(), total_vph=total_vph,
                              use_configured_peak=profile == condition.lower())
        self._condition_name = condition.upper()
        if target_node is None:
            self._od = od
            self._od_by_source.clear()
        else:
            for sid, source in get_registry().boundary_sources().items():
                if source["demand_scope_node"] == target_node:
                    self._od_by_source[sid] = od

    def set_arrival_profile(self, source_id, segments, *, model="uniform", baseline=False):
        """Internal experiment control; no API payload changes."""
        if source_id not in self._buckets:
            raise ValueError("unknown source")
        probe = ArrivalClock(0, model)
        probe.advance_profile(0, segments)
        key = (source_id, not baseline)
        if self._clock:
            raise ValueError("configure arrival model before first step")
        self._profiles[key] = list(segments)
        self._clocks[key] = ArrivalClock(f"{self.seed}:{source_id}:{not baseline}", model)

    def research_on_step(self, traci_module) -> None:
        departed = traci_module.simulation.getDepartedIDList()
        arrived = traci_module.simulation.getArrivedIDList()
        now = float(traci_module.simulation.getTime()) if hasattr(traci_module.simulation, "getTime") else self._clock
        for vid in departed:
            if self._research_states.get(vid) == "sumo_pending":
                self._research_states[vid] = "running"
                self._research_departed += 1
                if vid in self._requests:
                    request = self._requests[vid]
                    self._delay.append(now - request.scheduled_departure)
                    self._movement_departed[request.route_key] = self._movement_departed.get(request.route_key, 0) + 1
        for vid in arrived:
            if self._research_states.get(vid) in ("running", "sumo_pending"):
                self._research_states[vid] = "arrived"
        simulation = traci_module.simulation
        if hasattr(simulation, "getStartingTeleportIDList"):
            starting = simulation.getStartingTeleportIDList()
            self._teleports.update(starting)
            self._teleported_ids.update(v for v in starting if v in self._research_states)
            self._teleports.difference_update(simulation.getEndingTeleportIDList())
        if hasattr(traci_module, "vehicle") and hasattr(traci_module.vehicle, "getIDList"):
            active = set(traci_module.vehicle.getIDList())
            for vid, state in list(self._research_states.items()):
                if state == "running" and vid not in active and vid not in self._teleports:
                    self._research_states[vid] = "removed"

    def research_snapshot(self):
        names = ("application_pending", "sumo_pending", "running", "arrived", "rejected", "cancelled", "overflow", "removed")
        counts = {name: sum(s == name for s in self._research_states.values()) for name in names}
        return {**counts, "requested": self._research_requested,
                "accepted": self._research_accepted, "departed": self._research_departed,
                "conserved": self._research_requested == sum(counts.values()),
                "retry_count": sum(max(0, n - 1) for n in self._attempts.values()),
                "route_failures": self._route_failures,
                "departure_delay_mean_s": sum(self._delay) / len(self._delay) if self._delay else None,
                "unfinished": counts["application_pending"] + counts["sumo_pending"] + counts["running"],
                "scope": "owned normal runtime requests; excludes emergency and incident vehicles",
                "route_failure_classes": dict(self._failure_classes),
                "movement_requested": dict(self._movement_requested),
                "movement_departed": dict(self._movement_departed),
                "condition": self._condition_name,
                "od_segments": self._od.segments if self._od is not None else None,
                "teleported_unique": len(self._teleported_ids),
                "route_error_examples": list(self._request_errors.values())[:10],
                "teleporting": len(self._teleports & self._research_states.keys())}

    def source_stats(self) -> Dict[str, Any]:
        return {
            sid: {
                "target_delta_vph": b.target_delta_vph,
                "interval_s": round(b.interval_s, 3),
                "scheduled": b.scheduled,
                "inserted": b.inserted,
                "failed": b.failed,
                "pending": b.pending,
                "overdue_seconds": round(max((self._clock - request.scheduled_departure
                    for request in self._queues.get(sid, ()) if request.public_delta), default=0.0), 3),
            }
            for sid, b in self._buckets.items()
        }
