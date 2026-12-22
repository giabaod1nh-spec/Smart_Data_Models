"""Frozen observation contract for the five cooperative NPZ agents."""
from dataclasses import dataclass
from pathlib import Path
import os


@dataclass(frozen=True)
class RLConfig:
    agent_nodes: tuple = ("A", "B", "C", "D", "M")
    observation_version: str = "rl-v2-link-pcu"
    local_state_dim: int = 17
    neighbor_block_dim: int = 14
    max_neighbors: int = 4
    hidden_layers: tuple = (128, 64, 32)
    action_size: int = 2
    decision_interval_sec: float = 5.0
    min_green_sec: float = 10.0
    max_green_sec: float = 60.0
    max_queue_veh: float = 50.0
    max_waiting: float = 30.0
    max_speed_kmh: float = 50.0
    local_w_queue: float = 1.0
    global_w_queue: float = 1.0
    switch_penalty: float = 0.02
    spillback_weight: float = 0.1
    spillback_occ_threshold: float = 0.7

    @property
    def state_dim(self):
        return self.local_state_dim + self.max_neighbors * self.neighbor_block_dim

    @property
    def models_dir(self):
        return Path(os.getenv("RL_MODELS_DIR") or Path(__file__).resolve().parents[2] / "models").expanduser()
