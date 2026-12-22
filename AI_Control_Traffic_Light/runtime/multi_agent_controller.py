"""Runtime inference controller for ADAPTIVE mode in live simulation."""
from __future__ import annotations

import logging

from .npz.manager import AgentManager
from .npz.settings import RLConfig

log = logging.getLogger(__name__)
_controller = None


class MultiAgentController:
    def __init__(self, config=None):
        self.config = config or RLConfig()
        self.manager = AgentManager(self.config)
        self._backend = None

    @property
    def action_exec(self):
        return self.manager.action_exec

    @property
    def enabled(self):
        return self._backend is not None

    def enable(self, backend):
        # Stage the complete policy set before touching any signals.
        candidate = AgentManager(self.config)
        candidate.load_models()
        if set(backend.signals) != set(candidate.node_ids):
            raise ValueError("ADAPTIVE requires signals A, B, C, D and M")
        prior = [(s, s.manual_mode, s.preemption_enabled, s.preemption_active)
                 for s in backend.signals.values()]
        try:
            candidate.action_exec.enter_adaptive_mode(backend.signals, backend._traci)
        except Exception:
            for signal, manual, enabled, active in prior:
                if signal.manual_mode != manual:
                    signal.set_manual_mode(backend._traci, manual)
                signal.preemption_enabled = enabled
                signal.preemption_active = active
            raise
        self.manager = candidate
        self._backend = backend
        self._last_decision_t = backend.simulation_time_sec

    def disable(self, backend):
        self._backend = None
        self.action_exec.exit_adaptive_mode(backend.signals, backend._traci)

    def maybe_tick(self, backend):
        if backend is None or backend is not self._backend:
            return
        now = backend.simulation_time_sec
        if now - self._last_decision_t + 1e-8 < self.config.decision_interval_sec:
            return
        self._last_decision_t = now
        try:
            self.manager.decision_step(backend, train=False, greedy=True)
        except Exception:
            log.exception("DQN decision failed, reverting to FIXED")
            backend.set_control_mode("FIXED")

    def get_agent_status(self):
        return self.manager.get_agent_status()

    def get_decision_history(self):
        return self.manager.get_decision_history()

    def get_global_metrics(self):
        return self.manager.get_global_metrics()


def get_multi_agent_controller():
    global _controller
    if _controller is None:
        _controller = MultiAgentController()
    return _controller
