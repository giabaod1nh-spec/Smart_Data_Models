"""Normalized delta stopped-PCU cost with continuous, deduplicated spillback."""
from AI_Control_Traffic_Light.environment.topology import CORRIDORS

class RewardCalculator:
    def __init__(self, config):
        self.config = config
        self.reset()

    def reset(self):
        self._prev_cost = {}
        self._prev_global_cost = None
        self._prev_arrived = 0

    def _cost(self, snapshot):
        # No repeated q/w/h penalty. Provider computes PCU from halted vehicles.
        return sum(float(dd.get("stopped_pcu", dd.get("queue_length_vehicles", 0)) or 0)
                   for dd in snapshot.get("directions", {}).values()) / self.config.max_queue_veh

    def local_reward(self, node_id, snapshot, throughput_delta=0.0, *, switched=False):
        cost = self._cost(snapshot)
        prev = self._prev_cost.get(node_id, cost)
        self._prev_cost[node_id] = cost
        return self.config.local_w_queue * (prev - cost) - self.config.switch_penalty * switched

    def spillback_penalty(self, snapshots):
        # One receiving approach counted once, regardless of number of paths.
        receiving = {(l["target"], l["approach"]) for l in CORRIDORS if l["source"] in snapshots}
        threshold = self.config.spillback_occ_threshold
        ramps = []
        for node, direction in receiving:
            dd = snapshots.get(node, {}).get("directions", {}).get(direction)
            if dd is None:
                continue
            occ = min(1.0, max(0.0, float(dd.get("occupancy_pct") or 0) / 100.0))
            ramps.append((max(0.0, occ - threshold) / (1 - threshold)) ** 2)
        return self.config.spillback_weight * sum(ramps) / max(1, len(ramps))

    def global_reward(self, snapshots, network_throughput_delta=0.0):
        cost = sum(self._cost(s) for s in snapshots.values()) / max(1, len(snapshots))
        prev = cost if self._prev_global_cost is None else self._prev_global_cost
        self._prev_global_cost = cost
        spill = self.spillback_penalty(snapshots)
        return self.config.global_w_queue * (prev - cost) - spill, spill

    def combined_reward(self, local, global_r, *, cooperative=True):
        if not cooperative:
            return local
        return self.config.local_reward_weight * local + self.config.global_reward_weight * global_r

    def network_throughput_delta(self, backend):
        arrived = int(backend.count_exited_network())
        delta = max(0, arrived - self._prev_arrived)
        self._prev_arrived = arrived
        return float(delta)
