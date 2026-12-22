"""Read-only masked DQN inference. No optimizer, exploration or random weights."""
import json
from pathlib import Path

import numpy as np

from .settings import RLConfig


class Policy:
    def __init__(self, layers):
        self.layers = layers

    def predict(self, observation):
        x = np.asarray(observation, dtype=np.float32).reshape(1, -1)
        if not np.isfinite(x).all():
            raise ValueError("Invalid DQN observation")
        for w, b in self.layers[:-1]:
            x = np.maximum(0.0, x @ w + b)
        w, b = self.layers[-1]
        q = (x @ w + b)[0]
        if not np.isfinite(q).all():
            raise FloatingPointError("Non-finite DQN Q values")
        return q

    def act(self, observation, mask):
        self.last_q_values = self.predict(observation)
        valid = np.flatnonzero(mask)
        return int(valid[np.argmax(self.last_q_values[valid])])


def load_policies(folder, config=RLConfig()):
    policies = {}
    dims = (config.state_dim, *config.hidden_layers, config.action_size)
    shapes = {}
    for i, (n, m) in enumerate(zip(dims, dims[1:])):
        shapes[f"w_{i}"] = (n, m)
        shapes[f"b_{i}"] = (1, m)
    for node in config.agent_nodes:
        path = Path(folder) / f"agent_{node}.npz"
        meta = json.loads(path.with_suffix(".meta.json").read_text(encoding="utf-8"))
        expected = dict(agent_id=node, state_dim=config.state_dim, action_size=config.action_size,
                        hidden_layers=list(config.hidden_layers), observation_version=config.observation_version)
        for key, value in expected.items():
            if meta.get(key) != value:
                raise ValueError(f"Incompatible {path.name} metadata for {key}")
        with np.load(path, allow_pickle=False) as archive:
            if sorted(archive.files) != sorted(shapes):
                raise ValueError(f"Invalid keys in {path}")
            arrays = {}
            for key, shape in shapes.items():
                a = archive[key]
                if a.shape != shape or a.dtype.kind != "f" or not np.isfinite(a).all():
                    raise ValueError(f"Invalid {key} in {path}")
                arrays[key] = a
        policies[node] = Policy([(arrays[f"w_{i}"], arrays[f"b_{i}"]) for i in range(len(dims)-1)])
    return policies
