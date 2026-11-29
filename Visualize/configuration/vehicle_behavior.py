"""Compile per-run vehicle candidates from the existing ParameterRegistry."""
import math
from configuration.model_params import get_registry

PROFILES = {
    "legacy": (), "safe": ("safety",),
    "dimensions": ("safety", "dimensions"),
    "lateral": ("safety", "dimensions", "lateral"),
    "longitudinal": ("safety", "longitudinal"),
    "integrated": ("safety", "dimensions", "lateral", "longitudinal"),
}
CORE_TYPES = ("motorcycle", "car", "bus", "truck")


def behavior_config():
    return (get_registry().export_effective_config().get("driver_behavior") or {}).get(
        "mixed_traffic_v1", {"active_profile":"legacy"})


def compile_attributes(profile, type_id, overrides=None, sublane=True):
    cfg = behavior_config()
    if profile not in PROFILES:
        raise ValueError(f"unknown behavior profile {profile}")
    if profile != "legacy" and "safety" not in cfg:
        raise ValueError("behavior candidate is not configured in ParameterRegistry")
    result = {}
    if type_id in CORE_TYPES:
        for group in PROFILES[profile]:
            result.update(cfg[group].get("all", {}))
            result.update(cfg[group].get(type_id, {}))
        result.update((overrides or {}).get(type_id, {}))
    if not sublane:
        # LC2013 is the supported discrete-lane counterpart, not SL2015.
        result["laneChangeModel"] = "LC2013"
    for key, value in result.items():
        if isinstance(value, (int, float)) and not math.isfinite(value):
            raise ValueError(f"nonfinite {type_id}.{key}")
    if "emergencyDecel" in result and result["emergencyDecel"] < result.get("decel", 0):
        raise ValueError("emergencyDecel must be at least decel")
    return {key: str(value) for key, value in result.items()}


def apply_vehicle_behavior(root, profile, overrides=None, sublane=True):
    ids = [vt.get("id") for vt in root.findall("vType")]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate vehicle type definitions")
    for vt in root.findall("vType"):
        attrs = compile_attributes(profile, vt.get("id"), overrides, sublane)
        if "safety" in PROFILES[profile] and vt.get("id") in CORE_TYPES:
            # lcPushyGap is an alternative to lcPushy and would defeat the safe override.
            vt.attrib.pop("lcPushyGap", None)
        vt.attrib.update(attrs)
