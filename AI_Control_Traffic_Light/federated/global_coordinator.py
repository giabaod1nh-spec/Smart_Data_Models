"""Central GlobalCoordinator implementing Soft FedAvg for FedDQN."""
from __future__ import annotations

from collections import OrderedDict
import json
import logging
from pathlib import Path
from typing import Dict, Iterable, List, Optional

import torch

from AI_Control_Traffic_Light.agents.dqn_agent import DQNAgent, QNetwork, resolve_torch_device
from AI_Control_Traffic_Light.config.settings import RLConfig

log = logging.getLogger(__name__)


class GlobalCoordinator:
    """
    Coordinates Federated DQN (Soft FedAvg):
        W_{t+1}^{(g)} = alpha * W_t^{(g)} + (1 - alpha) * sum_i(p_i * W_t^{(i)})
    Tracks communication cost and manages the shared exploration schedule.
    """

    def __init__(self, config: RLConfig, node_ids: Iterable[str]) -> None:
        self.config = config
        self.node_ids: List[str] = list(node_ids)
        if not self.node_ids:
            raise ValueError("GlobalCoordinator requires at least one node_id")
        self.device = resolve_torch_device(getattr(config, "device", "auto"))
        self.alpha = float(config.fed_alpha)
        self.weight_mode = str(config.fed_weight_mode)
        self.min_weight = float(config.fed_min_weight)
        self.global_q_net = QNetwork(
            config.state_dim, config.action_size, config.hidden_layers
        ).to(self.device)
        self.round_count: int = 0
        self.total_comm_bytes: int = 0
        self.round_history: List[dict] = []

    def model_size_bytes(self) -> int:
        return sum(t.numel() * t.element_size() for t in self.global_q_net.state_dict().values())

    def get_global_state_dict(self) -> OrderedDict:
        return OrderedDict(
            (k, v.detach().cpu().clone().to(dtype=torch.float32))
            for k, v in self.global_q_net.state_dict().items()
        )

    def set_global_state_dict(self, state_dict: Dict[str, torch.Tensor]) -> None:
        moved = OrderedDict(
            (k, v.to(device=self.device, dtype=torch.float32))
            for k, v in state_dict.items()
        )
        self.global_q_net.load_state_dict(moved)

    def compute_epsilon(self, round_idx: int, total_rounds: int) -> float:
        """Centralized epsilon schedule decaying across the first 70% of rounds."""
        if total_rounds <= 1:
            return float(self.config.epsilon_min)
        decay_rounds = max(1.0, 0.7 * float(total_rounds))
        progress = min(1.0, max(0.0, float(round_idx - 1) / decay_rounds))
        eps = self.config.epsilon_start + progress * (self.config.epsilon_min - self.config.epsilon_start)
        return float(max(self.config.epsilon_min, min(self.config.epsilon_start, eps)))

    def compute_weights(
        self,
        client_ids: Iterable[str],
        agent_stats: Optional[Dict[str, Dict[str, float]]] = None,
    ) -> Dict[str, float]:
        ids = list(client_ids)
        n = len(ids)
        if n == 0:
            raise ValueError("Cannot compute aggregation weights for empty client list")

        if self.weight_mode == "uniform" or not agent_stats:
            return {nid: 1.0 / n for nid in ids}

        if self.weight_mode == "positive_reward":
            raw = {nid: max(0.0, float(agent_stats.get(nid, {}).get("positive_rewards", 0.0))) for nid in ids}
        elif self.weight_mode == "samples":
            raw = {nid: max(0.0, float(agent_stats.get(nid, {}).get("samples", 0.0))) for nid in ids}
        else:
            raise ValueError(f"Unsupported fed_weight_mode: {self.weight_mode}")

        total = sum(raw.values())
        if total <= 0.0:
            return {nid: 1.0 / n for nid in ids}

        # Apply floor min_weight (capped so n * floor <= 1) to avoid starving quieter intersections
        floor = min(self.min_weight, 1.0 / n)
        remainder = max(0.0, 1.0 - n * floor)
        weights = {nid: floor + remainder * (raw[nid] / total) for nid in ids}
        # Normalize for exact floating-point sum == 1.0
        w_sum = sum(weights.values())
        return {nid: w / w_sum for nid, w in weights.items()}

    def aggregate(
        self,
        client_state_dicts: Dict[str, Dict[str, torch.Tensor]],
        agent_stats: Optional[Dict[str, Dict[str, float]]] = None,
    ) -> OrderedDict:
        """Aggregate client q_net parameters into global_q_net via Soft FedAvg."""
        if not client_state_dicts:
            raise ValueError("client_state_dicts must not be empty")

        weights = self.compute_weights(client_state_dicts.keys(), agent_stats)
        prev_global = self.get_global_state_dict()
        expected_keys = list(prev_global.keys())

        for cid, sd in client_state_dicts.items():
            if list(sd.keys()) != expected_keys:
                raise ValueError(f"State dict keys mismatch for client {cid}")

        new_global: OrderedDict = OrderedDict()
        for key in expected_keys:
            avg_tensor = torch.zeros_like(prev_global[key], dtype=torch.float32)
            for cid, sd in client_state_dicts.items():
                avg_tensor.add_(sd[key].detach().cpu().to(dtype=torch.float32), alpha=weights[cid])
            blended = prev_global[key].mul(self.alpha).add(avg_tensor, alpha=(1.0 - self.alpha))
            if not torch.isfinite(blended).all():
                raise FloatingPointError(f"Non-finite aggregated parameter in {key}")
            new_global[key] = blended

        self.set_global_state_dict(new_global)
        self.round_count += 1

        # Upload (N clients -> server) + Download (server -> N clients)
        comm_bytes_round = 2 * len(client_state_dicts) * self.model_size_bytes()
        self.total_comm_bytes += comm_bytes_round

        record = {
            "round": self.round_count,
            "alpha": self.alpha,
            "weight_mode": self.weight_mode,
            "weights": {k: round(v, 6) for k, v in weights.items()},
            "comm_bytes_round": comm_bytes_round,
            "total_comm_bytes": self.total_comm_bytes,
        }
        self.round_history.append(record)
        log.info(
            "FedAvg round %d complete: weights=%s comm=%.1f KB (total=%.1f KB)",
            self.round_count,
            record["weights"],
            comm_bytes_round / 1024.0,
            self.total_comm_bytes / 1024.0,
        )
        return new_global

    def distribute(
        self,
        agents: Dict[str, DQNAgent],
        *,
        sync_target: Optional[str] = None,
        reset_optimizer: Optional[bool] = None,
        epsilon: Optional[float] = None,
    ) -> None:
        """Distribute global_q_net weights (and optional epsilon) to all agents."""
        global_sd = self.get_global_state_dict()
        target_mode = self.config.fed_target_sync if sync_target is None else sync_target
        reset_opt = self.config.fed_reset_optimizer if reset_optimizer is None else reset_optimizer
        for agent in agents.values():
            agent.load_state_dict(global_sd, sync_target=target_mode, reset_optimizer=reset_opt)
            agent.reset_round_stats()
            if epsilon is not None:
                agent.set_epsilon(epsilon)

    def save(self, models_dir: Path) -> Path:
        base = Path(models_dir)
        base.mkdir(parents=True, exist_ok=True)
        weights_path = base / "global_q_net.pt"
        torch.save(self.get_global_state_dict(), weights_path)
        meta = {
            "agent_id": "global",
            "state_dim": self.config.state_dim,
            "action_size": self.config.action_size,
            "hidden_layers": self.global_q_net.hidden_layers,
            "observation_version": self.config.observation_version,
            "use_neighbor_messages": self.config.use_neighbor_messages,
            "round_count": self.round_count,
            "alpha": self.alpha,
            "weight_mode": self.weight_mode,
            "model_size_bytes": self.model_size_bytes(),
            "total_comm_bytes": self.total_comm_bytes,
            "epsilon": self.config.epsilon_min,
        }
        (base / "global_q_net.meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return weights_path

    def load(self, models_dir: Path) -> None:
        base = Path(models_dir)
        weights_path = base / "global_q_net.pt"
        meta_path = base / "global_q_net.meta.json"
        if not weights_path.is_file() or not meta_path.is_file():
            raise FileNotFoundError(f"Global model requires both {weights_path} and {meta_path}")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        for key, expected in (
            ("state_dim", self.config.state_dim),
            ("action_size", self.config.action_size),
            ("hidden_layers", self.global_q_net.hidden_layers),
            ("observation_version", self.config.observation_version),
        ):
            if meta.get(key) != expected:
                raise ValueError(f"Incompatible global checkpoint: {key}={meta.get(key)!r}, expected {expected!r}")
        sd = torch.load(weights_path, map_location=self.device, weights_only=True)
        self.set_global_state_dict(sd)
        self.round_count = int(meta.get("round_count", 0))
        self.total_comm_bytes = int(meta.get("total_comm_bytes", 0))
