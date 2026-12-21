"""Motor vehicles: TCCS 24:2018, F.5–F.6 (pp. 98–100) and Table 4."""
from collections import Counter
from math import isclose, sqrt

from de.gold.research import metric, number, unavailable


DELAY_METHOD = "TCCS_F5_F6_PERIOD"


def f6_queue(degree, m_max, m_tb, cycles, *, at_cycle=False):
    """F.6: mean over T (default) or estimate at cycle n_C (second table).

    All counts use the same equivalent-vehicle basis as the hourly flows.
    The >1.2 branch is distinct from the value printed for exactly 1.2.
    """
    if (not all(number(x) and x > 0 for x in (m_max, m_tb))
            or not number(degree) or degree < 0 or type(cycles) is not int or cycles < 1):
        return unavailable("F6_INVALID_INPUT")
    # Guard only conversion noise at knots, not rounded display values.
    for knot in (0.65, 0.9, 1.0, 1.2):
        if isclose(degree, knot, rel_tol=0, abs_tol=1e-12):
            degree = knot
            break
    if degree <= 0.65:
        return metric(0., branch="LOW")
    divisor = 1 if at_cycle else 2
    if degree > 1.2:
        return metric(m_max * (degree - 1) * cycles / divisor, branch="OVER_1_2")
    anchors = ((0.65, 0.), (0.9, 1 / (0.26 + m_tb / 150)),
               (1., (0.545 if at_cycle else 0.3476) * sqrt(m_max) * cycles**0.565),
               (1.2, (0.2 * m_max * cycles + 1) / divisor))
    for (lo, left), (hi, right) in zip(anchors, anchors[1:]):
        if degree == hi:
            return metric(right, branch="ANCHOR", knot=hi)
        if degree < hi:
            return metric(left + (right - left) * (degree - lo) / (hi - lo),
                          branch="INTERPOLATION", bounds=[lo, hi], queues=[left, right])
    raise AssertionError("unreachable F.6 branch")


def delay_components(cycle, green, saturation, demand, *, cycles):
    """F-21..23. Times in seconds, flows in PCU/h, queue in PCU."""
    if not all(number(v) and v > 0 for v in (cycle, green, saturation, demand)):
        return unavailable("F5_INVALID_FLOW_OR_TIMING")
    f = (green + 1) / cycle
    if not 0 < f < 1 or demand >= saturation:
        return unavailable("F5_OUTSIDE_DOMAIN")
    degree = demand / (f * saturation)  # F-36
    m_max = green * saturation / 3600  # displayed green, not effective green
    # m_tb = Q_T * C/T, where Q_T = hourly demand * T/3600.
    m_tb = demand * cycle / 3600
    queue = f6_queue(degree, m_max, m_tb, cycles)
    if queue["value"] is None:
        return queue
    last_cycle = f6_queue(degree, m_max, m_tb, cycles, at_cycle=True)
    base = cycle * (1 - f)**2 / (2 * (1 - demand / saturation))
    congestion = 3600 * queue["value"] / (f * saturation)
    return metric(base + congestion, method=DELAY_METHOD, cycles=cycles,
                  cycle_sec=cycle, green_sec=green, green_ratio=f, saturation_pcu_h=saturation,
                  demand_pcu_h=demand, demand_pcu=m_tb * cycles, m_max_pcu=m_max, m_tb_pcu=m_tb,
                  residual_pcu=queue["value"], f6=queue, last_cycle_residual_pcu=last_cycle["value"], base_sec=base,
                  congestion_sec=congestion, degree=degree)


def motor_los(delay):
    if not number(delay) or delay < 0:
        return unavailable("VALID_TCCS_MODEL_DELAY_REQUIRED")
    letter = "ABCDEF"[sum(delay > limit for limit in (20, 35, 50, 70, 100))]
    return dict(value=letter, status="AVAILABLE", reasons=[], method="TCCS_TABLE4_MOTOR",
                numerator=None, denominator=None)


def aligned_cycles(intervals, cycle, start, end, step):
    """An observation window may begin in red. Check a whole period of
    contiguous measured service per block and the actual green-end transitions.
    A SUMO transition can be observed one simulation step after the boundary.
    """
    if not number(cycle) or cycle <= 0 or not number(step) or step <= 0:
        return []
    count = round((end-start)/cycle)
    if count < 1 or not isclose(count*cycle, end-start, abs_tol=1e-6):
        return []
    rows = sorted((r for r in intervals if r["end_time"] >= start and r["start_time"] < end),
                  key=lambda r: r["start_time"])
    if not rows or rows[0]["start_time"] > start or rows[-1]["end_time"] < end:
        return []
    if any(r["signal_state"] not in {"G", "y", "r"} for r in rows):
        return []
    if any(abs(x["end_time"]-y["start_time"]) > 1e-7 for x,y in zip(rows, rows[1:])):
        return []
    # Confirm the configured period against consecutive observed onsets.
    ordered = sorted(intervals, key=lambda r:r["start_time"])
    onsets = [r["start_time"] for prev,r in zip(ordered,ordered[1:]) if r["signal_state"] == "G"
              and prev["signal_state"] in {"r", "y"} and abs(prev["end_time"]-r["start_time"]) < 1e-7
              and not r.get("left_censored") and start-cycle <= r["start_time"] <= end+step]
    if len(onsets) < 2 or any(abs(b-a-cycle) > step+1e-7 for a,b in zip(onsets,onsets[1:])):
        return []
    result = []
    for i in range(count):
        a, b = start+i*cycle, start+(i+1)*cycle
        green = sum(max(0, min(b,r["end_time"])-max(a,r["start_time"]))
                    for r in rows if r["signal_state"] == "G")
        ends = [r["end_time"] for r in rows if r["signal_state"] == "G"
                and a <= r["end_time"] < b and not r.get("right_censored")]
        if len(ends) != 1 or green <= 0 or (result and abs(green-result[0]["green_sec"]) > 1e-6):
            return []
        if not any(r["signal_state"] == "y" and abs(r["start_time"]-ends[0]) < 1e-7 for r in rows):
            return []
        result.append(dict(start=a, end=b, cycle_sec=cycle, green_sec=green, green_end=ends[0]))
    return result


def evaluate_lane(body, cycles, profile, lane):
    if not cycles or any("green_end" not in c for c in cycles):
        return unavailable("F5_FULL_PERIOD_REQUIRED")
    if body.get("unknown_scope_quality_event_count") or body.get("balance_interrupted"):
        return unavailable("F5_UNRESOLVED_BALANCE")
    inv = body.get("lane_inventory", {})
    if not {"initial","final"} <= inv.keys() or "served_balance_by_class" not in body:
        return unavailable("F5_MISSING_INVENTORY")
    # Conservation at the physical stop-line lane, including net lane changes.
    # Never split the approach total evenly or use discharge alone as demand.
    arrivals = Counter(body["served_balance_by_class"])
    arrivals.update(inv["final"])
    arrivals.subtract(inv["initial"])
    if any(n < 0 for n in arrivals.values()):
        return unavailable("F5_UNRESOLVED_BALANCE")
    factors = profile["equivalence_factors"].get(lane["design_speed_category"], {})
    def pcu(counts):
        result = 0.
        for cls, count in counts.items():
            factor = factors.get(profile["vehicle_category"].get(cls))
            if not number(factor) or factor <= 0 or not number(count) or count < 0:
                return None
            result += factor * count
        return result

    demand = pcu(arrivals)
    if demand is None or profile["design_speed"]["approval"] != "APPROVED":
        return unavailable("F5_MISSING_PCU")
    if not demand:
        return unavailable("F5_NO_ARRIVAL")
    c = cycles[0]
    if any(not isclose(x["cycle_sec"], c["cycle_sec"], abs_tol=1e-6)
           or not isclose(x["green_sec"], c["green_sec"], abs_tol=1e-6) for x in cycles):
        return unavailable("F5_FULL_PERIOD_REQUIRED")
    result = delay_components(c["cycle_sec"], c["green_sec"],
                              body["metrics"]["saturation_flow_pcu_h"]["value"],
                              demand*3600/(c["cycle_sec"]*len(cycles)), cycles=len(cycles))
    result.update(demand_method="NET_LANE_BALANCE")
    return result


def roll_up(rows, lanes):
    """Publish worst-lane delay only with complete physical lane coverage."""
    for (grain, scope), body in rows.items():
        if grain not in ("direction", "intersection", "network"):
            continue
        inputs, missing = {}, {}
        for key, lane in lanes.items():
            node = lane["intersection_id"]
            arm = node + "/" + (lane.get("approach_id") or "UNKNOWN")
            if (grain == "intersection" and node != scope) or (grain == "direction" and arm != scope):
                continue
            metrics = rows.get(("lane", key), {}).get("metrics", {})
            delay = metrics.get("model_delay_sec", {})
            if (delay.get("status") == "AVAILABLE" and delay.get("method") == DELAY_METHOD
                    and number(delay.get("value")) and delay["value"] >= 0
                    and number(delay.get("demand_pcu")) and delay["demand_pcu"] > 0):
                inputs[key] = dict(delay_sec=delay["value"], demand_pcu=delay["demand_pcu"], arm=arm)
            else:
                missing[key] = delay.get("reasons") or ["F5_QUALIFIED_LANE_REQUIRED"]
        body["los_assessment_valid_lane_count"] = len(inputs)
        body["los_assessment_expected_lane_count"] = len(inputs) + len(missing)
        if inputs:
            key = min(inputs, key=lambda k: (-inputs[k]["delay_sec"], k))
            worst = rows["lane", key]["metrics"]["model_delay_sec"]
            qualified = dict(worst, lane_id=key, lane_inputs=inputs)
        if missing or not inputs:
            reasons = ["F5_INCOMPLETE_LANE_SET", *sorted({r for codes in missing.values() for r in codes})]
            body["metrics"]["model_delay_sec"] = metric(None, status="UNAVAILABLE", reasons=reasons,
                                                         method=DELAY_METHOD, missing_lanes=missing,
                                                         qualified_lanes=qualified if inputs else None)
            body["metrics"]["los"] = unavailable("F5_INCOMPLETE_LANE_SET")
            continue
        body["metrics"]["model_delay_sec"] = qualified
        body["metrics"]["los"] = motor_los(worst["value"])
