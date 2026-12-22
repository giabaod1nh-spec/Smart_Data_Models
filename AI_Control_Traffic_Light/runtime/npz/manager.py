"""Synchronous decisions using one snapshot per node and the preceding actions."""
from collections import deque
from typing import Dict, List, Optional, Tuple

import numpy as np

from .action_executor import ActionExecutor
from .policy import load_policies
from .reward_calculator import RewardCalculator
from .state_builder import StateBuilder
from .topology import ACTION_NAMES, NEIGHBOR_GRAPH, display_node_id, neighbors_of


class AgentManager:
    def __init__(self, config):
        self.config = config
        self.node_ids = config.agent_nodes
        if set(self.node_ids) != set(NEIGHBOR_GRAPH):
            raise ValueError("NPZ agent IDs differ from the SUMO topology")
        self.state_builder = StateBuilder(config)
        self.reward_calc = RewardCalculator(config)
        self.action_exec = ActionExecutor(config)
        self.agents = {}
        self._last_status = {}
        self._global_metrics = {}
        self._decision_history = deque(maxlen=50)
        self._prev_actions = dict.fromkeys(self.node_ids, 0)

    def load_models(self, models_dir=None):
        self.agents = load_policies(models_dir or self.config.models_dir, self.config)

    def decision_step(self, backend, *, train=False, greedy=True):
        if train or not greedy:
            raise ValueError("Runtime only supports greedy inference")
        traci = backend._traci
        snapshots, masks = {}, {}
        for nid in self.node_ids:
            signal = backend.signals[nid]
            snapshots[nid] = dict(backend.get_snapshot_fresh(nid),
                                  phase_elapsed=signal.phase_elapsed_seconds(traci),
                                  simulation_time_sec=traci.simulation.getTime())
            masks[nid] = self.action_exec.action_mask(signal, traci)

        actions, local_rs = {}, {}
        for nid, snap in snapshots.items():
            messages = [
                self.state_builder.message_from_snapshot(other, snapshots[other], snapshots,
                                                         self._prev_actions[other], receiver_id=nid)
                for other in neighbors_of(nid)
            ]
            obs = self.state_builder.full_observation(nid, snap, messages)
            actions[nid] = self.agents[nid].act(obs, masks[nid])
            local_rs[nid] = self.reward_calc.local_reward(nid, snap, switched=self._prev_actions[nid] == 1)

        global_r, spill = self.reward_calc.global_reward(snapshots)
        for nid, action in actions.items():
            self._prev_actions[nid] = self.action_exec.apply(nid, action, backend.signals[nid], traci)
        self._update_status(snapshots, self._prev_actions, local_rs, global_r, spill,
                            masks=masks, record_history=True)

    def _decision_explanation(
        self,
        action: int,
        phase_elapsed: float,
        mask: Optional[np.ndarray],
        q_keep: float,
        q_switch: float,
    ) -> Tuple[str, bool]:
        if mask is not None:
            can_keep, can_switch = bool(mask[0]), bool(mask[1])
            if can_keep and not can_switch:
                if phase_elapsed < self.config.min_green_sec:
                    return (
                        f"Khóa giữ pha theo Action Mask (tuổi pha {phase_elapsed:.0f}s < {self.config.min_green_sec:.0f}s tối thiểu).",
                        True,
                    )
                return ("Đang trong pha vàng hoặc chờ chuyển pha → giữ pha.", True)
            if can_switch and not can_keep:
                return (
                    f"Bắt buộc chuyển pha theo Action Mask (đạt giới hạn xanh tối đa {self.config.max_green_sec:.0f}s).",
                    True,
                )
        dq = abs(q_switch - q_keep)
        if action == 1:
            return (f"DQN chọn Chuyển pha vì Q(Chuyển) cao hơn Q(Giữ) (+{dq:.2f}).", False)
        return (f"DQN chọn Giữ pha vì Q(Giữ) cao hơn Q(Chuyển) (+{dq:.2f}).", False)

    def _update_status(
        self,
        snapshots: Dict[str, dict],
        actions: Dict[str, int],
        local_rs: Dict[str, float],
        global_r: float,
        spill_pen: float,
        *,
        masks: Optional[Dict[str, np.ndarray]] = None,
        record_history: bool = False,
    ) -> None:
        for nid in self.node_ids:
            snap = snapshots.get(nid) or {}
            dirs = snap.get("directions") or {}
            total_q = sum(float((dirs.get(d) or {}).get("queue_length_vehicles") or 0) for d in dirs)
            total_w = sum(float((dirs.get(d) or {}).get("waiting_vehicle_count") or 0) for d in dirs)
            total_pcu = sum(float((dirs.get(d) or {}).get("stopped_pcu", (dirs.get(d) or {}).get("queue_length_vehicles", 0)) or 0) for d in dirs)
            speeds = [float((dirs.get(d) or {}).get("average_speed_kmh") or 0) for d in dirs if float((dirs.get(d) or {}).get("vehicle_count") or 0) > 0]
            densities = [float((dirs.get(d) or {}).get("estimated_density_veh_per_km") or 0) for d in dirs]
            avg_speed = round(sum(speeds) / len(speeds), 1) if speeds else round(self.config.max_speed_kmh, 1)
            avg_density = round(sum(densities) / len(densities), 1) if densities else 0.0
            phase_elapsed = round(float(snap.get("phase_elapsed") or 0.0), 1)
            act = actions.get(nid, 0)
            q_vals = getattr(self.agents[nid], "last_q_values", [0.0, 0.0])
            q_keep = round(float(q_vals[0]) if len(q_vals) > 0 else 0.0, 3)
            q_switch = round(float(q_vals[1]) if len(q_vals) > 1 else 0.0, 3)
            mask = masks.get(nid) if masks else None
            reason, forced = self._decision_explanation(act, phase_elapsed, mask, q_keep, q_switch)
            dir_summary = {
                d: {
                    "stopped_pcu": round(float((dd or {}).get("stopped_pcu", (dd or {}).get("queue_length_vehicles", 0)) or 0), 1),
                    "waiting": int(float((dd or {}).get("waiting_vehicle_count") or 0)),
                    "density_pcu_per_km": round(float((dd or {}).get("estimated_density_veh_per_km") or 0), 1),
                    "speed_kmh": round(float((dd or {}).get("average_speed_kmh") or 0), 1),
                }
                for d, dd in dirs.items()
            }
            self._last_status[nid] = {
                "id": nid,
                "display_id": display_node_id(nid),
                "node_label": f"{display_node_id(nid)} ({nid})",
                "phase": snap.get("phase"),
                "phase_elapsed": phase_elapsed,
                "min_green_sec": float(self.config.min_green_sec),
                "max_green_sec": float(self.config.max_green_sec),
                "action": ACTION_NAMES[act] if 0 <= act < len(ACTION_NAMES) else "UNKNOWN",
                "action_id": act,
                "queue": round(total_q, 1),
                "stopped_pcu": round(total_pcu, 1),
                "waiting": round(total_w, 1),
                "average_speed_kmh": avg_speed,
                "density_pcu_per_km": avg_density,
                "reward": round(local_rs.get(nid, 0.0), 3),
                "neighbors": neighbors_of(nid),
                "spillback_detected": bool(snap.get("spillback_detected")),
                "loss": None,
                "q_mean": float(np.mean(q_vals)),
                "q_max": float(np.max(q_vals)),
                "q_keep": q_keep,
                "q_switch": q_switch,
                "q_delta": round(q_switch - q_keep, 3),
                "decision_reason": reason,
                "decision_forced": forced,
                "directions": dir_summary,
                "epsilon": 0.0,
            }
            if record_history:
                self._decision_history.appendleft({
                    "simulation_time_sec": round(float(snap.get("simulation_time_sec") or 0.0), 1),
                    "id": nid,
                    "display_id": display_node_id(nid),
                    "action": ACTION_NAMES[act] if 0 <= act < len(ACTION_NAMES) else "UNKNOWN",
                    "action_id": act,
                    "phase": snap.get("phase"),
                    "phase_elapsed": phase_elapsed,
                    "reason": reason,
                    "forced": forced,
                    "stopped_pcu": round(total_pcu, 1),
                })
        count = max(len(self._last_status), 1)
        self._global_metrics = {
            "globalReward": round(global_r, 3),
            "spillbackPenalty": round(spill_pen, 3),
            "averageQueue": round(sum(s.get("queue", 0) for s in self._last_status.values()) / count, 2),
            "averageStoppedPcu": round(sum(s.get("stopped_pcu", 0) for s in self._last_status.values()) / count, 2),
            "averageWaitingVehicles": round(sum(s.get("waiting", 0) for s in self._last_status.values()) / count, 2),
            "averageSpeedKmh": round(sum(s.get("average_speed_kmh", 0) for s in self._last_status.values()) / count, 1),
            "averageDensityPcuPerKm": round(sum(s.get("density_pcu_per_km", 0) for s in self._last_status.values()) / count, 1),
        }

    def get_agent_status(self) -> List[dict]:
        return [self._last_status[nid] for nid in self.node_ids if nid in self._last_status]

    def get_decision_history(self) -> List[dict]:
        return list(self._decision_history)

    def get_global_metrics(self) -> dict:
        return dict(self._global_metrics)
