"""FedDQN (PyTorch) configuration."""
from dataclasses import dataclass, field
import os
from pathlib import Path
import yaml

_CONFIG_PATH = Path(__file__).resolve().parent / "rl_parameters.yaml"
_MODELS_DIR = Path(__file__).resolve().parents[1] / "models"


@dataclass
class RLConfig:
    num_agents: int = 5
    agent_nodes: list[str] = field(default_factory=lambda: ["A", "B", "C", "D", "M"])
    gamma: float = 0.9
    epsilon_start: float = 1.0
    epsilon_min: float = 0.05
    epsilon_decay: float = 0.995  # legacy API only
    epsilon_decay_steps: int = 10000
    learning_rate: float = 0.0005
    batch_size: int = 64
    memory_size: int = 15000
    target_update_frequency: int = 10  # legacy API only
    target_tau: float = 0.005
    grad_clip_norm: float = 1.0
    decision_interval_sec: float = 5.0
    local_reward_weight: float = 0.5
    global_reward_weight: float = 0.5
    local_w_queue: float = 1.0
    global_w_queue: float = 1.0
    switch_penalty: float = 0.02
    spillback_weight: float = 0.1
    spillback_occ_threshold: float = 0.7
    num_episodes: int = 100
    episode_seconds: float = 420.0
    warmup_seconds: float = 120.0
    sumo_step_length: float = 0.1
    min_green_sec: float = 10.0
    max_green_sec: float = 60.0
    seed: int = 42
    training_mode: str = "federated"
    use_neighbor_messages: bool = False
    max_queue_veh: float = 50.0  # log1p scale rather than a clipping cap
    max_waiting: float = 30.0
    max_density_pcu_per_km: float = 200.0
    max_speed_kmh: float = 50.0
    hidden_layers: list[int] = field(default_factory=lambda: [64, 64])
    action_size: int = 2
    max_neighbors: int = 4
    local_state_dim: int = 21
    neighbor_block_dim: int = 14
    observation_version: str = "fed-dqn-v3-density-speed-torch"
    # Federated Learning (Soft FedAvg) settings
    fed_sync_episodes: int = 5
    fed_alpha: float = 0.1
    fed_weight_mode: str = "uniform"  # "uniform", "positive_reward", "samples"
    fed_min_weight: float = 0.05
    fed_target_sync: str = "hard"  # "hard" or "polyak"
    fed_reset_optimizer: bool = False
    fed_finetune_episodes: int = 0
    device: str = "auto"

    @property
    def state_dim(self) -> int:
        if self.use_neighbor_messages:
            return self.local_state_dim + self.max_neighbors * self.neighbor_block_dim
        return self.local_state_dim

    @property
    def models_dir(self) -> Path:
        return Path(os.environ.get("RL_MODELS_DIR", str(_MODELS_DIR))).expanduser().resolve()


def load_rl_config(path=None) -> RLConfig:
    raw = yaml.safe_load(Path(path or _CONFIG_PATH).read_text(encoding="utf-8")) or {}
    config = RLConfig(**{k: v for k, v in raw.items() if k in RLConfig.__dataclass_fields__})
    if (config.action_size, config.local_state_dim, config.neighbor_block_dim) != (2, 21, 14):
        raise ValueError("FedDQN requires action/local/neighbor dimensions 2/21/14")
    if not 0 < config.min_green_sec < config.max_green_sec or config.decision_interval_sec <= 0 or config.sumo_step_length <= 0:
        raise ValueError("Invalid green bounds/decision interval/sumo step length")
    if not 0.0 <= config.fed_alpha < 1.0 or config.fed_sync_episodes < 1:
        raise ValueError("Invalid federated learning parameters (require 0 <= fed_alpha < 1, fed_sync_episodes >= 1)")
    if config.fed_weight_mode not in ("uniform", "positive_reward", "samples"):
        raise ValueError(f"Unsupported fed_weight_mode: {config.fed_weight_mode}")
    if config.fed_target_sync not in ("hard", "polyak"):
        raise ValueError(f"Unsupported fed_target_sync: {config.fed_target_sync}")
    return config
