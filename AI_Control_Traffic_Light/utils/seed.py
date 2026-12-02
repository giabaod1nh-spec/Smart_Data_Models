"""Seed the Python/NumPy engines actually used by RL; SUMO seeds are passed separately."""
import random
import numpy as np

def set_global_seed(seed):
    random.seed(seed)
    np.random.seed(seed)
