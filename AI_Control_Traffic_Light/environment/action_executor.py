"""Two green-axis actions with min/max green masks and yellow-safe switching."""
import numpy as np
from AI_Control_Traffic_Light.config.settings import RLConfig
from AI_Control_Traffic_Light.environment.topology import ACTION_NAMES

KEEP, SWITCH = 0, 1

class ActionExecutor:
    def __init__(self, config=None):
        self.config = config or RLConfig()
        self._last_actions = {}

    def last_action(self, node_id):
        return self._last_actions.get(node_id, KEEP)

    def action_name(self, action):
        return ACTION_NAMES[action]

    def valid_actions(self, sc, traci_module, elapsed=None):
        if "GREEN" not in sc.current_phase_name(traci_module) or sc.transition_pending:
            return {KEEP}
        elapsed = sc.phase_elapsed_seconds(traci_module) if elapsed is None else elapsed
        if elapsed < self.config.min_green_sec:
            return {KEEP}
        if elapsed >= self.config.max_green_sec:
            return {SWITCH}
        return {KEEP, SWITCH}

    def action_mask(self, sc, traci_module, elapsed=None):
        mask = np.zeros(2, dtype=bool)
        mask[list(self.valid_actions(sc, traci_module, elapsed))] = True
        return mask

    def apply(self, node_id, action, sc, traci_module, *, adaptive_mode=True):
        valid = self.valid_actions(sc, traci_module)
        applied = action if action in valid else min(valid)
        if applied == SWITCH:
            phase = sc.current_phase_name(traci_module)
            target = "EW_GREEN" if phase.startswith("NS") else "NS_GREEN"
            sc.force_phase(traci_module, target)
        if adaptive_mode:
            sc.apply_manual_hold(traci_module)
        self._last_actions[node_id] = applied
        return applied

    def enter_adaptive_mode(self, signals, traci_module):
        for sc in signals.values():
            sc.set_manual_mode(traci_module, True)
            sc.preemption_enabled = sc.preemption_active = False

    def exit_adaptive_mode(self, signals, traci_module):
        for sc in signals.values():
            sc.set_manual_mode(traci_module, False)
            sc.preemption_enabled = False
