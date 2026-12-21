"""Single-SUMO environment for training and paired-seed baseline evaluation."""
import math
import logging
import os
from AI_Control_Traffic_Light.agents.agent_manager import AgentManager
from AI_Control_Traffic_Light.environment.action_executor import ActionExecutor
from AI_Control_Traffic_Light.environment.baselines import configure_actuated, max_pressure_action
from AI_Control_Traffic_Light.utils.path_setup import ensure_paths

log = logging.getLogger(__name__)
MODES = ("fixed", "actuated", "max_pressure", "independent", "cooperative", "centralized", "federated")
RL_MODES = ("independent", "cooperative", "centralized", "federated")


class TrafficEnvironment:
    def __init__(self, config, *, mode="federated", use_gui=False,
                 max_sim_time_sec=None, warmup_seconds=None):
        os.environ.setdefault("SUMO_STEP_LENGTH", str(config.sumo_step_length))
        ensure_paths()
        if mode not in MODES:
            raise ValueError(f"Unknown control mode {mode}")
        self.config, self.mode = config, mode
        self.manager = AgentManager(
            config,
            config.agent_nodes,
            cooperative=mode == "cooperative" or (mode == "federated" and config.use_neighbor_messages),
            trainable=mode in RL_MODES,
            federated=mode == "federated",
            centralized=mode == "centralized",
        )
        self.node_ids = list(self.manager.node_ids)
        self.action_exec = ActionExecutor(config)
        self.backend = None
        self.use_gui = use_gui
        self.max_sim_time_sec = config.episode_seconds if max_sim_time_sec is None else max_sim_time_sec
        self.warmup_seconds = config.warmup_seconds if warmup_seconds is None else warmup_seconds

    def reset(self, scenario="normal", *, seed=None, demand_scale=1.0):
        ensure_paths()
        import configuration.config as cfg
        from simulation.backend import SumoBackend
        self._episode_end_sec = float(self.max_sim_time_sec)
        if not math.isfinite(self._episode_end_sec) or not cfg.SIM_BEGIN_SEC <= self.warmup_seconds < self._episode_end_sec <= cfg.SIM_END_SEC:
            raise ValueError("Require 0 <= warmup_seconds < episode_seconds <= SIM_END_SEC")
        self.close()
        seed = self.config.seed if seed is None else int(seed)
        self.backend = SumoBackend(use_gui=self.use_gui, publish_nodes=self.node_ids,
                                  seed=seed, demand_seed=seed, stochastic_demand=True, trip_metrics=True,
                                  behavior_experiment={"step_length": self.config.sumo_step_length})
        self.backend.start()
        step_length = float(self.backend._traci.simulation.getDeltaT())
        self.steps_per_decision = max(1, math.ceil(self.config.decision_interval_sec / step_length))
        # Identical fixed-policy warm-up for all modes; disturbances start afterwards.
        while self.backend.simulation_time_sec < self.warmup_seconds - 1e-8:
            self.backend.step()
        self.backend.runtime.demand.intensity = demand_scale
        self._apply_scenario(scenario)
        if self.mode in (*RL_MODES, "max_pressure"):
            self.action_exec.enter_adaptive_mode(self.backend.signals, self.backend._traci)
        elif self.mode == "actuated":
            configure_actuated(self.backend, self.config)
        self.manager.reset_episode()
        # Exclude warm-up arrivals from measured throughput.
        self.manager.reward_calc.network_throughput_delta(self.backend)

    def _apply_scenario(self, scenario):
        import configuration.config as cfg
        canonical = cfg.normalize_scenario_id(scenario)
        profile = cfg.normalize_demand_profile_id(canonical)
        if profile in ("normal", "peak", "oversaturated"):
            self.backend.set_demand_profile(profile)
        elif canonical == "rain":
            for nid in self.node_ids:
                self.backend.set_scenario(scenario, target_intersection=nid)
        else:
            # Single-node disturbance (incident/construction) per Visualize scenario_runtime contract
            target = "M" if "M" in self.node_ids else self.node_ids[0]
            self.backend.set_scenario(scenario, target_intersection=target)

    def _observe_baseline(self):
        snaps = self.manager._collect_snapshots(self.backend)
        tp = self.manager.reward_calc.network_throughput_delta(self.backend)
        global_r, _ = self.manager.reward_calc.global_reward(snaps, tp)
        return snaps, global_r, {}, tp

    def step_once(self, *, train=False):
        if self.mode in RL_MODES:
            self._last_step = self.manager.decision_step(self.backend, train=train, greedy=not train)
        else:
            self._last_step = self._observe_baseline()
            if self.mode == "max_pressure":
                actions = {n: max_pressure_action(self.backend, n) for n in self.node_ids}
                for n, action in actions.items():
                    self.action_exec.apply(n, action, self.backend.signals[n], self.backend._traci)
        self._terminated = False
        for _ in range(self.steps_per_decision):
            running = self.backend.step()
            if not running:
                self._terminated = self.backend.simulation_time_sec < self._episode_end_sec - 1e-6
                return False
            if self.backend.simulation_time_sec >= self._episode_end_sec - 1e-6:
                return False
        return True

    def run_episode(self, episode, scenario, *, train=True, seed=None, demand_scale=1.0):
        from AI_Control_Traffic_Light.utils.metrics import MetricsCollector, save_episode_metrics
        self.reset(scenario, seed=self.config.seed + episode if seed is None else seed, demand_scale=demand_scale)
        collector = MetricsCollector()
        collector.begin_backend(self.backend)
        learning = train and self.mode in RL_MODES
        while True:
            running = self.step_once(train=learning)
            collector.record_step(*self._last_step)
            collector.record_backend(self.backend, self.manager, self.config.decision_interval_sec)
            if not running:
                final = (self.manager.decision_step(self.backend, train=learning,
                         done=self._terminated, truncated=not self._terminated)
                         if self.mode in RL_MODES else self._observe_baseline())
                collector.record_step(*final)
                collector.record_backend(self.backend, self.manager, self.config.decision_interval_sec)
                break
        metrics = collector.finalize(episode)
        save_episode_metrics(metrics, self.config.models_dir / "logs")
        return metrics

    def close(self):
        if self.backend is not None:
            try:
                self.backend.stop()
            finally:
                self.backend = None
