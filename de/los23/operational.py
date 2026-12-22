"""Operational annotations. Never replace the measured LOS23 report or grade an empty lane."""
from collections import Counter
from de.gold.delay import motor_los


def annotate(window, boundaries, calculate, *, warmup_end=0):
    start, end = window["start"], window["end"]
    for lane in window["lanes"]:
        if lane["los"]:
            continue
        lid, node = lane["id"], lane["node"]
        records = [boundaries[t] for t in range(start + 60, end + 1, 60)]
        if any(r["errors"].get("*") or r["errors"].get(lid) for r in records):
            continue
        conditions = window["conditions"].get(node, [])
        if (all(lid in r.get("empty", ()) and lid not in r.get("seen", ()) for r in records)
                and set(lane["reasons"]) == {"NO_DEMAND"} and conditions
                and not set(conditions).intersection({"incident", "accident", "construction"})):
            lane["clear"] = True
            continue
        # No positive evidence of a vehicle means neither delay nor congestion
        # can be inferred from the previous minute.
        if not any(lid in r.get("seen", ()) for r in records):
            continue
        # Widen only for sample scarcity. Smoothing an out-of-domain
        # saturated flow can hide the very queue the operator needs to see.
        sparse = set(lane["reasons"]) <= {"INITIAL_QUEUE", "NO_DEMAND"}
        if sparse and end - start == 60 and len(conditions) == 1:
            for width in (120, 180, 300):
                if end < width or (start >= warmup_end and end - width < warmup_end):
                    break
                history = [boundaries[t] for t in range(end-width+60, end+1, 60)]
                if any(r["conditions"].get(node) != conditions or r["errors"].get("*")
                       or r["errors"].get(lid) for r in history):
                    break
                candidate = next(l for l in calculate(end-width, end)["lanes"] if l["id"] == lid)
                if candidate["los"]:
                    lane["estimate"] = dict(source="expanded", seconds=width,
                                            los=candidate["los"], delay=candidate["delay"])
                    break
        if "estimate" in lane:
            continue
        # A vehicle spanning multiple minutes is counted once for this period.
        losses = Counter()
        for record in records:
            losses.update(record.get("losses", {}).get(lid, {}))
        if losses and sum(losses.values()) > 0:
            delay = sum(losses.values()) / len(losses)
            lane["estimate"] = dict(source="observed", seconds=end-start, vehicles=len(losses),
                                    los=motor_los(delay)["value"], delay=delay)
