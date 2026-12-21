"""Per-lane Gold calculations for the isolated, fixed-time study."""
from collections import Counter, defaultdict
from xml.etree import ElementTree as ET

from de.gold.delay import delay_components, motor_los
from de.gold.tccs import build_inventory, protected_capacity, shared_saturation, shape_points
from .engineering import extend_turn, left_study


def inventory(net, *, estimate=False, fit=False):
    estimate = estimate or fit
    data = build_inventory(net)
    if not data["profile_matches_network"] or (len(data["lanes"]), len(data["movements"])) != (23, 65):
        raise ValueError("Network does not match the registered 23-lane profile")
    root = ET.parse(net)
    shapes = {lane.get("id"): shape_points(lane.get("shape")) for lane in root.iter("lane")}
    by_tls = defaultdict(list)
    for m in data["movements"]:
        extend_turn(m, shapes[m["lane_id"]], shapes[m["outgoing_lane_id"]], estimate=estimate, fit=fit)
        by_tls[m["tls_id"]].append(m)
    for tls, movements in by_tls.items():
        junction = root.find(f"junction[@id='{tls}']")
        internal = junction.get("intLanes").split()
        requests = {int(r.get("index")): r for r in junction.findall("request")}
        # Split internal connections terminate at the LAST internal lane in intLanes.
        # SUMO request bit 0 is the rightmost bit. Never assume linkIndex == request.
        indexed = {internal.index(m["internal_lane_ids"][-1]): m for m in movements}
        if (len(indexed) != len(movements) or set(indexed) != set(range(len(internal)))
                or set(indexed) != set(requests)):
            raise ValueError(f"Ambiguous request mapping at {tls}")
        logic = root.find(f"tlLogic[@id='{tls}']")
        if logic.get("type") != "static" or float(logic.get("offset")) != 0:
            raise ValueError("Only zero-offset fixed programs are supported")
        for i, m in indexed.items():
            phases = [(p.get("state")[m["link_index"]], float(p.get("duration"))) for p in logic]
            m["phases"] = phases
            m["program"] = logic.get("programID")
            mapping = {"request_index": i, "tls_link_index": m["link_index"]}
            for key in ("foes", "response"):
                bits = requests[i].get(key)
                if len(bits) != len(indexed) or set(bits) - set("01"):
                    raise ValueError(f"Invalid {key} at {tls}")
                mapping[key] = [indexed[j]["movement_id"] for j, b in enumerate(bits[::-1]) if b == "1"]
            mapping["same_phase_priority"] = [
                other["movement_id"] for other in movements
                if other["movement_id"] in mapping["response"] and any(
                    p.get("state")[m["link_index"]] == "g"
                    and p.get("state")[other["link_index"]] == "G" for p in logic)]
            m["conflict_mapping"] = mapping
    data["radius_mode"] = "ESTIMATED_TCCS" if estimate else "STRICT_TCCS"
    if fit:
        data["radius_mode"] = "KASA_ESTIMATE"
    return data


def balance(counts):
    # Retain signed net lane transfers. Counter subtraction would discard negatives.
    net = Counter(counts["entered"])
    net.update(counts["in"])
    net.subtract(counts["out"])
    check = Counter(counts["served"])
    check.update(counts["final"])
    check.subtract(counts["initial"])
    return net, net == check and all(v >= 0 for v in net.values())


def calculate(row, cycles, *, g14=False):
    """G.14 is opt-in for mixed lanes sharing the same timed green."""
    active = [m for m in row["movements"] if m["q"] > 0]
    if not active:
        row["reasons"].append("NO_DEMAND")
        return
    demand = {m["id"]: m["q"] for m in active}
    row["q"] = sum(demand.values())
    for m in active:
        m["share"] = m["q"] / row["q"]
        if m["S"] is None:
            row["reasons"].extend(m["missing"] or ["MISSING_S"])
        if any(s == "g" for s, _ in m["phases"]) and not (m.get("f32") or {}).get("P"):
            row["reasons"].append("UTURN_METHOD" if m["dir"] == "t" else "F32_OPPOSING_FLOW")
    saturation = shared_saturation(demand, {m["id"]: m["S"] for m in active},
                                   demand_qualified=True)["value"]
    row["S"] = saturation
    if row["reasons"]:
        return
    for m in active:
        if (m.get("f32") or {}).get("P"):
            m["P"] = m["f32"]["P"]
            continue
        greens = [seconds for state, seconds in m["phases"] if state == "G"]
        if len(greens) != 1 or any(s not in "Gyr" for s, _ in m["phases"]):
            row["reasons"].append("UNSUPPORTED_GREEN")
            return
        cycle = sum(seconds for _, seconds in m["phases"])
        m["P"] = protected_capacity(m["S"], greens[0], cycle, protected=True, complete_cycle=True)["value"]
        if not m["P"]:
            row["reasons"].append("INVALID_CAPACITY")
            return
    # F.17 for qualified movement capacities (PCU/h).
    row["P"] = 1 / sum(m["share"] / m["P"] for m in active)
    permissive = [m for m in active if m.get("f32")]
    if permissive:
        if not g14 or any(m["dir"] != "l" or not m.get("opposing_candidates", {}).get("verified_for_f32")
                          or not m["f32"].get("P") or sum(s == "g" for s, _ in m["phases"]) != 1
                          or any(s not in "gyr" for s, _ in m["phases"]) for m in permissive):
            row["reasons"].append("PERMISSIVE_DELAY_METHOD_REQUIRED")
            return
    # G.14 pp.118–119 uses f*S for delay, independently of the F-17 capacity.
    windows = [[(s.upper(), t) for s, t in m["phases"]] for m in active]
    if any(w != windows[0] for w in windows):
        row["reasons"].append("DIFFERENT_SERVICE_WINDOWS")
        return
    if permissive:
        row["uses_g14"] = True
    cycle = sum(t for _, t in windows[0])
    green = next(t for state, t in windows[0] if state == "G")
    result = delay_components(cycle, green, saturation, row["q"], cycles=cycles)
    row["delay_s"] = result["value"]
    if result["value"] is None:
        row["reasons"].extend(result["reasons"])
    else:
        row["components"] = result
        row["los"] = motor_los(result["value"])["value"]


def report(data, counts, errors, seconds, cycles, *, g14=False):
    profile = data["profile"]
    rows = []
    for lane in sorted(data["lanes"], key=lambda l: (l["intersection_id"], l["lane_id"])):
        lid = lane["lane_id"]
        issues = set(errors.get(lid, ())) | set(errors.get("*", ()))
        factors = profile["equivalence_factors"].get(lane["design_speed_category"], {})
        transient, balanced = balance(counts[lid])
        if not balanced or any(transient.values()):
            issues.add("UNRESOLVED_TRANSFER")
        row = dict(node=lane["intersection_id"], approach=lane["approach_id"], lane=lid,
                   transfers=counts[lid],
                   q=None, S=None, P=None, delay_s=None, los=None, movements=[], reasons=[])
        for m in data["movements"]:
            if m["lane_id"] != lid:
                continue
            c = counts[m["movement_id"]]
            net, ok = balance(c)
            if not ok:
                issues.add("BALANCE")
            pcu = 0
            for cls, n in net.items():
                factor = factors.get(profile["vehicle_category"].get(cls))
                if not factor or profile["design_speed"]["approval"] != "APPROVED":
                    row["reasons"].append("MISSING_PCU")
                    pcu = None
                    break
                pcu += n * factor
            # A queue carried into the period can block otherwise inactive directions.
            if sum(c["initial"].values()) and not sum(net.values()):
                row["reasons"].append("INITIAL_QUEUE")
            row["movements"].append(dict(
                id=m["movement_id"], dir=m["movement_direction"], counts=c, net=net,
                q=None if pcu is None or not ok else pcu * 3600 / seconds,
                S=m["model_saturation_flow_pcu_h"], missing=m["unavailable_reasons"],
                f_r=m["f_r"], f_r_method=m["f_r_method"],
                study_fit=m.get("study_fit"), lookup_radius_m=m["turning_radius_m"],
                radius_m=m["geometry_qualification"]["estimated_radius_m"],
                conflicts=m["conflict_mapping"], phases=m["phases"]))
        row["uses_radius_floor"] = any(
            m["f_r_method"] in ("ESTIMATED_FLOOR_8M", "KASA_FLOOR_8M") and (m["q"] or 0) > 0 for m in row["movements"])
        row["uses_fit"] = any(m["study_fit"] and (m["q"] or 0) > 0 for m in row["movements"])
        row["measured"] = not issues
        # Preserve engineering blockers even when a run-level quality issue
        # prevents publishing rates or grades. Counts are diagnostic only.
        blockers = set(row["reasons"])
        for m in row["movements"]:
            if not any(n > 0 for n in m["net"].values()):
                continue
            if m["S"] is None:
                blockers.update(m["missing"] or ["MISSING_S"])
            if any(s == "g" for s, _ in m["phases"]):
                blockers.add("UTURN_METHOD" if m["dir"] == "t" else "F32_OPPOSING_FLOW")
        row["engineering_blockers"] = sorted(blockers)
        row["reasons"].extend(sorted(issues))
        if issues:
            for m in row["movements"]:
                m["q"] = None
        rows.append(row)
    left_study(rows, data)
    for row in rows:
        if not row["reasons"]:
            calculate(row, cycles, g14=g14)
            if "NO_DEMAND" in row["reasons"]:
                row["q"] = 0
            row["engineering_blockers"] = sorted(set(row["reasons"]) - {"NO_DEMAND"})
        row["reasons"] = sorted(set(row["reasons"]))
    nodes = {}
    for node in sorted({r["node"] for r in rows}):
        grades = [r["los"] for r in rows if r["node"] == node]
        nodes[node] = dict(total=len(grades), valid=sum(map(bool, grades)),
                           los=max(grades) if all(grades) else None)
    return dict(method="LOS23_FIXED_STUDY_V3",
                radius_mode="EXTENDED_STUDY" if g14 else data["radius_mode"], g14_enabled=g14, seconds=seconds, cycles=cycles,
                profile=data["parameter_profile_identity"], warnings=data["audit_warnings"],
                nodes=nodes, rows=rows, measured=sum(r["measured"] for r in rows),
                valid=sum(bool(r["los"]) for r in rows))
