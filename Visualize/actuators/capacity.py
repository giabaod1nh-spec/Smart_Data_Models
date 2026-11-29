"""ScenarioCapacityActuator — scoped lane/edge overlays with ResourceStateRegistry."""
from __future__ import annotations

import copy
import logging
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

import configuration.config as cfg
from configuration.model_params import get_registry
from actuators.resource_state import ResourcePatch, ResourceStateRegistry
from actuators.event_markers import EventMarkers

log = logging.getLogger(__name__)

class OverlayLifecycle(str, Enum):
    CREATED = "CREATED"
    ACTIVE = "ACTIVE"
    EXPIRED = "EXPIRED"
    REMOVED = "REMOVED"


@dataclass
class OverlayInstance:
    overlay_id: str
    overlay_type: str
    intersection_id: str
    direction: Optional[str] = None
    segment_role: str = "incoming_approach"
    target_edge: Optional[str] = None
    target_lanes: List[str] = field(default_factory=list)
    corridor_edges: List[str] = field(default_factory=list)
    state: OverlayLifecycle = OverlayLifecycle.CREATED
    created_at_s: float = 0.0
    expires_at_s: Optional[float] = None
    priority: int = 50


def _load_catalog() -> Dict[str, Any]:
    # Use the same import-time catalog as cfg's TLS and approach maps.
    return copy.deepcopy(cfg._TOPOLOGY_CATALOG)


class ScenarioCapacityActuator:
    def __init__(self, catalog: Optional[Dict[str, Any]] = None) -> None:
        self.registry = ResourceStateRegistry()
        self.overlays: Dict[str, OverlayInstance] = {}
        self.weather_scopes = {}
        self.weather_originals = {}
        self._weather_next_scan = 0.0
        self.workzones = {}
        self.workzone_markers = EventMarkers("construction")
        self._rain_modifiers = None
        self._catalog = copy.deepcopy(catalog) if catalog is not None else _load_catalog()

    def _edge_from_catalog(
        self, intersection_id: str, direction: str, segment_role: str
    ) -> Optional[str]:
        links = self._catalog.get("inter_node_links") or {}
        if isinstance(links, list):
            links = {l.get("id", i): l for i, l in enumerate(links)}
        if segment_role == "incoming_approach":
            for link in links.values():
                if link.get("to_node") == intersection_id and link.get("to_approach") == direction:
                    return link.get("edge")
            tls = cfg.NODE_TO_TLS[intersection_id]
            return (cfg.sensing_edge_for_direction(tls, direction)
                    if direction in cfg.APPROACH_EDGES[tls] else None)
        # Through exit for the named incoming approach, from actual SUMO connections.
        tls = cfg.NODE_TO_TLS[intersection_id]
        rows = (self._catalog.get("movements_by_approach") or {}).get(tls, {}).get(direction, [])
        straight = [row["to"] for row in rows if row["movement"] == "straight"]
        return straight[0] if straight else None

    def _resolve_lanes(
        self,
        *,
        overlay_type: str,
        intersection_id: str,
        direction: Optional[str],
        segment_role: str,
        target_edge: Optional[str],
        target_lanes: Optional[List[str]],
    ) -> Tuple[Optional[str], List[str], List[str]]:
        """Return (edge, lanes, corridor_edges)."""
        if target_lanes:
            edge = target_edge or target_lanes[0].rsplit("_", 1)[0]
            return edge, list(target_lanes), []
        if target_edge:
            lanes = cfg.edge_lane_ids(target_edge)
            return target_edge, lanes, []

        if overlay_type == "heavy_rain":
            tls = cfg.NODE_TO_TLS[intersection_id]
            edges: List[str] = []
            lanes = []
            for direction in cfg.directions_for_node(intersection_id):
                for edge in cfg.SENSING_EDGES[tls][direction]:
                    edges.append(edge)
                    lanes.extend(cfg.edge_lane_ids(edge))
            return None, lanes, edges

        if not direction:
            direction = cfg.incident_approach_direction(intersection_id)
        edge = self._edge_from_catalog(intersection_id, direction, segment_role)
        if not edge:
            tls = cfg.NODE_TO_TLS[intersection_id]
            edge = (cfg.sensing_edge_for_direction(tls, direction)
                    if direction in cfg.APPROACH_EDGES[tls] else None)
        lanes = cfg.edge_lane_ids(edge) if edge else []
        return edge, lanes, []

    def add_overlay(
        self,
        traci_module,
        *,
        overlay_type: str,
        intersection_id: str,
        direction: Optional[str] = None,
        segment_role: Optional[str] = None,
        target_edge: Optional[str] = None,
        target_lanes: Optional[List[str]] = None,
        duration_s: Optional[float] = None,
        sim_t: float = 0.0,
        overlay_id: Optional[str] = None,
    ) -> OverlayInstance:
        types = get_registry().local_overlay_types()
        if overlay_type not in types:
            raise ValueError(f"Unknown overlay type {overlay_type}")
        meta = types[overlay_type]
        role = segment_role or meta.get("default_segment_role") or "incoming_approach"
        if overlay_type not in ("heavy_rain", "emergency") and role not in (
            "incoming_approach",
            "downstream_exit",
        ):
            raise ValueError("segment_role required: incoming_approach|downstream_exit")

        edge, lanes, corridor = self._resolve_lanes(
            overlay_type=overlay_type,
            intersection_id=intersection_id,
            direction=direction,
            segment_role=role,
            target_edge=target_edge,
            target_lanes=target_lanes,
        )
        oid = overlay_id or f"{overlay_type}:{intersection_id}:{direction or 'X'}:{uuid.uuid4().hex[:8]}"
        inst = OverlayInstance(
            overlay_id=oid,
            overlay_type=overlay_type,
            intersection_id=intersection_id,
            direction=direction,
            segment_role=role,
            target_edge=edge,
            target_lanes=lanes,
            corridor_edges=corridor,
            state=OverlayLifecycle.CREATED,
            created_at_s=sim_t,
            expires_at_s=(sim_t + duration_s) if duration_s else None,
            priority=int(meta.get("priority", 50)),
        )
        for lid in lanes:
            self.registry.capture_lane(traci_module, lid)

        if overlay_type in ("accident", "blocked_intersection"):
            for i, lid in enumerate(lanes):
                if i == 0 and meta.get("lane0_disallow", True):
                    self.registry.add_patch(
                        lid,
                        ResourcePatch(oid, overlay_type, inst.priority, allowed=[], max_speed=None),
                    )
                else:
                    spd = float(meta.get("other_lanes_speed_mps", 2.0))
                    self.registry.add_patch(
                        lid,
                        ResourcePatch(oid, overlay_type, inst.priority, allowed=None, max_speed=spd),
                    )
        elif overlay_type == "downstream_restriction":
            factor = float(meta.get("speed_factor", 0.15))
            for i, lid in enumerate(lanes):
                base = self.registry._resources[lid].original_max_speed
                if i == 0 and meta.get("lane0_disallow", True):
                    self.registry.add_patch(
                        lid,
                        ResourcePatch(oid, overlay_type, inst.priority, allowed=[], max_speed=None),
                    )
                else:
                    self.registry.add_patch(
                        lid,
                        ResourcePatch(
                            oid,
                            overlay_type,
                            inst.priority,
                            allowed=None,
                            max_speed=max(0.5, base * factor),
                        ),
                    )
        elif overlay_type == "heavy_rain":
            factor = float(meta.get("edge_speed_factor", 0.65))
            for lid in lanes:
                base = self.registry._resources[lid].original_max_speed
                self.registry.add_patch(
                    lid,
                    ResourcePatch(
                        oid,
                        overlay_type,
                        inst.priority,
                        allowed=None,
                        max_speed=max(1.0, base * factor),
                    ),
                )
        # emergency: no lane patch — insert handled by EmergencyActuator

        if lanes:
            self.registry.apply_effective(traci_module, lanes)
        inst.state = OverlayLifecycle.ACTIVE
        self.overlays[oid] = inst
        log.info(
            "Overlay ACTIVE %s type=%s node=%s role=%s edge=%s lanes=%s",
            oid,
            overlay_type,
            intersection_id,
            role,
            edge,
            lanes,
        )
        return inst

    def remove_overlay(self, traci_module, overlay_id: str) -> bool:
        inst = self.overlays.get(overlay_id)
        if not inst or inst.state == OverlayLifecycle.REMOVED:
            return False
        touched = self.registry.remove_overlay(overlay_id)
        self.registry.apply_effective(traci_module, touched or inst.target_lanes)
        inst.state = OverlayLifecycle.REMOVED
        log.info("Overlay REMOVED %s", overlay_id)
        return True

    def remove_overlays_for_intersection(self, traci_module, intersection_id: str) -> List[str]:
        """Remove all active overlays scoped to intersection_id; restore lane speeds."""
        removed: List[str] = []
        for oid, inst in list(self.overlays.items()):
            if inst.state != OverlayLifecycle.ACTIVE:
                continue
            if inst.intersection_id != intersection_id:
                continue
            if self.remove_overlay(traci_module, oid):
                removed.append(oid)
        return removed

    def tick_expiry(self, traci_module, sim_t: float) -> List[str]:
        expired = []
        for oid, inst in list(self.overlays.items()):
            if inst.state != OverlayLifecycle.ACTIVE:
                continue
            if inst.expires_at_s is not None and sim_t >= inst.expires_at_s:
                inst.state = OverlayLifecycle.EXPIRED
                self.remove_overlay(traci_module, oid)
                expired.append(oid)
        return expired

    def active_list(self) -> List[Dict[str, Any]]:
        return [
            {
                "overlay_id": o.overlay_id,
                "type": o.overlay_type,
                "intersection_id": o.intersection_id,
                "direction": o.direction,
                "segment_role": o.segment_role,
                "target_edge": o.target_edge,
                "state": o.state.value,
                "expires_at_s": o.expires_at_s,
            }
            for o in self.overlays.values()
            if o.state == OverlayLifecycle.ACTIVE
        ]

    def set_rain(self, traci_module, node, enabled, sim_t=0):
        if enabled:
            self._rain_modifiers = get_registry().traffic_conditions()["rain"]["modifiers"]
            edges = {edge for direction in cfg.directions_for_node(node)
                     for edge in cfg.SENSING_EDGES[cfg.NODE_TO_TLS[node]][direction]}
            edges.update(s["source_edge"] for s in get_registry().boundary_sources().values()
                         if s["demand_scope_node"] == node)
            self.weather_scopes[node] = edges
        else:
            self.weather_scopes.pop(node, None)
        self.tick_weather(traci_module, sim_t, force=True)

    def tick_weather(self, t, sim_t, force=False):
        if not self.weather_scopes and not self.weather_originals:
            return
        scan = force or sim_t >= self._weather_next_scan
        if scan:
            ids = set(t.vehicle.getIDList())
            self._weather_next_scan = sim_t + .5
        else:
            ids = set(t.simulation.getDepartedIDList())
        edges = set().union(*self.weather_scopes.values()) if self.weather_scopes else set()
        modifiers = self._rain_modifiers
        for vid in ids:
            affected = t.vehicle.getRoadID(vid) in edges
            original = self.weather_originals.get(vid)
            if affected and original is None:
                original = {key: float(getattr(t.vehicle, "get"+key)(vid)) for key in modifiers}
                if (original["Decel"]*modifiers["Decel"] > t.vehicle.getEmergencyDecel(vid)
                        or original["Tau"]*modifiers["Tau"] < t.vehicle.getActionStepLength(vid)):
                    raise ValueError("rain parameters incompatible with effective emergencyDecel/actionStepLength")
                self.weather_originals[vid] = original
                try:
                    if hasattr(t,"preserve_vehicle_type_identity"):
                        t.preserve_vehicle_type_identity(vid)
                    for key, value in original.items():
                        getattr(t.vehicle, "set"+key)(vid, value*modifiers[key])
                except Exception:
                    for key,value in original.items():getattr(t.vehicle,"set"+key)(vid,value)
                    self.weather_originals.pop(vid,None)
                    raise
            elif not affected and original is not None:
                for key,value in original.items():getattr(t.vehicle,"set"+key)(vid,value)
                self.weather_originals.pop(vid)
        if scan:
            for vid in set(self.weather_originals)-ids:self.weather_originals.pop(vid)

    def start_workzone(self, t, node, lane, conf):
        if node in self.workzones:return self.workzones[node]
        edge = lane.rsplit("_",1)[0]
        siblings = [f"{edge}_{i}" for i in range(t.edge.getLaneNumber(edge)) if f"{edge}_{i}" != lane]
        if not siblings:raise ValueError("work zone requires a remaining usable lane")
        def permits(lid,kind):
            allow,deny=t.lane.getAllowed(lid),t.lane.getDisallowed(lid)
            return (not allow or kind in allow or "all" in allow) and kind not in deny and "all" not in deny
        for kind in ("motorcycle","passenger","bus","truck"):
            if permits(lane,kind) and not any(permits(lid,kind) for lid in siblings):
                raise ValueError(f"work zone removes all {kind} access on {edge}")
        from configuration.network_topology import CONNECTIONS
        upstream = sorted({c["from"] for c in CONNECTIONS if c["to"]==edge and not c["from"].startswith(":")})
        lanes=[f"{e}_{i}" for e in [edge]+upstream for i in range(t.edge.getLaneNumber(e))]
        oid=f"construction:{node}"
        for lid in lanes:self.registry.capture_lane(t,lid)
        self.workzones[node]=dict(lane=lane,edge=edge,lanes=lanes,overlay_id=oid,closed=False)
        for lid in lanes:
            factor=conf["work_speed_factor"] if lid.rsplit("_",1)[0]==edge else conf["upstream_speed_factor"]
            base=self.registry._resources[lid].original_max_speed
            self.registry.add_patch(lid,ResourcePatch(oid,"construction",50,max_speed=base*factor))
        self.registry.apply_effective(t,lanes)
        self.workzone_markers.show(t, node, lane)
        return self.workzones[node]

    def close_workzone_when_empty(self,t,node):
        zone=self.workzones[node]
        if zone["closed"]:return True
        if t.lane.getLastStepVehicleIDs(zone["lane"]):return False
        self.registry.add_patch(zone["lane"],ResourcePatch(zone["overlay_id"],"construction",50,
            allowed=[],max_speed=self.registry.compose(zone["lane"])[1]))
        self.registry.apply_effective(t,[zone["lane"]])
        for lid in zone["lanes"]:
            for vid in t.lane.getLastStepVehicleIDs(lid):t.vehicle.updateBestLanes(vid)
        zone["closed"]=True
        return True

    def clear_workzone(self,t,node):
        self.workzone_markers.clear(t, node)
        zone=self.workzones.get(node)
        if not zone:return
        touched=self.registry.remove_overlay(zone["overlay_id"])
        self.registry.apply_effective(t,touched)
        for lid in touched:
            for vid in t.lane.getLastStepVehicleIDs(lid):t.vehicle.updateBestLanes(vid)
        self.workzones.pop(node)
