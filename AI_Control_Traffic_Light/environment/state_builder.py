"""RL v2: log-scaled PCU queues, physical phase age and link-specific messages."""
import numpy as np
from AI_Control_Traffic_Light.communication.message import AgentMessage
from AI_Control_Traffic_Light.environment.topology import PHASE_NAMES, neighbors_of, CORRIDORS

def log_scale(value, scale):
    # Avoid a flat saturated tail at high demand; values may exceed 1.
    return float(np.log1p(max(0.0, value)) / np.log1p(scale))

def occupancy(dd):
    # Snapshot occupancy_pct always has percent units, including values below 1%.
    return float(np.clip(float(dd.get("occupancy_pct") or 0) / 100.0, 0, 1))

class StateBuilder:
    def __init__(self, config):
        self.config = config

    def phase_one_hot(self, phase):
        return np.asarray([float(phase == p) for p in PHASE_NAMES], dtype=np.float32)

    def action_one_hot(self, action):
        return np.asarray([float(action == a) for a in range(self.config.action_size)], dtype=np.float32)

    def local_vector(self, snapshot):
        parts = []
        directions = snapshot.get("directions", {})
        for d in ("North", "South", "East", "West"):
            if d not in directions:
                parts.extend([0.0, 0.0, 0.0, 0.0])
                continue
            dd = directions[d] or {}
            veh_count = float(dd.get("vehicle_count") or 0)
            if veh_count <= 0:
                speed_norm = 1.0  # free-flow on empty existing approach
            else:
                speed_norm = float(np.clip(float(dd.get("average_speed_kmh") or 0) / self.config.max_speed_kmh, 0.0, 1.0))
            parts.extend([
                log_scale(float(dd.get("stopped_pcu", dd.get("queue_length_vehicles", 0)) or 0), self.config.max_queue_veh),
                log_scale(float(dd.get("waiting_vehicle_count") or 0), self.config.max_waiting),
                log_scale(float(dd.get("estimated_density_veh_per_km") or 0), self.config.max_density_pcu_per_km),
                speed_norm,
            ])
        parts.extend(self.phase_one_hot(snapshot.get("phase")).tolist())
        parts.append(float(np.clip(snapshot.get("phase_elapsed", 0) / self.config.max_green_sec, 0, 1)))
        vec = np.asarray(parts, dtype=np.float32)
        assert len(vec) == self.config.local_state_dim
        return vec

    def downstream_capacity(self, node_id, snapshots):
        caps = []
        for link in CORRIDORS:
            if link["source"] != node_id:
                continue
            dd = snapshots.get(link["target"], {}).get("directions", {}).get(link["approach"])
            if dd is not None:
                caps.append(1.0 - occupancy(dd))
        return min(caps) if caps else 0.0  # unknown capacity is not free capacity

    def message_from_snapshot(self, node_id, snapshot, snapshots, prev_action, receiver_id=None):
        # Receiver learns the sender approaches reached by its connecting roads.
        approaches = {l["approach"] for l in CORRIDORS
                      if l["source"] == receiver_id and l["target"] == node_id}
        dirs = snapshot.get("directions", {})
        selected = {d: dirs[d] for d in approaches if d in dirs}
        occs = [occupancy(dd) for dd in selected.values()]
        return AgentMessage(
            sender_id=node_id, timestamp=float(snapshot.get("simulation_time_sec", 0)),
            queue_by_direction={d: float(dd.get("stopped_pcu", dd.get("queue_length_vehicles", 0)) or 0) for d, dd in selected.items()},
            total_waiting=sum(float(dd.get("waiting_vehicle_count") or 0) for dd in selected.values()),
            mean_occupancy=float(np.mean(occs)) if occs else 0.0,
            current_phase=snapshot.get("phase", "NS_GREEN"),
            phase_elapsed=float(snapshot.get("phase_elapsed", 0)),
            downstream_capacity=1.0 - max(occs) if occs else 0.0,
            spillback_pressure=max(occs) if occs else 0.0,
            prev_action=prev_action, has_data=bool(selected))

    def neighbor_block(self, msg, *, has_neighbor=False):
        if msg is None:
            vec = np.zeros(self.config.neighbor_block_dim, dtype=np.float32)
            vec[11] = float(has_neighbor)
            return vec
        parts = [log_scale(sum(msg.queue_by_direction.values()), self.config.max_queue_veh),
                 log_scale(msg.total_waiting, self.config.max_waiting), msg.mean_occupancy]
        parts.extend(self.phase_one_hot(msg.current_phase).tolist())
        parts.extend([msg.downstream_capacity, msg.spillback_pressure])
        parts.extend(self.action_one_hot(msg.prev_action).tolist())
        parts.extend([1.0, float(msg.has_data), min(1.0, msg.phase_elapsed / self.config.max_green_sec)])
        vec = np.asarray(parts, dtype=np.float32)
        assert len(vec) == self.config.neighbor_block_dim, (len(vec), self.config.neighbor_block_dim)
        return vec

    def full_observation(self, node_id, snapshot, neighbor_messages, *, cooperative=None):
        if not self.config.use_neighbor_messages:
            vec = self.local_vector(snapshot)
            assert vec.shape == (self.config.state_dim,)
            return vec
        use_coop = self.config.use_neighbor_messages if cooperative is None else cooperative
        neighbors = neighbors_of(node_id) if use_coop else []
        if len(neighbors) > self.config.max_neighbors:
            raise ValueError("max_neighbors cannot cover the SUMO corridor graph")
        by_sender = {m.sender_id: m for m in neighbor_messages}
        blocks = [self.neighbor_block(by_sender.get(n), has_neighbor=True) for n in neighbors]
        blocks.extend(self.neighbor_block(None) for _ in range(self.config.max_neighbors - len(blocks)))
        vec = np.concatenate([self.local_vector(snapshot)] + blocks).astype(np.float32)
        assert vec.shape == (self.config.state_dim,)
        return vec
