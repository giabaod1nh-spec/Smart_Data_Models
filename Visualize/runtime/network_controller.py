"""NetworkRuntimeController — demand/overlays/emergency + context orchestration."""
from __future__ import annotations

import copy
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

import configuration.config as cfg
from context_engine.coordinator import NetworkContextCoordinator
from actuators.emergency import EmergencyActuator
from actuators.incident import IncidentActuator
from configuration.model_params import get_registry
from runtime.state import NetworkRuntimeState
from actuators.capacity import ScenarioCapacityActuator
from actuators.demand import ScenarioDemandActuator
from actuators.merge_assist import MergeAssist

log = logging.getLogger(__name__)


class NetworkRuntimeController:
    def __init__(self, publish_nodes: List[str], artifacts_run_dir: Optional[Path] = None,
                 *, catalog: Optional[Dict[str, Any]] = None, demand_seed=None, stochastic_demand=False):
        reg = get_registry()
        policy = reg.insertion_policy()
        seed = int(policy.get("demand_seed", 42) if demand_seed is None else demand_seed)
        self.demand = ScenarioDemandActuator(seed=seed, stochastic=stochastic_demand)
        self.merge_assist = MergeAssist()
        self.capacity = ScenarioCapacityActuator(catalog=catalog)
        self.emergency = EmergencyActuator()
        self.incident = IncidentActuator()
        self._condition_states = {}
        self._condition_events = []
        self._condition_failures = []
        self.condition_overrides = {}  # Internal smoke timings; no wire schema.
        # cfg derived TLS/approach maps from this catalog at import time.
        # Re-reading a mutable file here could give context a different map.
        selected_catalog = copy.deepcopy(catalog if catalog is not None else cfg._TOPOLOGY_CATALOG)
        self.coordinator = NetworkContextCoordinator(selected_catalog)
        self.state = NetworkRuntimeState()
        self.state.ensure_nodes(publish_nodes)
        for nid in publish_nodes:
            self.state.per_node_scenarios[nid] = "normal"
            self.state.per_node_demand_profiles[nid] = "normal"
        self.artifacts_run_dir = artifacts_run_dir
        self._event_path: Optional[Path] = None
        # Demand/actuator dt must advance every TraCI step — NOT only on
        # observation/context ticks (those can be 1s+ apart and used to
        # over-accrue then choke inserts).
        self._last_actuator_t: Optional[float] = None
        self.set_demand_profile("normal")

    def attach_run_dir(self, run_dir: Path) -> None:
        self.artifacts_run_dir = run_dir
        run_dir.mkdir(parents=True, exist_ok=True)
        self._event_path = run_dir / "runtime_events.jsonl"

    def _emit(self, event_type: str, payload: Dict[str, Any]) -> None:
        if not self._event_path:
            return
        rec = {"event_type": event_type, **payload}
        with self._event_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def set_demand_profile(
        self,
        profile_id: str,
        target_intersection: Optional[str] = None,
    ) -> Dict[str, Any]:
        info = self.demand.set_profile(profile_id, target_intersection=target_intersection)
        if target_intersection:
            self.state.per_node_demand_profiles[str(target_intersection)] = profile_id
        else:
            for nid in self.state.per_node_demand_profiles:
                self.state.per_node_demand_profiles[nid] = profile_id
        self.state.demand_profile_id = profile_id
        self._emit(
            "demand_profile",
            {
                "profile_id": profile_id,
                "target_intersection": target_intersection,
                **info,
            },
        )
        return info

    def set_control_mode(self, mode: str) -> None:
        if mode not in ("FIXED", "PREEMPTION_ENABLED", "MANUAL", "ADAPTIVE"):
            raise ValueError(
                "control_mode must be FIXED|PREEMPTION_ENABLED|MANUAL|ADAPTIVE"
            )
        self.state.control_mode = mode
        self._emit("control", {"control_mode": mode})

    def add_overlay(self, traci_module, **kwargs) -> Dict[str, Any]:
        inst = self.capacity.add_overlay(traci_module, **kwargs)
        if inst.overlay_type == "emergency":
            self.emergency.maybe_insert(
                traci_module,
                target_intersection=inst.intersection_id,
                sim_t=kwargs.get("sim_t", 0.0),
                force=True,
            )
        self.state.overlays = self.capacity.active_list()
        for o in self.state.overlays:
            if o["overlay_id"] == inst.overlay_id:
                o["created_at_s"] = inst.created_at_s
        self._emit(
            "overlay",
            {
                "action": "add",
                "overlay_id": inst.overlay_id,
                "type": inst.overlay_type,
                "state": inst.state.value,
                "segment_role": inst.segment_role,
                "target_edge": inst.target_edge,
            },
        )
        return {
            "overlay_id": inst.overlay_id,
            "type": inst.overlay_type,
            "state": inst.state.value,
            "segment_role": inst.segment_role,
            "target_edge": inst.target_edge,
        }

    def remove_overlay(self, traci_module, overlay_id: str) -> bool:
        ok = self.capacity.remove_overlay(traci_module, overlay_id)
        self.state.overlays = self.capacity.active_list()
        self._emit("overlay", {"action": "remove", "overlay_id": overlay_id, "ok": ok})
        return ok

    def apply_node_scenario(self, traci_module, node_id: str, scenario: str, sim_t: float, *, dashboard: bool = False) -> Dict[str, Any]:
        from runtime.scenario_runtime import apply_node_scenario

        return apply_node_scenario(self, traci_module, node_id, scenario, sim_t, dashboard=dashboard)

    def on_start(self, traci_module) -> None:
        try:
            traci_module.simulation.setScale(1.0)
        except Exception as e:
            log.warning("setScale(1.0) failed: %s", e)

    def pre_step_actuators(self, traci_module, sim_t: float) -> None:
        """Pre-simulationStep: insertion schedule, overlay expiry, emergency insert."""
        if self._last_actuator_t is None:
            dt = float(traci_module.simulation.getDeltaT()) if hasattr(traci_module.simulation, "getDeltaT") else cfg_dt_fallback()
        else:
            dt = max(0.0, float(sim_t) - float(self._last_actuator_t))
        if dt <= 0:
            dt = float(traci_module.simulation.getDeltaT()) if hasattr(traci_module.simulation, "getDeltaT") else cfg_dt_fallback()
        from runtime.scenario_runtime import tick_conditions
        try:
            tick_conditions(self,traci_module,sim_t)
        except Exception as error:
            self._condition_failures.append(dict(time_s=sim_t,message=str(error)))
            self.clear_conditions(traci_module)
            raise
        self.demand._temporary_restrictions = {z["lane"] for z in self.capacity.workzones.values() if z["closed"]}
        self.demand.tick(traci_module, dt)
        self._last_actuator_t = float(sim_t)
        self.incident.tick(traci_module)
        self.capacity.tick_expiry(traci_module, sim_t)
        self.emergency.tick(traci_module, sim_t)
        try:
            self.merge_assist.tick(traci_module, sim_t, suspended=bool(
                self.capacity.workzones or self.incident.active_by_node or self.capacity.active_list()))
        except Exception:
            log.exception("Local merge assistance disabled at 411924053")
            self.merge_assist.failed = True
        for ov in self.capacity.active_list():
            if ov["type"] == "emergency":
                self.emergency.maybe_insert(
                    traci_module, target_intersection=ov["intersection_id"], sim_t=sim_t
                )
        self.state.overlays = self.capacity.active_list()
        self.state.source_stats = self.demand.source_stats()
        self.state.insertion_stats = dict(self.demand.stats)

    def post_step_conditions(self,t,sim_t):
        try:
            self.capacity.tick_weather(t,sim_t)
        except Exception as error:
            self._condition_failures.append(dict(time_s=sim_t,message=str(error)))
            self.clear_conditions(t)
            raise

    def clear_conditions(self,t):
        from runtime.scenario_runtime import clear_node_scenario_effects
        for node in list(self.state.nodes):clear_node_scenario_effects(self,t,node)
        self.demand._temporary_restrictions = set()

    def context_tick(
        self,
        traci_module,
        sim_t: float,
        snapshots: Dict[str, dict],
        signals: Dict[str, Any],
    ) -> None:
        """Post-observation: derive local + network context from fresh snapshots."""
        overlays = self.capacity.active_list()
        for o in overlays:
            inst = self.capacity.overlays.get(o["overlay_id"])
            if inst:
                o["created_at_s"] = inst.created_at_s
                o["state"] = inst.state.value
        preempt = {
            nid: bool(getattr(sig, "preemption_active", False)) for nid, sig in signals.items()
        }
        self.coordinator.update_from_snapshots(
            self.state, snapshots, overlays, sim_t, preemption_by_node=preempt
        )
        self.state.overlays = overlays
        self._emit(
            "context_tick",
            {
                "sim_t": sim_t,
                "network_summary": dict(self.state.network_summary),
                "probable_cause_count": sum(
                    len(n.probable_causes) for n in self.state.nodes.values()
                ),
            },
        )

    def tick(
        self,
        traci_module,
        sim_t: float,
        snapshots: Dict[str, dict],
        signals: Dict[str, Any],
    ) -> None:
        """Compat: actuators + context (prefer split pre_step / context_tick)."""
        self.pre_step_actuators(traci_module, sim_t)
        if snapshots:
            self.context_tick(traci_module, sim_t, snapshots, signals)

    def network_state(self) -> Dict[str, Any]:
        return self.state.to_dict()


def cfg_dt_fallback() -> float:
    try:
        import configuration.config as cfg

        return float(cfg.SUMO_STEP_LENGTH)
    except Exception:
        return 0.01
