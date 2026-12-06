"""RL v2 configuration. Old observation/action checkpoints require retraining."""
from dataclasses import dataclass, field
from pathlib import Path
import os
import yaml

_CONFIG_PATH = Path(__file__).resolve().parent / "rl_parameters.yaml"
_MODELS_DIR = Path(__file__).resolve().parents[1] / "models"

@dataclass
class RLConfig:
    num_agents: int = 5
    agent_nodes: list[str] = field(default_factory=lambda: ["A", "B", "C", "D", "M"])
    gamma: float = 0.95
    epsilon_start: float = 1.0
    epsilon_min: float = 0.05
    epsilon_decay: float = 0.995  # legacy API only
    epsilon_decay_steps: int = 100000
    learning_rate: float = 0.001
    batch_size: int = 64
    memory_size: int = 50000
    target_update_frequency: int = 10  # legacy API only
    target_tau: float = 0.005
    decision_interval_sec: float = 5.0
    local_reward_weight: float = 0.5
    global_reward_weight: float = 0.5
    local_w_queue: float = 1.0
    global_w_queue: float = 1.0
    switch_penalty: float = 0.02
    spillback_weight: float = 0.1
    spillback_occ_threshold: float = 0.7
    num_episodes: int = 1000
    episode_seconds: float = 420.0
    warmup_seconds: float = 120.0
    sumo_step_length: float = 0.1
    min_green_sec: float = 10.0
    max_green_sec: float = 60.0
    seed: int = 42
    training_mode: str = "cooperative"
    max_queue_veh: float = 50.0  # log scale rather than a clipping cap
    max_waiting: float = 30.0
    hidden_layers: list[int] = field(default_factory=lambda: [128, 64, 32])
    action_size: int = 2
    max_neighbors: int = 4
    local_state_dim: int = 17
    neighbor_block_dim: int = 14
    observation_version: str = "rl-v2-link-pcu"

    @property
    def state_dim(self):
        return self.local_state_dim + self.max_neighbors * self.neighbor_block_dim

    @property
    def models_dir(self):
        return Path(os.environ.get("RL_MODELS_DIR", str(_MODELS_DIR))).expanduser().resolve()

def load_rl_config(path=None):
    raw = yaml.safe_load(Path(path or _CONFIG_PATH).read_text()) or {}
    config = RLConfig(**{k: v for k, v in raw.items() if k in RLConfig.__dataclass_fields__})
    if (config.action_size, config.local_state_dim, config.neighbor_block_dim) != (2, 17, 14):
        raise ValueError("RL v2 requires action/local/neighbor dimensions 2/17/14; retrain old checkpoints")
    if not 0 < config.min_green_sec < config.max_green_sec or config.decision_interval_sec <= 0 or config.sumo_step_length <= 0:
        raise ValueError("Invalid green bounds/decision interval/sumo step length")
    return config
