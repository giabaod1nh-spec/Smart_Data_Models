"""Deep Q-Network (DQN) agent with experience replay and target network.

Implements the reinforcement learning policy inspired by IntelliTraffic:
- Multi-layer perceptron (Dense layers with ReLU and linear output)
- Experience replay buffer with minibatch sampling
- Target network for stable Q-learning target computation
- Epsilon-greedy action selection with exponential decay
- Adam optimizer for weight updates
- Cross-platform, robust NumPy tensor execution with optional Keras/TF integration
"""
from __future__ import annotations

import json
import logging
import random
from collections import deque
from pathlib import Path
from typing import Deque, List, Optional, Tuple, Sequence

import numpy as np

# NumPy 2.x compatibility fix
if not hasattr(np, "long"):
    np.long = int  # type: ignore[attr-defined]
if not hasattr(np, "ulong"):
    np.ulong = int  # type: ignore[attr-defined]

from AI_Control_Traffic_Light.config.settings import RLConfig

log = logging.getLogger(__name__)


class MLPNetwork:
    """Multi-Layer Perceptron with Adam optimizer for Q-value estimation."""

    def __init__(
        self,
        input_dim: int,
        output_dim: int,
        hidden_layers: Sequence[int] = (128, 64, 32),
        learning_rate: float = 0.001,
    ) -> None:
        self.input_dim = input_dim
        self.output_dim = output_dim
        self.hidden_layers = list(hidden_layers)
        self.learning_rate = learning_rate

        self.layer_dims = [input_dim] + self.hidden_layers + [output_dim]
        self.weights: List[np.ndarray] = []
        self.biases: List[np.ndarray] = []

        # He / Xavier initialization
        for i in range(len(self.layer_dims) - 1):
            fan_in = self.layer_dims[i]
            fan_out = self.layer_dims[i + 1]
            limit = np.sqrt(2.0 / max(fan_in, 1))
            self.weights.append(np.random.randn(fan_in, fan_out).astype(np.float32) * limit)
            self.biases.append(np.zeros((1, fan_out), dtype=np.float32))

        # Adam optimizer state
        self.m_w = [np.zeros_like(w) for w in self.weights]
        self.v_w = [np.zeros_like(w) for w in self.weights]
        self.m_b = [np.zeros_like(b) for b in self.biases]
        self.v_b = [np.zeros_like(b) for b in self.biases]
        self.t = 0

    def forward(self, x: np.ndarray) -> Tuple[np.ndarray, List[np.ndarray]]:
        if x.ndim == 1:
            x = x.reshape(1, -1)
        h = x
        activations = [h]
        for i in range(len(self.weights) - 1):
            h = np.maximum(0.0, h @ self.weights[i] + self.biases[i])
            activations.append(h)
        out = h @ self.weights[-1] + self.biases[-1]
        activations.append(out)
        return out, activations

    def predict(self, x: np.ndarray) -> np.ndarray:
        out, _ = self.forward(x)
        return out

    def copy_weights_from(self, source: "MLPNetwork") -> None:
        self.weights = [w.copy() for w in source.weights]
        self.biases = [b.copy() for b in source.biases]

    def train_on_batch(
        self,
        states: np.ndarray,
        actions: np.ndarray,
        targets: np.ndarray,
    ) -> float:
        """One step of backpropagation with Adam optimizer on (states, actions, targets)."""
        out, activations = self.forward(states)
        batch_size = states.shape[0]

        # Compute gradient wrt outputs: grad_out[b, a] = (Q(s, a) - target) / batch_size
        grad_out = np.zeros_like(out, dtype=np.float32)
        diff = out[np.arange(batch_size), actions] - targets
        grad_out[np.arange(batch_size), actions] = np.clip(diff, -1.0, 1.0) / batch_size
        abs_diff = np.abs(diff)
        loss = float(np.mean(np.where(abs_diff <= 1.0, 0.5 * diff**2, abs_diff - 0.5)))

        self.t += 1
        delta = grad_out
        beta1, beta2, eps = 0.9, 0.999, 1e-8

        for i in reversed(range(len(self.weights))):
            a_prev = activations[i]
            grad_w = a_prev.T @ delta
            grad_b = np.sum(delta, axis=0, keepdims=True)

            if i > 0:
                delta = (delta @ self.weights[i].T) * (a_prev > 0)

            # Adam update weights
            self.m_w[i] = beta1 * self.m_w[i] + (1 - beta1) * grad_w
            self.v_w[i] = beta2 * self.v_w[i] + (1 - beta2) * (grad_w ** 2)
            m_hat = self.m_w[i] / (1.0 - beta1 ** self.t)
            v_hat = self.v_w[i] / (1.0 - beta2 ** self.t)
            self.weights[i] -= self.learning_rate * m_hat / (np.sqrt(v_hat) + eps)

            # Adam update biases
            self.m_b[i] = beta1 * self.m_b[i] + (1 - beta1) * grad_b
            self.v_b[i] = beta2 * self.v_b[i] + (1 - beta2) * (grad_b ** 2)
            m_b_hat = self.m_b[i] / (1.0 - beta1 ** self.t)
            v_b_hat = self.v_b[i] / (1.0 - beta2 ** self.t)
            self.biases[i] -= self.learning_rate * m_b_hat / (np.sqrt(v_b_hat) + eps)

        return loss

    def get_weights_dict(self) -> dict:
        data = {}
        for idx, (w, b) in enumerate(zip(self.weights, self.biases)):
            data[f"w_{idx}"] = w
            data[f"b_{idx}"] = b
        return data

    def set_weights_dict(self, data: dict) -> None:
        new_w, new_b = [], []
        idx = 0
        while f"w_{idx}" in data:
            new_w.append(data[f"w_{idx}"].copy())
            new_b.append(data[f"b_{idx}"].copy())
            idx += 1
        if new_w and new_b:
            self.weights = new_w
            self.biases = new_b


class DQNAgent:
    """Masked Double DQN with Huber loss and per-update soft target copies."""
    def __init__(self, agent_id, config, *, state_dim=None, trainable=True):
        self.agent_id, self.config = agent_id, config
        self.state_dim = state_dim or config.state_dim
        self.action_size = config.action_size
        self.epsilon = config.epsilon_start
        self.decision_steps = 0
        self.trainable = trainable
        self.gamma = config.gamma
        self.memory = deque(maxlen=config.memory_size)
        self.online = MLPNetwork(self.state_dim, self.action_size, config.hidden_layers, config.learning_rate)
        self.target = MLPNetwork(self.state_dim, self.action_size, config.hidden_layers, config.learning_rate)
        self.update_target()
        self.last_loss = None
        self.last_q_mean = 0.0
        self.last_q_max = 0.0
        self.update_count = 0

    @property
    def state_size(self):
        return self.state_dim

    def _mask(self, mask):
        m = np.ones(self.action_size, dtype=bool) if mask is None else np.asarray(mask, dtype=bool)
        if m.shape != (self.action_size,) or not m.any():
            raise ValueError("Action mask must have action_size elements and at least one valid action")
        return m

    def act(self, state, *, greedy=False, mask=None):
        valid = np.flatnonzero(self._mask(mask))
        q = self.online.predict(np.asarray(state).reshape(1, -1))[0]
        if not np.isfinite(q).all():
            raise FloatingPointError("Non-finite Q values")
        self.last_q_mean, self.last_q_max = float(q.mean()), float(q.max())
        if not greedy and random.random() < self.epsilon:
            action = int(random.choice(valid))
        else:
            action = int(valid[np.argmax(q[valid])])
        if not greedy and self.trainable:
            self.decision_steps += 1
            fraction = min(1.0, self.decision_steps / max(1, self.config.epsilon_decay_steps))
            self.epsilon = self.config.epsilon_start + fraction * (self.config.epsilon_min - self.config.epsilon_start)
        return action

    def remember(self, state, action, reward, next_state, done=False, next_mask=None):
        if not 0 <= action < self.action_size:
            raise ValueError("Invalid replay action")
        self.memory.append((np.array(state, copy=True), action, float(reward),
                            np.array(next_state, copy=True), bool(done), self._mask(next_mask).copy()))

    def replay(self, batch_size=None):
        bs = batch_size or self.config.batch_size
        if not self.trainable or len(self.memory) < bs:
            return None
        batch = random.sample(self.memory, bs)
        states = np.asarray([b[0] for b in batch], dtype=np.float32)
        actions = np.asarray([b[1] for b in batch], dtype=np.int32)
        rewards = np.asarray([b[2] for b in batch], dtype=np.float32)
        next_states = np.asarray([b[3] for b in batch], dtype=np.float32)
        dones = np.asarray([b[4] for b in batch], dtype=np.float32)
        masks = np.asarray([b[5] for b in batch], dtype=bool)
        online_q = self.online.predict(next_states)
        best = np.argmax(np.where(masks, online_q, -np.inf), axis=1)
        next_q = self.target.predict(next_states)[np.arange(bs), best]
        targets = rewards + (1.0 - dones) * self.gamma * next_q
        self.last_loss = float(self.online.train_on_batch(states, actions, targets))
        if not np.isfinite(self.last_loss):
            raise FloatingPointError("Non-finite training loss")
        tau = self.config.target_tau
        for dst, src in zip(self.target.weights + self.target.biases, self.online.weights + self.online.biases):
            dst *= 1.0 - tau
            dst += tau * src
        self.update_count += 1
        return self.last_loss

    def update_target(self):
        self.target.copy_weights_from(self.online)

    def update_target_model(self):
        self.update_target()

    def decay_epsilon(self):
        """Legacy entry point; new trainers advance epsilon in act()."""
        self.epsilon = max(self.config.epsilon_min, self.epsilon * self.config.epsilon_decay)

    def save(self, path):
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        np.savez(p.with_suffix(".npz"), **self.online.get_weights_dict())
        meta = dict(agent_id=self.agent_id, epsilon=self.epsilon, state_dim=self.state_dim,
                    action_size=self.action_size, gamma=self.gamma, hidden_layers=self.online.hidden_layers,
                    observation_version=self.config.observation_version, decision_steps=self.decision_steps)
        p.with_suffix(".meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        if p.suffix == ".keras":
            p.touch(exist_ok=True)  # compatibility marker only

    def load(self, path):
        p = Path(path)
        weights, metadata = p.with_suffix(".npz"), p.with_suffix(".meta.json")
        if not weights.is_file() or not metadata.is_file():
            raise FileNotFoundError(f"Checkpoint requires both {weights} and {metadata}")
        meta = json.loads(metadata.read_text(encoding="utf-8"))
        expected = dict(agent_id=self.agent_id, state_dim=self.state_dim, action_size=self.action_size,
                        hidden_layers=self.online.hidden_layers, observation_version=self.config.observation_version)
        for key, value in expected.items():
            if meta.get(key) != value:
                raise ValueError(f"Incompatible checkpoint {p}: {key}={meta.get(key)!r}, expected {value!r}; retrain old models")
        with np.load(weights, allow_pickle=False) as loaded:
            expected_weights = self.online.get_weights_dict()
            if set(loaded.files) != set(expected_weights):
                raise ValueError(f"Invalid weight keys in {weights}")
            data = {k: loaded[k] for k in loaded.files}
            for key, value in data.items():
                if value.shape != expected_weights[key].shape or not np.isfinite(value).all():
                    raise ValueError(f"Invalid shape/non-finite weight {key} in {weights}")
        self.online.set_weights_dict(data)
        self.update_target()
        self.epsilon = float(meta["epsilon"])
        self.decision_steps = int(meta.get("decision_steps", 0))
