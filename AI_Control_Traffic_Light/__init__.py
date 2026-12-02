"""Cooperative Multi-Agent DQN for adaptive traffic signal control."""
import numpy as np

# NumPy 2.x compatibility fix for older scipy/tensorflow internals
if not hasattr(np, "long"):
    np.long = int  # type: ignore[attr-defined]
if not hasattr(np, "ulong"):
    np.ulong = int  # type: ignore[attr-defined]

__version__ = "0.1.0"

