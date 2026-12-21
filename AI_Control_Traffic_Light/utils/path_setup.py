"""Ensure repo root and Visualize/ are on sys.path for SUMO backend imports."""
from __future__ import annotations

import os
import sys
import json
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Tuple

_REPO_ROOT = Path(__file__).resolve().parents[2]
_VISUALIZE_DIR = _REPO_ROOT / "Visualize"
_TOPOLOGY_CATALOG = _VISUALIZE_DIR / "generated" / "network_topology_catalog.json"


def ensure_paths() -> None:
    if "SUMO_HOME" not in os.environ:
        for candidate in ("/usr/share/sumo", "/usr/local/share/sumo"):
            if Path(candidate).is_dir():
                os.environ["SUMO_HOME"] = candidate
                break
    sumo_home = os.environ.get("SUMO_HOME")
    if sumo_home:
        tools = str(Path(sumo_home) / "tools")
        if tools not in sys.path:
            sys.path.append(tools)

    for p in (_REPO_ROOT, _VISUALIZE_DIR):
        s = str(p)
        if s not in sys.path:
            sys.path.insert(0, s)


def repo_root() -> Path:
    return _REPO_ROOT


def visualize_dir() -> Path:
    return _VISUALIZE_DIR


@lru_cache(maxsize=1)
def sumo_controlled_nodes() -> Tuple[str, ...]:
    """Return logical traffic-light nodes from the generated SUMO catalog.

    The catalog, rather than the diagram labels or a hard-coded list, is the
    source of truth for nodes that expose TraCI snapshots and can be controlled.
    """
    if not _TOPOLOGY_CATALOG.is_file():
        raise FileNotFoundError(
            f"SUMO topology catalog not found: {_TOPOLOGY_CATALOG}"
        )
    with _TOPOLOGY_CATALOG.open(encoding="utf-8") as stream:
        catalog = json.load(stream)
    node_to_tls = catalog.get("node_to_tls") if isinstance(catalog, dict) else None
    if not isinstance(node_to_tls, dict) or not node_to_tls:
        raise ValueError(f"Invalid SUMO node_to_tls catalog: {_TOPOLOGY_CATALOG}")
    return tuple(str(node_id) for node_id in node_to_tls)


def validate_sumo_controlled_nodes(node_ids: Iterable[str]) -> Tuple[str, ...]:
    """Fail before a run when an agent has no corresponding SUMO controller."""
    nodes = tuple(str(node_id) for node_id in node_ids)
    available = sumo_controlled_nodes()
    unknown = tuple(node_id for node_id in nodes if node_id not in available)
    if unknown:
        raise ValueError(
            "Agent nodes without SUMO TraCI data: "
            f"{', '.join(unknown)}. Available SUMO-controlled nodes: "
            f"{', '.join(available)}. "
            "Map only signalized nodes from Visualize/generated/"
            "network_topology_catalog.json."
        )
    duplicates = tuple(node_id for node_id in nodes if nodes.count(node_id) > 1)
    if duplicates:
        raise ValueError(
            "Duplicate agent nodes after alias normalization: "
            + ", ".join(dict.fromkeys(duplicates))
        )
    return nodes
