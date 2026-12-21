"""PyTorch Masked Double DQN agent with Huber loss, gradient clipping, and FedDQN hooks."""
from __future__ import annotations

from collections import OrderedDict, deque
import json
import logging
import math
from pathlib import Path
import random
from typing import Dict, Optional, Sequence

import numpy as np
import torch
import torch.nn as nn
import torch.optim as optim

from AI_Control_Traffic_Light.config.settings import RLConfig

log = logging.getLogger(__name__)


def resolve_torch_device(device_pref: str = "auto") -> torch.device:
    if device_pref == "auto":
        return torch.device("cuda" if torch.cuda.is_available() else "cpu")
    return torch.device(device_pref)


class QNetwork(nn.Module):
    """Lightweight MLP Q-network (ReLU hidden layers, linear output, no BatchNorm/Dropout)."""

    def __init__(
        self,
        input_dim: int,
        output_dim: int,
        hidden_layers: Sequence[int] = (64, 64),
    ) -> None:
        super().__init__()
        self.input_dim = int(input_dim)
        self.output_dim = int(output_dim)
        self.hidden_layers = [int(h) for h in hidden_layers]

        layers = []
        prev = self.input_dim
        for h in self.hidden_layers:
            linear = nn.Linear(prev, h)
            nn.init.kaiming_normal_(linear.weight, nonlinearity="relu")
            nn.init.zeros_(linear.bias)
            layers.append(linear)
            layers.append(nn.ReLU())
            prev = h
        out_layer = nn.Linear(prev, self.output_dim)
        nn.init.kaiming_normal_(out_layer.weight, nonlinearity="linear")
        nn.init.zeros_(out_layer.bias)
        layers.append(out_layer)
        self.net = nn.Sequential(*layers)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        if x.ndim == 1:
            x = x.unsqueeze(0)
        return self.net(x)

    @torch.no_grad()
    def predict(self, x: np.ndarray) -> np.ndarray:
        device = next(self.parameters()).device
        t = torch.as_tensor(x, dtype=torch.float32, device=device)
        out = self.forward(t)
        return out.detach().cpu().numpy()


# Alias for backward compatibility
MLPNetwork = QNetwork


class DQNAgent:
    """Masked Double DQN with SmoothL1 (Huber) loss, gradient clipping, and Polyak/Hard target sync."""

    def __init__(
        self,
        agent_id: str,
        config: RLConfig,
        *,
        state_dim: Optional[int] = None,
        trainable: bool = True,
    ) -> None:
        self.agent_id = agent_id
        self.config = config
        self.state_dim = int(state_dim or config.state_dim)
        self.action_size = int(config.action_size)
        self.epsilon = float(config.epsilon_start)
        self.decision_steps = 0
        self.trainable = trainable
        self.gamma = float(config.gamma)
        self.device = resolve_torch_device(getattr(config, "device", "auto"))

        self.memory = deque(maxlen=int(config.memory_size))
        self.q_net = QNetwork(self.state_dim, self.action_size, config.hidden_layers).to(self.device)
        self.target_net = QNetwork(self.state_dim, self.action_size, config.hidden_layers).to(self.device)
        self.online = self.q_net
        self.target = self.target_net

        self.optimizer = optim.Adam(self.q_net.parameters(), lr=float(config.learning_rate))
        self.loss_fn = nn.SmoothL1Loss(beta=1.0)
        self.update_target()

        self.last_loss: Optional[float] = None
        self.last_q_mean: float = 0.0
        self.last_q_max: float = 0.0
        self.last_q_values: list[float] = [0.0] * self.action_size
        self.update_count: int = 0

        # Round-level telemetry for GlobalCoordinator weighting
        self.round_positive_rewards: int = 0
        self.round_reward_sum: float = 0.0
        self.round_samples: int = 0

    @property
    def state_size(self) -> int:
        return self.state_dim

    def reset_round_stats(self) -> None:
        self.round_positive_rewards = 0
        self.round_reward_sum = 0.0
        self.round_samples = 0

    def get_round_stats(self) -> Dict[str, float]:
        return {
            "positive_rewards": int(self.round_positive_rewards),
            "reward_sum": float(self.round_reward_sum),
            "samples": int(self.round_samples),
            "last_loss": float(self.last_loss) if self.last_loss is not None else 0.0,
        }

    def set_epsilon(self, epsilon: float) -> None:
        self.epsilon = float(max(0.0, min(1.0, epsilon)))

    def set_learning_rate(self, lr: float) -> None:
        for group in self.optimizer.param_groups:
            group["lr"] = float(lr)

    def reset_optimizer_state(self) -> None:
        self.optimizer.state.clear()

    def _mask(self, mask) -> np.ndarray:
        m = np.ones(self.action_size, dtype=bool) if mask is None else np.asarray(mask, dtype=bool)
        if m.shape != (self.action_size,) or not m.any():
            raise ValueError("Action mask must have action_size elements and at least one valid action")
        return m

    def act(self, state, *, greedy: bool = False, mask=None, auto_decay: bool = True) -> int:
        valid = np.flatnonzero(self._mask(mask))
        q = self.q_net.predict(np.asarray(state, dtype=np.float32).reshape(1, -1))[0]
        if not np.isfinite(q).all():
            raise FloatingPointError("Non-finite Q values")
        self.last_q_mean, self.last_q_max = float(q.mean()), float(q.max())
        self.last_q_values = [float(v) for v in q.tolist()]
        if not greedy and random.random() < self.epsilon:
            action = int(random.choice(valid))
        else:
            action = int(valid[np.argmax(q[valid])])
        if not greedy and self.trainable:
            self.decision_steps += 1
            if auto_decay:
                fraction = min(1.0, self.decision_steps / max(1, self.config.epsilon_decay_steps))
                self.epsilon = self.config.epsilon_start + fraction * (self.config.epsilon_min - self.config.epsilon_start)
        return action

    def remember(self, state, action, reward, next_state, done: bool = False, next_mask=None) -> None:
        if not 0 <= int(action) < self.action_size:
            raise ValueError("Invalid replay action")
        r = float(reward)
        self.memory.append((
            np.array(state, dtype=np.float32, copy=True),
            int(action),
            r,
            np.array(next_state, dtype=np.float32, copy=True),
            bool(done),
            self._mask(next_mask).copy(),
        ))
        self.round_samples += 1
        self.round_reward_sum += r
        if r > 0.0:
            self.round_positive_rewards += 1

    def replay(self, batch_size: Optional[int] = None) -> Optional[float]:
        bs = int(batch_size or self.config.batch_size)
        if not self.trainable or len(self.memory) < bs:
            return None
        batch = random.sample(self.memory, bs)
        states = torch.as_tensor(np.asarray([b[0] for b in batch], dtype=np.float32), device=self.device)
        actions = torch.as_tensor(np.asarray([b[1] for b in batch], dtype=np.int64), device=self.device)
        rewards = torch.as_tensor(np.asarray([b[2] for b in batch], dtype=np.float32), device=self.device)
        next_states = torch.as_tensor(np.asarray([b[3] for b in batch], dtype=np.float32), device=self.device)
        dones = torch.as_tensor(np.asarray([b[4] for b in batch], dtype=np.float32), device=self.device)
        masks = torch.as_tensor(np.asarray([b[5] for b in batch], dtype=bool), device=self.device)

        with torch.no_grad():
            online_next_q = self.q_net(next_states)
            masked_online_q = online_next_q.masked_fill(~masks, float("-inf"))
            best_actions = masked_online_q.argmax(dim=1, keepdim=True)
            next_q = self.target_net(next_states).gather(1, best_actions).squeeze(1)
            targets = rewards + (1.0 - dones) * self.gamma * next_q

        current_q = self.q_net(states).gather(1, actions.unsqueeze(1)).squeeze(1)
        loss = self.loss_fn(current_q, targets)

        self.optimizer.zero_grad()
        loss.backward()
        if self.config.grad_clip_norm and self.config.grad_clip_norm > 0:
            nn.utils.clip_grad_norm_(self.q_net.parameters(), float(self.config.grad_clip_norm))
        self.optimizer.step()

        loss_val = float(loss.item())
        if not math.isfinite(loss_val):
            raise FloatingPointError("Non-finite training loss")
        self.last_loss = loss_val

        # Polyak soft target update
        tau = float(self.config.target_tau)
        with torch.no_grad():
            for dst, src in zip(self.target_net.parameters(), self.q_net.parameters()):
                dst.mul_(1.0 - tau).add_(src, alpha=tau)

        self.update_count += 1
        return self.last_loss

    @torch.no_grad()
    def compute_td_loss(self, state, action: int, reward: float, next_state, done: bool = False, next_mask=None) -> float:
        """Compute Masked Double DQN Huber TD-loss on one transition without updating weights."""
        s = torch.as_tensor(np.asarray(state, dtype=np.float32).reshape(1, -1), device=self.device)
        ns = torch.as_tensor(np.asarray(next_state, dtype=np.float32).reshape(1, -1), device=self.device)
        m = torch.as_tensor(self._mask(next_mask).reshape(1, -1), dtype=torch.bool, device=self.device)
        online_next_q = self.q_net(ns).masked_fill(~m, float("-inf"))
        best_action = online_next_q.argmax(dim=1, keepdim=True)
        next_q = self.target_net(ns).gather(1, best_action).squeeze(1)
        target = torch.tensor([float(reward)], dtype=torch.float32, device=self.device) + (0.0 if done else self.gamma) * next_q
        pred = self.q_net(s)[0, int(action)].unsqueeze(0)
        loss_val = float(self.loss_fn(pred, target).item())
        self.last_loss = loss_val
        return loss_val

    def get_state_dict(self) -> OrderedDict:
        return OrderedDict((k, v.detach().cpu().clone()) for k, v in self.q_net.state_dict().items())

    def load_state_dict(
        self,
        state_dict: Dict[str, torch.Tensor],
        *,
        sync_target: str = "hard",
        reset_optimizer: bool = False,
    ) -> None:
        moved = OrderedDict((k, v.to(device=self.device, dtype=torch.float32)) for k, v in state_dict.items())
        self.q_net.load_state_dict(moved)
        if sync_target == "hard":
            self.target_net.load_state_dict(moved)
        if reset_optimizer:
            self.reset_optimizer_state()

    def update_target(self) -> None:
        self.target_net.load_state_dict(self.q_net.state_dict())

    def update_target_model(self) -> None:
        self.update_target()

    def decay_epsilon(self) -> None:
        """Legacy entry point; trainers advance epsilon in act() or GlobalCoordinator."""
        self.epsilon = max(self.config.epsilon_min, self.epsilon * self.config.epsilon_decay)

    def save(self, path) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        torch.save(self.get_state_dict(), p.with_suffix(".pt"))
        meta = dict(
            agent_id=self.agent_id,
            epsilon=self.epsilon,
            state_dim=self.state_dim,
            action_size=self.action_size,
            gamma=self.gamma,
            hidden_layers=self.q_net.hidden_layers,
            observation_version=self.config.observation_version,
            decision_steps=self.decision_steps,
            use_neighbor_messages=self.config.use_neighbor_messages,
        )
        p.with_suffix(".meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    def load(self, path) -> None:
        p = Path(path)
        weights_path = p.with_suffix(".pt")
        meta_path = p.with_suffix(".meta.json")
        if not weights_path.is_file() or not meta_path.is_file():
            raise FileNotFoundError(f"Checkpoint requires both {weights_path} and {meta_path}")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        expected = dict(
            state_dim=self.state_dim,
            action_size=self.action_size,
            hidden_layers=self.q_net.hidden_layers,
            observation_version=self.config.observation_version,
        )
        for key, value in expected.items():
            if meta.get(key) != value:
                raise ValueError(
                    f"Incompatible checkpoint {p}: {key}={meta.get(key)!r}, expected {value!r}; retrain models"
                )
        state = torch.load(weights_path, map_location=self.device, weights_only=True)
        expected_state = self.q_net.state_dict()
        if set(state.keys()) != set(expected_state.keys()):
            raise ValueError(f"Invalid weight keys in {weights_path}")
        for key, tensor in state.items():
            if tensor.shape != expected_state[key].shape or not torch.isfinite(tensor).all():
                raise ValueError(f"Invalid shape/non-finite weight {key} in {weights_path}")
        self.q_net.load_state_dict(state)
        self.update_target()
        self.epsilon = float(meta["epsilon"])
        self.decision_steps = int(meta.get("decision_steps", 0))
