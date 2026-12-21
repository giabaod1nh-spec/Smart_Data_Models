"""Synchronized multi-agent decision loop supporting Independent, Cooperative, Centralized, and FedDQN."""
from __future__ import annotations

from collections import deque
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from AI_Control_Traffic_Light.agents.dqn_agent import DQNAgent
from AI_Control_Traffic_Light.communication.communication_bus import CommunicationBus
from AI_Control_Traffic_Light.config.settings import RLConfig
from AI_Control_Traffic_Light.environment.action_executor import ActionExecutor
from AI_Control_Traffic_Light.environment.reward_calculator import RewardCalculator
from AI_Control_Traffic_Light.environment.state_builder import StateBuilder
from AI_Control_Traffic_Light.environment.topology import (
    ACTION_NAMES,
    display_node_id,
    neighbors_of,
    resolve_node_id,
)
from AI_Control_Traffic_Light.federated.global_coordinator import GlobalCoordinator
from AI_Control_Traffic_Light.utils.path_setup import validate_sumo_controlled_nodes

log = logging.getLogger(__name__)


class AgentManager:
    """Orchestrates DQN agents across independent, cooperative, centralized, and federated modes."""

    def __init__(
        self,
        config: RLConfig,
        node_ids: Optional[List[str]] = None,
        *,
        cooperative: bool = False,
        trainable: bool = True,
        federated: bool = False,
        centralized: bool = False,
    ) -> None:
        if federated and centralized:
            raise ValueError("Cannot enable both federated and centralized modes simultaneously")
        self.config = config
        raw_nodes = list(node_ids or config.agent_nodes)
        self.node_ids = list(
            validate_sumo_controlled_nodes(resolve_node_id(node_id) for node_id in raw_nodes)
        )
        self.cooperative = bool(cooperative and config.use_neighbor_messages)
        self.federated = bool(federated)
        self.centralized = bool(centralized)
        self.bus = CommunicationBus()
        self.state_builder = StateBuilder(config)
        self.reward_calc = RewardCalculator(config)
        self.action_exec = ActionExecutor(config)

        if self.centralized:
            self._shared_agent = DQNAgent("central", config, trainable=trainable)
            self.agents: Dict[str, DQNAgent] = {nid: self._shared_agent for nid in self.node_ids}
        else:
            self._shared_agent = None
            self.agents = {
                nid: DQNAgent(nid, config, trainable=trainable) for nid in self.node_ids
            }

        self.coordinator: Optional[GlobalCoordinator] = None
        if self.federated:
            self.coordinator = GlobalCoordinator(config, self.node_ids)
            self.coordinator.distribute(self.agents, sync_target="hard", reset_optimizer=False)

        self._prev_obs: Dict[str, np.ndarray] = {}
        self._prev_actions: Dict[str, int] = {nid: 0 for nid in self.node_ids}
        self._last_status: Dict[str, dict] = {}
        self._global_metrics: dict = {}
        self._decision_history: deque = deque(maxlen=50)
        self._last_global_reward = 0.0
        self._last_local_rewards: Dict[str, float] = {}

    def reset_episode(self) -> None:
        self.bus.clear_messages()
        self.reward_calc.reset()
        self.action_exec._last_actions.clear()
        self._prev_obs.clear()
        self._prev_actions = {nid: 0 for nid in self.node_ids}
        self._last_status.clear()
        self._global_metrics = {}
        self._decision_history.clear()
        self._last_global_reward = 0.0
        self._last_local_rewards.clear()

    def set_epsilon_all(self, epsilon: float) -> None:
        seen = set()
        for agent in self.agents.values():
            if id(agent) not in seen:
                agent.set_epsilon(epsilon)
                seen.add(id(agent))

    def set_learning_rate_all(self, lr: float) -> None:
        seen = set()
        for agent in self.agents.values():
            if id(agent) not in seen:
                agent.set_learning_rate(lr)
                seen.add(id(agent))

    def federated_round(self, next_round_idx: int, total_rounds: int) -> dict:
        """Aggregate local q_nets into GlobalCoordinator and redistribute W_g."""
        if not self.federated or self.coordinator is None:
            raise RuntimeError("federated_round() requires federated=True")
        client_sds = {nid: agent.get_state_dict() for nid, agent in self.agents.items()}
        stats = {nid: agent.get_round_stats() for nid, agent in self.agents.items()}
        self.coordinator.aggregate(client_sds, agent_stats=stats)
        next_eps = self.coordinator.compute_epsilon(next_round_idx, total_rounds)
        self.coordinator.distribute(self.agents, epsilon=next_eps)
        summary = dict(self.coordinator.round_history[-1])
        summary["next_epsilon"] = next_eps
        return summary

    def load_models(self, models_dir: Optional[Any] = None, *, strict: bool = True) -> None:
        base = Path(models_dir) if models_dir else self.config.models_dir
        global_pt = base / "global_q_net.pt"
        global_meta = base / "global_q_net.meta.json"

        if self.centralized:
            central_pt = base / "agent_central.pt"
            if central_pt.is_file() and central_pt.with_suffix(".meta.json").is_file():
                self._shared_agent.load(central_pt)
                return
            if strict:
                raise FileNotFoundError(f"Missing centralized checkpoint {central_pt} in {base}")
            return

        if self.federated and self.coordinator is not None and global_pt.is_file() and global_meta.is_file():
            self.coordinator.load(base)

        missing = []
        for nid, agent in self.agents.items():
            path = base / f"agent_{nid}.pt"
            if path.is_file() and path.with_suffix(".meta.json").is_file():
                agent.load(path)
                log.info("Loaded model for agent %s from %s", nid, path)
            elif global_pt.is_file() and global_meta.is_file():
                agent.load(global_pt)
                log.info("Loaded global_q_net into agent %s from %s", nid, global_pt)
            else:
                missing.append(nid)
        if strict and missing:
            raise FileNotFoundError(
                f"Missing FedDQN checkpoints for agents {missing} in {base}. "
                "Train compatible models and set RL_MODELS_DIR to the resulting models directory."
            )

    def save_models(self, models_dir: Optional[Any] = None) -> None:
        base = Path(models_dir) if models_dir else self.config.models_dir
        if self.centralized and self._shared_agent is not None:
            self._shared_agent.save(base / "agent_central.pt")
            return
        for nid, agent in self.agents.items():
            agent.save(base / f"agent_{nid}.pt")
        if self.federated and self.coordinator is not None:
            self.coordinator.save(base)

    def update_targets(self) -> None:
        seen = set()
        for agent in self.agents.values():
            if id(agent) not in seen:
                agent.update_target()
                seen.add(id(agent))

    def decay_epsilon_all(self) -> None:
        seen = set()
        for agent in self.agents.values():
            if id(agent) not in seen:
                agent.decay_epsilon()
                seen.add(id(agent))

    def _collect_snapshots(self, backend) -> Dict[str, dict]:
        snaps: Dict[str, dict] = {}
        for nid in self.node_ids:
            try:
                snaps[nid] = backend.get_snapshot_fresh(nid)
                snaps[nid]["phase_elapsed"] = backend.signals[nid].phase_elapsed_seconds(backend._traci)
            except Exception as e:
                raise RuntimeError(f"Could not read SUMO snapshot for agent {nid}") from e
        return snaps

    def _build_observations(self, snapshots: Dict[str, dict]) -> Dict[str, np.ndarray]:
        observations: Dict[str, np.ndarray] = {}
        for nid in self.node_ids:
            snap = snapshots.get(nid) or {}
            msgs = self.bus.receive(nid) if self.cooperative else []
            observations[nid] = self.state_builder.full_observation(
                nid, snap, msgs, cooperative=self.cooperative
            )
        return observations

    def _publish_messages(self, snapshots: Dict[str, dict]) -> None:
        for nid in self.node_ids:
            snap = snapshots.get(nid)
            if not snap:
                continue
            for nb in neighbors_of(nid):
                msg = self.state_builder.message_from_snapshot(
                    nid, snap, snapshots, self._prev_actions.get(nid, 0), receiver_id=nb
                )
                self.bus.send(nid, nb, msg)

    def decision_step(
        self,
        backend,
        *,
        train: bool = False,
        greedy: bool = False,
        done: bool = False,
        truncated: bool = False,
    ) -> Tuple[Dict[str, dict], float, Dict[str, float], float]:
        """observe → (learn from prev transition) → communicate → decide → act."""
        traci = backend._traci
        snapshots = self._collect_snapshots(backend)
        throughput_delta = self.reward_calc.network_throughput_delta(backend)
        masks = {nid: self.action_exec.action_mask(backend.signals[nid], traci) for nid in self.node_ids}

        local_rs: Dict[str, float] = {}
        for nid in self.node_ids:
            snap = snapshots.get(nid) or {}
            local_rs[nid] = self.reward_calc.local_reward(
                nid, snap, switched=self._prev_actions.get(nid) == 1
            )

        global_r, spill_pen = self.reward_calc.global_reward(snapshots, throughput_delta)
        self._last_global_reward = global_r
        self._last_local_rewards = dict(local_rs)

        if self.cooperative:
            self._publish_messages(snapshots)

        observations = self._build_observations(snapshots)

        # Learn from transition (s_{t-1}, a_{t-1}) -> s_t (or measure eval TD-loss when train=False)
        if train:
            for nid in self.node_ids:
                prev = self._prev_obs.get(nid)
                if prev is not None:
                    combined = self.reward_calc.combined_reward(
                        local_rs[nid], global_r, cooperative=self.cooperative
                    )
                    self.agents[nid].remember(
                        prev,
                        self._prev_actions[nid],
                        combined,
                        observations[nid],
                        done and not truncated,
                        next_mask=masks[nid],
                    )
                    if not self.centralized:
                        self.agents[nid].replay()
            if self.centralized and self._shared_agent is not None:
                self._shared_agent.replay()
        else:
            for nid in self.node_ids:
                prev = self._prev_obs.get(nid)
                if prev is not None:
                    combined = self.reward_calc.combined_reward(
                        local_rs[nid], global_r, cooperative=self.cooperative
                    )
                    self.agents[nid].compute_td_loss(
                        prev,
                        self._prev_actions[nid],
                        combined,
                        observations[nid],
                        done and not truncated,
                        next_mask=masks[nid],
                    )

        if done or truncated:
            self._update_status(snapshots, self._prev_actions, local_rs, global_r, spill_pen, masks=masks, record_history=False)
            self.bus.clear_messages()
            self._prev_obs.clear()
            return snapshots, global_r, local_rs, throughput_delta

        # In federated mode, epsilon is controlled centrally by GlobalCoordinator
        auto_decay = not self.federated
        actions: Dict[str, int] = {}
        for nid in self.node_ids:
            actions[nid] = self.agents[nid].act(
                observations[nid],
                greedy=greedy or not train,
                mask=masks[nid],
                auto_decay=auto_decay,
            )

        for nid in self.node_ids:
            applied = self.action_exec.apply(
                nid,
                actions[nid],
                backend.signals[nid],
                traci,
                adaptive_mode=True,
            )
            self._prev_actions[nid] = applied

        for nid in self.node_ids:
            self._prev_obs[nid] = observations[nid]

        self.bus.clear_messages()
        self._update_status(snapshots, self._prev_actions, local_rs, global_r, spill_pen, masks=masks, record_history=True)
        return snapshots, global_r, local_rs, throughput_delta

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
                "loss": self.agents[nid].last_loss,
                "q_mean": self.agents[nid].last_q_mean,
                "q_max": self.agents[nid].last_q_max,
                "q_keep": q_keep,
                "q_switch": q_switch,
                "q_delta": round(q_switch - q_keep, 3),
                "decision_reason": reason,
                "decision_forced": forced,
                "directions": dir_summary,
                "epsilon": self.agents[nid].epsilon,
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
