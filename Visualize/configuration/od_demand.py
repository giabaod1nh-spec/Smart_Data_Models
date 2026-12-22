"""Experimental OD conditions, not land-use observations or calibrated demand."""
import math


def normalized(weights):
    values = {str(k): float(v) for k, v in weights.items()}
    if not values or any(not math.isfinite(v) or v < 0 for v in values.values()) or sum(values.values()) <= 0:
        raise ValueError("probabilities must be finite, nonnegative and have positive mass")
    total = sum(values.values())
    return {k: v / total for k, v in values.items()}


class ODDemand:
    """Piecewise total veh/h, source allocation, movement and composition rows.

    Every source retains its existing configured destination for each movement.
    Zone A/B below are *experimental movement groups*, not residences/offices.
    Morning biases left/straight toward experimental zone A; evening reverses
    toward experimental zone B (right/straight). This is a testable hypothesis,
    not evidence of actual commute directions in this OSM map.
    """
    def __init__(self, segments, sources, vehicle_types):
        self.segments = []
        for row in segments:
            start, total = float(row["start"]), float(row["total_vph"])
            if not math.isfinite(start) or start < 0 or not math.isfinite(total) or total < 0:
                raise ValueError("invalid OD time/rate")
            allocation = normalized(row["sources"])
            if set(allocation) != set(sources):
                raise ValueError("OD source coverage differs from network sources")
            composition = normalized(row["composition"])
            if not set(composition) <= set(vehicle_types):
                raise ValueError("unknown vehicle type")
            movements = {}
            for sid in sources:
                movements[sid] = normalized(row["movements"][sid])
                if set(movements[sid]) != {d["movement"] for d in sources[sid]["destinations"]}:
                    raise ValueError("OD movements differ from configured destinations")
            if self.segments and start <= self.segments[-1]["start"]:
                raise ValueError("OD boundaries must increase")
            self.segments.append(dict(start=start, total_vph=total, sources=allocation,
                                      composition=composition, movements=movements))
        if not self.segments or self.segments[0]["start"] != 0:
            raise ValueError("OD profile must begin at zero")

    def at(self, time):
        return next(row for row in reversed(self.segments) if row["start"] <= time)

    def rate_profile(self, source, baseline, public_delta):
        return [(row["start"], max(0, row["total_vph"] * row["sources"][source] - baseline)
                 if public_delta else min(baseline, row["total_vph"] * row["sources"][source]))
                for row in self.segments]


def condition_demand(name, registry, *, total_vph=None, use_configured_peak=False):
    name = name.upper()
    if name not in ("NORMAL", "MORNING_PEAK", "EVENING_PEAK"):
        raise ValueError("Phase 01 supports NORMAL, MORNING_PEAK, EVENING_PEAK only")
    sources = registry.boundary_sources()
    composition = registry.export_effective_config()["composition"]["weights"]
    # Paired research runs retain the shared peak budget. Dashboard commands use YAML targets.
    profile = name.lower() if name == "NORMAL" or use_configured_peak else "peak"
    targets = registry.demand_profile(profile)["source_targets"]
    allocation = normalized(targets)
    total = sum(targets.values()) if total_vph is None else total_vph
    normal = {"left": .28, "straight": .42, "right": .30}
    bias = normal if name == "NORMAL" else ({"left": .65, "straight": .30, "right": .05}
                                             if name == "MORNING_PEAK" else {"left": .05, "straight": .30, "right": .65})
    if use_configured_peak and name != "NORMAL":
        bias = ({"left": .40, "straight": .45, "right": .15} if name == "MORNING_PEAK"
                else {"left": .15, "straight": .45, "right": .40})

    def distribution(source, mix):
        # The optional mixed feeders are single-movement sources. Keep the
        # existing ordering and validation for the regular network profiles.
        if getattr(registry, "profile", None) == "mixed" and len(source["destinations"]) == 1:
            return {source["destinations"][0]["movement"]: 1.0}
        return mix

    rows = [dict(start=start, total_vph=total * factor, sources=allocation,
                 composition=composition, movements={sid: distribution(src, mix) for sid, src in sources.items()})
            for start, factor, mix in ((0, 1, bias), (300, 1, bias), (900, .75, normal))]
    return ODDemand(rows, sources, composition)
