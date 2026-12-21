"""Episode metrics logging for training and evaluation."""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Dict, List


@dataclass
class EpisodeMetrics:
    episode: int = 0
    global_reward: float = 0.0
    cumulative_reward: float = 0.0
    local_rewards: Dict[str, float] = field(default_factory=dict)
    avg_waiting: float = 0.0
    avg_queue: float = 0.0
    throughput: float = 0.0
    spillback_events: int = 0
    steps: int = 0
    total_waiting_vehicle_seconds: float = 0.0
    avg_completed_travel_time_sec: float = 0.0
    completed_trips_measured: int = 0
    demand_pending: int = 0
    sumo_pending: int = 0
    overdue_demand_seconds: float = 0.0
    avg_loss: float = 0.0
    avg_q_mean: float = 0.0
    agent_diagnostics: dict = field(default_factory=dict)
    queue_distribution_pcu: dict = field(default_factory=dict)
    backlog_samples: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


class MetricsCollector:
    def __init__(self) -> None:
        self.waiting_samples: List[float] = []
        self.queue_samples: List[float] = []
        self.spillback_events = 0
        self.throughput = 0.0
        self.global_reward = 0.0
        self.cumulative_reward = 0.0
        self.local_rewards: Dict[str, float] = {}
        self.steps = 0
        self.backend_metrics = {}
        self.pcu_samples = []
        self.backlog_samples = []
        self.diagnostic_samples = {}

    def begin_backend(self, backend):
        self._waiting_base = backend.trips.total_waiting_seconds
        self._travel_base = backend.trips.completed_travel_seconds
        self._trips_base = backend.trips.completed_trips_with_time

    def record_backend(self, backend, manager, interval):
        import numpy as np
        trips = backend.trips.completed_trips_with_time - self._trips_base
        pending = int(backend.runtime.demand.stats["pending_total"])
        overdue = sum(s["overdue_seconds"] for s in backend.runtime.demand.source_stats().values())
        sumo_pending = len(backend._traci.simulation.getPendingVehicles())
        self.backlog_samples.append({"time": backend.simulation_time_sec, "python_pending": pending,
                                     "sumo_pending": sumo_pending, "overdue_seconds": overdue})
        diagnostics = {}
        for node, agent in manager.agents.items():
            values = {"loss": agent.last_loss, "q_mean": agent.last_q_mean, "q_max": agent.last_q_max}
            samples = self.diagnostic_samples.setdefault(node, {k: [] for k in values})
            for key, value in values.items():
                if value is not None:
                    samples[key].append(value)
            diagnostics[node] = {k: float(np.mean(v)) if v else None for k, v in samples.items()}
            diagnostics[node].update(epsilon=agent.epsilon, updates=agent.update_count, decisions=agent.decision_steps)
        all_losses = [d["loss"] for d in diagnostics.values() if d.get("loss") is not None]
        all_q = [d["q_mean"] for d in diagnostics.values() if d.get("q_mean") is not None]
        self.backend_metrics = dict(total_waiting_vehicle_seconds=backend.trips.total_waiting_seconds-self._waiting_base,
            avg_completed_travel_time_sec=(backend.trips.completed_travel_seconds-self._travel_base)/max(1,trips),
            completed_trips_measured=trips, demand_pending=pending, sumo_pending=sumo_pending,
            overdue_demand_seconds=overdue,
            avg_loss=float(np.mean(all_losses)) if all_losses else 0.0,
            avg_q_mean=float(np.mean(all_q)) if all_q else 0.0,
            agent_diagnostics=diagnostics)

    def reset(self) -> None:
        self.waiting_samples.clear()
        self.queue_samples.clear()
        self.spillback_events = 0
        self.throughput = 0.0
        self.global_reward = 0.0
        self.cumulative_reward = 0.0
        self.local_rewards = {}
        self.steps = 0

    def record_step(
        self,
        snapshots: Dict[str, dict],
        global_r: float,
        local_rs: Dict[str, float],
        throughput_delta: float,
    ) -> None:
        self.steps += 1
        self.global_reward += global_r
        for nid, lr in local_rs.items():
            self.local_rewards[nid] = self.local_rewards.get(nid, 0.0) + lr
        self.throughput += throughput_delta
        for snap in snapshots.values():
            dirs = snap.get("directions") or {}
            for d in dirs.values():
                self.waiting_samples.append(float(d.get("waiting_vehicle_count") or 0))
                self.queue_samples.append(float(d.get("queue_length_vehicles") or 0))
                pcu = float(d.get("stopped_pcu", d.get("queue_length_vehicles", 0)) or 0)
                self.pcu_samples.append(pcu)
                self.cumulative_reward -= pcu
            if snap.get("spillback_detected"):
                self.spillback_events += 1

    def finalize(self, episode: int) -> EpisodeMetrics:
        import numpy as np
        n_w = len(self.waiting_samples) or 1
        n_q = len(self.queue_samples) or 1
        return EpisodeMetrics(
            episode=episode,
            global_reward=self.global_reward,
            cumulative_reward=self.cumulative_reward,
            local_rewards=dict(self.local_rewards),
            avg_waiting=sum(self.waiting_samples) / n_w,
            avg_queue=sum(self.queue_samples) / n_q,
            throughput=self.throughput,
            spillback_events=self.spillback_events,
            steps=self.steps,
            queue_distribution_pcu={str(p): float(np.percentile(self.pcu_samples, p)) for p in (50, 90, 99, 100)} if self.pcu_samples else {},
            backlog_samples=self.backlog_samples,
            **self.backend_metrics,
        )


def save_episode_metrics(metrics: EpisodeMetrics, log_dir: Path) -> Path:
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / f"episode_{metrics.episode:04d}.json"
    path.write_text(json.dumps(metrics.to_dict(), indent=2), encoding="utf-8")
    return path
