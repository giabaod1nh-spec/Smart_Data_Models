"""Closed, non-overlapping 60 s intervals and rolling five-cycle snapshots."""
from collections import defaultdict

from .model import report
from .observe import buckets


def interval_counts(before, after):
    result = defaultdict(buckets)
    for key in before.keys() | after.keys():
        first = before.get(key, buckets())
        last = after.get(key, buckets())
        for counter in ("entered", "in", "out", "served"):
            delta = last[counter].copy()
            delta.subtract(first[counter])
            if any(n < 0 for n in delta.values()):
                raise ValueError("Cumulative counter regressed")
            result[key][counter] = +delta
        result[key]["initial"] = first["final"].copy()
        result[key]["final"] = last["final"].copy()
    return result


def lane_windows(model, boundaries, errors):
    windows = []
    for end in sorted(boundaries):
        for width in (60, 300):
            start = end - width
            if start < 0 or start and start not in boundaries:
                continue
            counts = interval_counts(boundaries.get(start, {}), boundaries[end])
            data = report(model, counts, errors, width, width // 60, g14=True)
            windows.append(dict(start=start, end=end, lanes=window_lanes(data)))
    return windows


def window_lanes(data):
    """Use the same lane payload for closed live minutes and final reports."""
    return [dict(id=r["lane"], node=r["node"], approach=r["approach"],
                 los=r["los"], delay=r["delay_s"], q=r["q"], capacity=r["P"],
                 served=sum(sum(m["counts"]["served"].values()) for m in r["movements"]),
                 reasons=r["reasons"], floor=r["uses_radius_floor"], fit=r["uses_fit"],
                 g14=r.get("uses_g14", False)) for r in data["rows"]]
