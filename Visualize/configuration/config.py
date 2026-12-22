"""
Central configuration for the SUMO TraCI backend.

Model numeric parameters (PCU, thresholds, detector geometry, …) come from
ParameterRegistry via model_params — do not hardcode duplicates here.
This module remains a compatibility facade for topology / publish / env wiring.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from types import MappingProxyType
from typing import Dict, List, Mapping, Optional, Tuple

from configuration.model_params import get_registry

# ── Paths ──────────────────────────────────────────────────────────
# Visualize project root (parent of configuration/)
VISUALIZE_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = VISUALIZE_DIR
SUMO_ASSET_ROOT = VISUALIZE_DIR / "Visualize"
SUMO_ASSETS_DIR = SUMO_ASSET_ROOT  # compat alias
GENERATED_ROOT = VISUALIZE_DIR / "generated"
ARTIFACT_ROOT = Path(os.getenv("SUMO_ARTIFACT_ROOT", str(VISUALIZE_DIR / "artifacts"))).expanduser().resolve()
ARTIFACTS_DIR = ARTIFACT_ROOT  # compat alias
DEFAULT_SUMO_CONFIG = SUMO_ASSET_ROOT / "intersection.sumocfg"
TOPOLOGY_CATALOG_PATH = GENERATED_ROOT / "network_topology_catalog.json"


def _load_topology_catalog() -> Dict[str, object]:
    if not TOPOLOGY_CATALOG_PATH.is_file():
        raise FileNotFoundError(
            f"Generated SUMO topology catalog not found: {TOPOLOGY_CATALOG_PATH}"
        )
    with TOPOLOGY_CATALOG_PATH.open("r", encoding="utf-8") as stream:
        catalog = json.load(stream)
    if not isinstance(catalog, dict):
        raise ValueError(f"Invalid topology catalog root: {TOPOLOGY_CATALOG_PATH}")
    return catalog


_TOPOLOGY_CATALOG = _load_topology_catalog()

VERSION = (
    (VISUALIZE_DIR / "VERSION").read_text(encoding="utf-8").splitlines()[0].split("=", 1)[-1].strip()
    if (VISUALIZE_DIR / "VERSION").exists()
    else "dev"
)

# Load frozen registry once at import (fail-fast if YAML invalid)
_REG = get_registry()

# ── Simulation / SUMO_CONFIG (env may override seed/step) ─────────
SIM_SEED = int(os.getenv("SUMO_SEED", str(_REG.get_value("sumo_config.seed.value"))))
SIM_BEGIN_SEC = int(_REG.get_value("sumo_config.sim_begin_sec.value"))
SIM_END_SEC = int(_REG.get_value("sumo_config.sim_end_sec.value"))
WARMUP_SEC = float(os.getenv("WARMUP_SEC", str(_REG.get_value("sumo_config.warmup_sec.value"))))
TIME_TO_TELEPORT = int(
    os.getenv("TIME_TO_TELEPORT", str(_REG.get_value("sumo_config.time_to_teleport.value")))
)

YELLOW_COMMITMENT_RATIO = float(_REG.threshold("yellow_commitment_position_ratio"))
BOX_OCCUPANCY_THRESHOLD = float(_REG.threshold("downstream_occupancy_threshold"))
BLOCKED_ENTRY_POSITION_RATIO = float(_REG.threshold("blocked_entry_position_ratio"))
MOTO_FRONT_ZONE_START_RATIO = float(_REG.threshold("moto_front_zone_start_ratio"))

CONTROL_API_PORT = int(os.getenv("CONTROL_API_PORT", "9090"))

# Live TraCI → WebSocket vehicle stream (Control API /ws/live)
LIVE_STREAM_ENABLED = os.getenv("LIVE_STREAM_ENABLED", "true").lower() in (
    "1",
    "true",
    "yes",
)
LIVE_STREAM_HZ = float(os.getenv("LIVE_STREAM_HZ", "10"))
LIVE_STREAM_QUEUE_SIZE = int(os.getenv("LIVE_STREAM_QUEUE_SIZE", "3"))

# ── DetectorParameters (from registry detector profile) ───────────
_DET = _REG.detector_meta()
E1_OFFSET_FROM_END_M = float(_DET["e1_offset_from_end_m"]["value"])
E2_COVER_LENGTH_M = float(_DET["e2_cover_length_m"]["value"])
E2_OUT_POS_M = float(_DET["e2_out_pos_m"]["value"])
E2_OUT_LENGTH_M = float(_DET["e2_out_length_m"]["value"])
DETECTOR_PROFILE_ID = str(_DET.get("profile_id"))
DETECTOR_GEOMETRY_VERSION = str(_DET.get("geometry_version"))
DIR_CODE = {"North": "N", "South": "S", "East": "E", "West": "W"}

# ── NGSI node metadata ─────────────────────────────────────────────
INTERSECTION_META: Dict[str, Dict[str, object]] = {
    str(node_id): {
        "name": f"OSM Intersection {node_id}",
        "lat": float(location["lat"]),
        "lng": float(location["lng"]),
        "sumo_x": float(location["x"]),
        "sumo_y": float(location["y"]),
    }
    for node_id, location in dict(_TOPOLOGY_CATALOG["node_locations"]).items()
}

DENSITY_TO_TRAFFIC_STATUS: Dict[str, str] = {
    "LOW": "LIGHT",
    "MEDIUM": "MODERATE",
    "HIGH": "HEAVY",
}

DIRECTION_TO_TRAFFIC: Dict[str, str] = {
    "North": "NORTHBOUND",
    "South": "SOUTHBOUND",
    "East": "EASTBOUND",
    "West": "WESTBOUND",
}

COLOR_TO_STATUS: Dict[str, str] = {
    "green": "GREEN",
    "yellow": "YELLOW",
    "red": "RED",
}

# ── PublishParameters / env ────────────────────────────────────────
ORION_URL = os.getenv("ORION_URL", "http://localhost:1026")
SUMO_GUI = os.getenv("SUMO_GUI", "true").lower() in ("1", "true", "yes")
SUMO_CONFIG = Path(os.getenv("SUMO_CONFIG", str(DEFAULT_SUMO_CONFIG)))
SUMO_STEP_LENGTH = float(
    os.getenv("SUMO_STEP_LENGTH", str(_REG.get_value("sumo_config.step_length.value")))
)
PUBLISH_INTERVAL = float(os.getenv("PUBLISH_INTERVAL", "1.0"))
PUBLISH_NODES = [
    n.strip()
    for n in os.getenv("PUBLISH_NODES", os.getenv("PUBLISH_NODE", "A,B,C,D,M")).split(",")
    if n.strip()
]
PUBLISH_NODE = PUBLISH_NODES[0]
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

# ── Async Orion publisher (ADR-015) ────────────────────────────────
ORION_ASYNC_PUBLISH = os.getenv("ORION_ASYNC_PUBLISH", "true").lower() in (
    "1",
    "true",
    "yes",
)
ORION_PUBLISH_QUEUE_SIZE = int(os.getenv("ORION_PUBLISH_QUEUE_SIZE", "5"))
ORION_PUBLISH_BACKPRESSURE_WARN_DEPTH = int(
    os.getenv("ORION_PUBLISH_BACKPRESSURE_WARN_DEPTH", "3")
)
ORION_PUBLISH_MAX_LAG_SEC = float(os.getenv("ORION_PUBLISH_MAX_LAG_SEC", "5"))
ORION_PUBLISH_RESUME_LAG_SEC = float(os.getenv("ORION_PUBLISH_RESUME_LAG_SEC", "2"))
ORION_PUBLISH_RESUME_MAX_DEPTH = int(os.getenv("ORION_PUBLISH_RESUME_MAX_DEPTH", "1"))
ORION_PUBLISH_WORKER_COUNT = int(os.getenv("ORION_PUBLISH_WORKER_COUNT", "1"))
ORION_PUBLISH_SHUTDOWN_TIMEOUT_SEC = float(
    os.getenv("ORION_PUBLISH_SHUTDOWN_TIMEOUT_SEC", "15")
)
ORION_PUBLISH_RETRY_MAX = int(os.getenv("ORION_PUBLISH_RETRY_MAX", "10"))
ORION_PUBLISH_RETRY_BASE_SEC = float(os.getenv("ORION_PUBLISH_RETRY_BASE_SEC", "0.5"))
ORION_PUBLISH_RETRY_SLOW_SEC = float(os.getenv("ORION_PUBLISH_RETRY_SLOW_SEC", "5"))
ORION_PUBLISH_HTTP_TIMEOUT_SEC = float(os.getenv("ORION_PUBLISH_HTTP_TIMEOUT_SEC", "5"))
# Direct Orion publisher remains available for local runs; batch is its default.
_ORION_PUBLISH_MODE_RAW = os.getenv("ORION_PUBLISH_MODE", "batch").strip().lower()
ORION_PUBLISH_MODE = (
    _ORION_PUBLISH_MODE_RAW if _ORION_PUBLISH_MODE_RAW in ("sequential", "batch") else "batch"
)
ORION_BATCH_OPTIONS = os.getenv("ORION_BATCH_OPTIONS", "update").strip().lower() or "update"
ORION_PUBLISH_BATCH_TIMEOUT_SEC = float(
    os.getenv("ORION_PUBLISH_BATCH_TIMEOUT_SEC", "10")
)
# Runtime gate initial value only (K-4.5). Mid-run: POST /control/orion-publish.
ORION_PUBLISH_ENABLED = os.getenv("ORION_PUBLISH_ENABLED", "true").lower() in (
    "1",
    "true",
    "yes",
    "on",
)

# Architecture deployment profile (none|migration|final) — validation only when set
ARCHITECTURE_PROFILE = os.getenv("ARCHITECTURE_PROFILE", "none").strip().lower() or "none"
ARCHITECTURE_LOCK_SMOKE = os.getenv("ARCHITECTURE_LOCK_SMOKE", "false").lower() in (
    "1",
    "true",
    "yes",
    "on",
)

# Projector (K-3) — defaults keep migration/K-4.5 safe (shadow ON)
PROJECTOR_SHADOW_MODE = os.getenv("PROJECTOR_SHADOW_MODE", "true").lower() in (
    "1",
    "true",
    "yes",
    "on",
)
PROJECTOR_TARGET_NAMESPACE = (
    os.getenv("PROJECTOR_TARGET_NAMESPACE", "shadow").strip().lower() or "shadow"
)
PROJECTOR_HEALTH_HOST = os.getenv("PROJECTOR_HEALTH_HOST", "0.0.0.0")
PROJECTOR_HEALTH_PORT = int(os.getenv("PROJECTOR_HEALTH_PORT", "8092"))

# Sync publish is debug-only; migration/final profiles forbid it
ORION_SYNC_PUBLISH = os.getenv("ORION_SYNC_PUBLISH", "false").lower() in (
    "1",
    "true",
    "yes",
    "on",
)

# ── Kafka dual-publish (K-2a) — default OFF until soak ─────────────
KAFKA_PUBLISH_ENABLED = os.getenv("KAFKA_PUBLISH_ENABLED", "false").lower() in (
    "1",
    "true",
    "yes",
)
KAFKA_BOOTSTRAP_SERVERS = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:29092")
KAFKA_TOPIC = os.getenv("KAFKA_TOPIC", "traffic.entity-events.v2")
V1_PUBLISH_ENABLED = os.getenv("V1_PUBLISH_ENABLED", "false").lower() in (
    "1", "true", "yes", "on",
)
V1_KAFKA_TOPIC = os.getenv("V1_KAFKA_TOPIC", "traffic.observations.v1")
V1_OUTBOX_DB = Path(os.getenv(
    "V1_OUTBOX_DB", str(ARTIFACT_ROOT / "kafka_outbox" / "v1-outbox.sqlite3"),
))
KAFKA_CLIENT_ID = os.getenv("KAFKA_CLIENT_ID", "visualize-kafka-producer")
KAFKA_PRODUCER_ID = os.getenv("KAFKA_PRODUCER_ID", "visualize-traci")
KAFKA_LINGER_MS = int(os.getenv("KAFKA_LINGER_MS", "10"))
KAFKA_DELIVERY_TIMEOUT_MS = int(os.getenv("KAFKA_DELIVERY_TIMEOUT_MS", "30000"))
KAFKA_REQUEST_TIMEOUT_MS = int(os.getenv("KAFKA_REQUEST_TIMEOUT_MS", "10000"))
KAFKA_EVIDENCE_ROOT = Path(
    os.getenv(
        "KAFKA_EVIDENCE_ROOT",
        str(ARTIFACT_ROOT / "kafka_producer_ledger"),
    )
)

# ── Kafka durable outbox (K-2b) — opt-in; supersedes K-2a produce ─
KAFKA_OUTBOX_ENABLED = os.getenv("KAFKA_OUTBOX_ENABLED", "false").lower() in (
    "1",
    "true",
    "yes",
)
KAFKA_OUTBOX_DB = Path(
    os.getenv(
        "KAFKA_OUTBOX_DB",
        str(ARTIFACT_ROOT / "kafka_outbox" / "outbox.sqlite3"),
    )
)
KAFKA_OUTBOX_MAX_IN_FLIGHT = int(os.getenv("KAFKA_OUTBOX_MAX_IN_FLIGHT", "32"))
KAFKA_OUTBOX_ACKED_RETENTION_DAYS = int(
    os.getenv("KAFKA_OUTBOX_ACKED_RETENTION_DAYS", "7")
)
KAFKA_OUTBOX_DISK_WARN_BYTES = int(
    os.getenv("KAFKA_OUTBOX_DISK_WARN_BYTES", str(512 * 1024 * 1024))
)
KAFKA_OUTBOX_DISK_FAULT_BYTES = int(
    os.getenv("KAFKA_OUTBOX_DISK_FAULT_BYTES", str(64 * 1024 * 1024))
)

# ── Run lifecycle heartbeat & reconciliation ───────────────────────
RUN_HEARTBEAT_INTERVAL_SEC = max(0.2, float(os.getenv("RUN_HEARTBEAT_INTERVAL_SEC", "5.0")))
RUN_HEARTBEAT_TIMEOUT_SEC = max(1.0, float(os.getenv("RUN_HEARTBEAT_TIMEOUT_SEC", "30.0")))
RUN_RECONCILE_INTERVAL_SEC = max(0.5, float(os.getenv("RUN_RECONCILE_INTERVAL_SEC", "10.0")))
RUN_RECONCILER_AUTOSTART = os.getenv("RUN_RECONCILER_AUTOSTART", "true").lower() in (
    "1",
    "true",
    "yes",
    "on",
)

PCU_FALLBACK = float(
    os.getenv("PCU_FALLBACK", str(_REG.export_effective_config().get("unknown_vtype_fallback_pce", 1.0)))
)
HALTING_SPEED_MS = float(
    os.getenv("HALTING_SPEED_MS", str(_REG.threshold("halting_speed_ms")))
)

# ── TopologyConfig (ADR-002/003) — structural, not model PCE ───────
LANES_PER_APPROACH = 3  # retained for external compatibility

NODE_TO_TLS: Dict[str, str] = {
    str(node_id): str(tls_id)
    for node_id, tls_id in dict(_TOPOLOGY_CATALOG["node_to_tls"]).items()
}

# A physical intersection imported from OSM can be split into several SUMO TLS
# controllers.  NODE_TO_TLS keeps one primary ID for backwards-compatible
# snapshots/detectors; NODE_TO_TLS_GROUPS lists every controller that must move
# together for that physical intersection.
NODE_TO_TLS_GROUPS: Dict[str, Tuple[str, ...]] = {
    str(node_id): tuple(str(tls_id) for tls_id in tls_ids)
    for node_id, tls_ids in dict(_TOPOLOGY_CATALOG["node_to_tls_groups"]).items()
}

# Physical controllers assigned to the virtual NS/EW axes used by the common
# four-phase agent action vocabulary.
GROUPED_TLS_AXES: Dict[str, Dict[str, Tuple[str, ...]]] = {
    str(node_id): {
        str(axis): tuple(str(tls_id) for tls_id in tls_ids)
        for axis, tls_ids in dict(axes).items()
    }
    for node_id, axes in dict(_TOPOLOGY_CATALOG["grouped_tls_axes"]).items()
}

TLS_TO_NODE: Dict[str, str] = {
    str(tls_id): str(node_id)
    for tls_id, node_id in dict(_TOPOLOGY_CATALOG["tls_to_node"]).items()
}


def tls_ids_for_node(node_id: str) -> Tuple[str, ...]:
    return NODE_TO_TLS_GROUPS.get(node_id, (NODE_TO_TLS[node_id],))

APPROACH_EDGES: Dict[str, Dict[str, str]] = {
    str(tls_id): {str(direction): str(edge_id) for direction, edge_id in dict(edges).items()}
    for tls_id, edges in dict(_TOPOLOGY_CATALOG["approach_edges"]).items()
}
SENSING_EDGES: Dict[str, Dict[str, List[str]]] = {
    str(tls_id): {str(direction): list(edges) for direction, edges in dirs.items()}
    for tls_id, dirs in _TOPOLOGY_CATALOG["sensing_edges"].items()
}


def sensing_edge_for_direction(tls_id: str, direction: str) -> str:
    """Return the upstream observation/staging edge for a selected approach."""
    return SENSING_EDGES[tls_id][direction][0]

OUTGOING_EDGES: Dict[str, List[str]] = {
    str(tls_id): [str(edge_id) for edge_id in edges]
    for tls_id, edges in dict(_TOPOLOGY_CATALOG["outgoing_edges"]).items()
}

EDGE_LANE_COUNTS: Dict[str, int] = {
    str(edge["id"]): int(edge["numLanes"])
    for edge in _TOPOLOGY_CATALOG["edges"]
}
LANE_SPEED_MPS: Dict[str, float] = {
    f"{edge['id']}_{index}": float(speed)
    for edge in _TOPOLOGY_CATALOG["edges"]
    for index, speed in enumerate(edge["laneSpeedsMps"])
}

DIRECTIONS: List[str] = ["North", "South", "East", "West"]


def directions_for_node(node_id: str) -> Tuple[str, ...]:
    """Directions that physically exist at a logical OSM intersection."""
    tls_id = NODE_TO_TLS[node_id]
    approaches = APPROACH_EDGES.get(tls_id, {})
    return tuple(direction for direction in DIRECTIONS if direction in approaches)


def approach_lane_ids(tls_id: str, direction: str) -> List[str]:
    return [lane for edge in SENSING_EDGES.get(tls_id, {}).get(direction, ())
            for lane in edge_lane_ids(edge)]


def edge_lane_ids(edge: Optional[str]) -> List[str]:
    if not edge:
        return []
    if edge not in EDGE_LANE_COUNTS:
        raise KeyError(f"Edge {edge!r} is not in the generated SUMO catalog")
    return [f"{edge}_{i}" for i in range(EDGE_LANE_COUNTS[edge])]


_LANE_MOVEMENTS: Dict[Tuple[str, int], set[str]] = {}
for _row in _TOPOLOGY_CATALOG["connections"]:
    _dir = str(_row["dir"])
    if _dir in ("l", "s", "r"):
        _key = (str(_row["from"]), int(_row["fromLane"]))
        _LANE_MOVEMENTS.setdefault(_key, set()).add(
            {"l": "left", "s": "straight", "r": "right"}[_dir]
        )


def movement_for_lane(edge: str, lane_index: int) -> str:
    movements = _LANE_MOVEMENTS.get((edge, lane_index), set())
    return next(iter(movements)) if len(movements) == 1 else "mixed"


def detector_id_e1(tls_id: str, direction: str, lane_index: int) -> str:
    return f"E1_{tls_id}_{DIR_CODE[direction]}_{lane_index}"


def detector_id_e2(tls_id: str, direction: str, lane_index: int) -> str:
    return f"E2_{tls_id}_{DIR_CODE[direction]}_{lane_index}"


def detector_id_e2_out(tls_id: str, edge: str, lane_index: int) -> str:
    return f"E2OUT_{tls_id}_{edge}_{lane_index}"


TURN_BY_OD: Dict[Tuple[str, str], str] = {
    (str(row["from"]), str(row["to"])): str(row["movement"])
    for tls_moves in _TOPOLOGY_CATALOG["movements_by_approach"].values()
    for rows in tls_moves.values() for row in rows
    if row["movement"] in ("left", "straight", "right")
}

PHASE_NAME_TO_INDEX_BY_NODE: Dict[str, Dict[str, int]] = {
    str(node): {str(name): int(index) for name, index in phases.items()}
    for node, phases in _TOPOLOGY_CATALOG["phase_name_to_index"].items()
}
PHASE_INDEX_TO_NAME_BY_NODE: Dict[str, Dict[int, str]] = {
    node: {index: name for name, index in phases.items()}
    for node, phases in PHASE_NAME_TO_INDEX_BY_NODE.items()
}

PHASE_INDEX_TO_NAME: Dict[int, str] = PHASE_INDEX_TO_NAME_BY_NODE["A"]
PHASE_NAME_TO_INDEX: Dict[str, int] = {v: k for k, v in PHASE_INDEX_TO_NAME.items()}
PHASE_SEQUENCE: List[str] = ["NS_GREEN", "NS_YELLOW", "EW_GREEN", "EW_YELLOW"]

PHASE_COLORS: Dict[str, Dict[str, str]] = {
    "NS_GREEN": {"North": "green", "South": "green", "East": "red", "West": "red"},
    "NS_YELLOW": {"North": "yellow", "South": "yellow", "East": "red", "West": "red"},
    "EW_GREEN": {"North": "red", "South": "red", "East": "green", "West": "green"},
    "EW_YELLOW": {"North": "red", "South": "red", "East": "yellow", "West": "yellow"},
}

FORCE_VIA_YELLOW: Dict[str, str] = {
    "NS_GREEN": "NS_YELLOW",
    "EW_GREEN": "EW_YELLOW",
}

DIRECTION_TO_GREEN_PHASE: Dict[str, str] = {
    "North": "NS_GREEN",
    "South": "NS_GREEN",
    "East": "EW_GREEN",
    "West": "EW_GREEN",
}

EMERGENCY_VTYPES = frozenset({"ambulance", "police", "firetruck"})

# Read-only PCU mapping from registry (compat for legacy imports)
PCU_FACTORS: Mapping[str, float] = MappingProxyType(dict(_REG.pcu_factors()))

DENSITY_THRESHOLDS_PER_DIRECTION = _REG.traffic_load_bins_direction()
DENSITY_THRESHOLDS_INTERSECTION = _REG.traffic_load_bins_intersection()

SCENARIO_IDS = (
    "construction",
    "normal",
    "peak",
    "oversaturated",
    "rain",
    "incident",
    # legacy (compat — normalized to canonical)
    "morning_peak",
    "evening_peak",
    "heavy_traffic",
    "heavy_rain",
    "accident",
    "emergency",
    "blocked_intersection",
    "spillback",
)

CANONICAL_SCENARIO_IDS = frozenset(
    {"normal", "peak", "oversaturated", "rain", "incident", "construction"}
)

# Six research selectors; the existing wire aliases remain compatible.
DASHBOARD_SCENARIOS = ("normal", "morning_peak", "evening_peak", "rain", "accident", "construction")
RESEARCH_TRAFFIC_CONDITIONS = frozenset(name.upper() for name in DASHBOARD_SCENARIOS)
DIRECTIONAL_PEAKS = ("morning_peak", "evening_peak")


def reported_scenario_id(scenario):
    """Preserve the dashboard selection while accepting legacy command aliases."""
    name = scenario.strip().lower()
    return name if name in DASHBOARD_SCENARIOS else normalize_scenario_id(name)


def condition_profiles(condition):
    name = str(condition).upper()
    if name not in RESEARCH_TRAFFIC_CONDITIONS:
        raise ValueError(f"Unknown research traffic condition {name}")
    return (name, "NONE") if name in {"NORMAL", "MORNING_PEAK", "EVENING_PEAK"} else ("NORMAL", name)

LEGACY_SCENARIO_ALIASES: Dict[str, str] = {
    "morning_peak": "peak",
    "evening_peak": "peak",
    "heavy_traffic": "peak",
    "heavy_rain": "rain",
    "accident": "incident",
    "blocked_intersection": "incident",
    "spillback": "peak",
    "emergency": "incident",
}

DEMAND_PROFILE_IDS = frozenset(
    {
        "normal",
        "peak",
        "oversaturated",
        # legacy demand ids (normalized to peak where applicable)
        "morning_peak",
        "evening_peak",
        "heavy_traffic",
    }
)

# Deterministic incident approach per node (no UI direction picker).
INCIDENT_APPROACH_BY_NODE: Dict[str, str] = {
    "A": "South",
    "B": "East",
    "C": "North",
    "D": "North",
    "M": "West",
}


def incident_approach_direction(node_id: str) -> str:
    return INCIDENT_APPROACH_BY_NODE.get(node_id, "North")

_log = logging.getLogger(__name__)


def normalize_demand_profile_id(profile_id: str) -> str:
    """Map legacy demand profile ids to canonical ids."""
    pid = profile_id.strip().lower()
    if pid in ("morning_peak", "evening_peak", "heavy_traffic"):
        return "peak"
    return pid


def normalize_scenario_id(scenario_id: str) -> str:
    """Normalize to canonical scenario id."""
    sid = scenario_id.strip().lower()
    return LEGACY_SCENARIO_ALIASES.get(sid, sid)


def is_known_scenario_id(scenario_id: str) -> bool:
    sid = normalize_scenario_id(scenario_id.strip().lower())
    return sid in CANONICAL_SCENARIO_IDS or scenario_id.strip().lower() in SCENARIO_IDS

_sc = _REG.export_effective_config().get("scenarios") or {}
SCENARIO_TRAFFIC_SCALE: Dict[str, float] = dict(_sc.get("traffic_scale") or {})
SCENARIO_SPEED_FACTOR: Dict[str, float] = dict(_sc.get("speed_factor") or {})

BASE_V_FREE_KMH = float(_REG.threshold("base_v_free_kmh"))
APPROACH_LENGTH_M = float(_REG.threshold("approach_length_m"))
K_JAM_PCU_PER_KM = float(_REG.threshold("k_jam_pcu_per_km"))
try:
    PASSENGER_CAR_LENGTH_M = float(_REG.threshold("passenger_car_length_m"))
except Exception:
    PASSENGER_CAR_LENGTH_M = 7.5

# Provenance exports
MODEL_SCHEMA_VERSION = _REG.schema_version
PCU_PROFILE_ID = _REG.profile_id
PCU_PROFILE_VERSION = _REG.profile_version
CONFIG_HASH = _REG.config_hash
GREEN_DURATION_FALLBACK = int(_REG.get_value("sumo_config.green_duration_fallback_sec.value"))
YELLOW_DURATION_FALLBACK = int(_REG.get_value("sumo_config.yellow_duration_fallback_sec.value"))


def resolve_sumo_binary(use_gui: Optional[bool] = None) -> str:
    import shutil

    gui = SUMO_GUI if use_gui is None else use_gui
    names = ["sumo-gui", "sumo-gui.exe"] if gui else ["sumo", "sumo.exe"]
    fallback = ["sumo", "sumo.exe"] if gui else []

    sumo_home = os.environ.get("SUMO_HOME", "").strip()
    candidates: List[Path] = []
    if sumo_home:
        bin_dir = Path(sumo_home) / "bin"
        for n in names + fallback:
            candidates.append(bin_dir / n)

    for n in names + fallback:
        found = shutil.which(n)
        if found:
            return found

    for c in candidates:
        if c.is_file():
            return str(c)

    raise RuntimeError(
        "SUMO binary not found. Set SUMO_HOME to your SUMO install "
        "(e.g. C:\\Program Files (x86)\\Eclipse\\Sumo) and ensure "
        "%SUMO_HOME%\\bin is on PATH, or install SUMO from https://eclipse.dev/sumo/"
    )


def ensure_sumo_tools_on_path() -> None:
    import sys

    sumo_home = os.environ.get("SUMO_HOME", "").strip()
    if not sumo_home:
        return
    tools = Path(sumo_home) / "tools"
    if tools.is_dir() and str(tools) not in sys.path:
        sys.path.insert(0, str(tools))


def density_label_intersection(total_pcu: float) -> str:
    """Traffic Load Class from sum of approach PCU counts — not PCU/km density."""
    for label, (lo, hi) in DENSITY_THRESHOLDS_INTERSECTION.items():
        if lo <= total_pcu < hi:
            return label
    return "HIGH"


def traffic_status_from_density(density: str) -> str:
    return DENSITY_TO_TRAFFIC_STATUS.get(density, "MODERATE")


def lane_length_m(traci_module, lane_id: str) -> float:
    try:
        return float(traci_module.lane.getLength(lane_id))
    except Exception:
        return APPROACH_LENGTH_M
