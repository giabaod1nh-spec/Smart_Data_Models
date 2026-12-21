"""Qualified static TCCS inputs and analytical business calculations.

This profile is separate from controller PCE. Unapproved assumptions, ambiguous
turn geometry and unsupported engineering branches remain explicitly unavailable.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import math
import os
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

from de.gold.research import metric, number, ratio, unavailable
from de.gold.delay import aligned_cycles, evaluate_lane, motor_los, roll_up
from de.silver.analytics import digest

METHOD = "TCCS24_2018_F2_ANALYTICAL_V1"
TABLE6 = {
    "GE60": dict(motorcycle=.5,passenger=1.,light_truck=2.,small_bus=2.),
    "V30_40_50": dict(motorcycle=.25,passenger=1.,light_truck=2.5,small_bus=2.5),
    "LE20": dict(motorcycle=.15,passenger=1.,light_truck=2.5,small_bus=2.5),
}
ROOT = Path(__file__).resolve().parents[2]
INVENTORY_PATH = ROOT / "Visualize/generated/tccs_engineering_inventory.json"


def static_modules():
    # Visualize's existing tools use this package root (its topology __init__
    # imports topology.catalog by absolute name). No live simulator is imported.
    root = str(ROOT / "Visualize")
    if root not in sys.path:
        sys.path.insert(0,root)
    from topology import catalog
    from configuration.parameter_registry import ParameterRegistry
    return catalog, ParameterRegistry


def figure_lookup(curve, x):
    """Linear interpolation only inside visually qualified reference points."""
    if not number(x):
        raise ValueError("FIGURE_INPUT_UNAVAILABLE")
    low, high = curve["qualified_domain"]
    if not low <= x <= high:
        raise ValueError("OUTSIDE_QUALIFIED_FIGURE_DOMAIN")
    points = curve["points"]
    for a, b in zip(points, points[1:]):
        if a[0] <= x <= b[0]:
            return a[1] + (b[1]-a[1])*(x-a[0])/(b[0]-a[0])
    if len(points) == 1 and x == points[0][0]:
        return points[0][1]
    raise ValueError("NO_QUALIFIED_REFERENCE_SEGMENT")


def safe_figure_lookup(curve, x):
    """Structured parameter lookup returning explicit unavailable reasons without clamping."""
    meta = dict(
        reference=curve.get("reference"),
        physical_meaning=curve.get("physical_meaning"),
        input_unit=curve.get("input_unit"),
        output_unit=curve.get("output_unit"),
        qualified_domain=curve.get("qualified_domain"),
        interpolation_method=curve.get("interpolation_method") or curve.get("method"),
        out_of_domain_behavior=curve.get("out_of_domain_behavior", "RETURN_UNAVAILABLE_NO_CLAMP_NO_EXTRAPOLATION"),
        provenance=curve.get("provenance"),
        engineering_parameter_version=curve.get("engineering_parameter_version"),
    )
    if x is None or not number(x):
        return dict(value=None, status="UNAVAILABLE", reason="FIGURE_INPUT_MISSING_OR_NON_FINITE", **meta)
    try:
        val = figure_lookup(curve, x)
        return dict(value=val, status="AVAILABLE", reason=None, **meta)
    except ValueError as exc:
        return dict(value=None, status="UNAVAILABLE", reason=str(exc), **meta)


def validate_profile(profile):
    """Fail closed on changes requiring renewed scientific qualification."""
    if profile.get("method") != METHOD or profile.get("equivalence_factors") != TABLE6:
        raise ValueError("TCCS_METHOD_OR_TABLE6_FACTORS_DIFFER_FROM_VERIFIED_STANDARD")
    mapping = dict(motorcycle="motorcycle",car="passenger",passenger="passenger",truck="light_truck",bus="small_bus")
    if profile.get("vehicle_category") != mapping:
        raise ValueError("VEHICLE_MAPPING_DIFFERS_FROM_APPROVED_RESEARCH_CLASSIFICATION")
    for section in ("design_speed","flat_gradient"):
        if profile[section].get("approval") not in {"PENDING","APPROVED"}:
            raise ValueError("UNKNOWN_PARAMETER_APPROVAL_STATE")
        if profile[section]["approval"]=="APPROVED" and not all(profile[section].get(k) for k in ("approved_on","approval_source")):
            raise ValueError("EXPLICIT_PARAMETER_APPROVAL_PROVENANCE_REQUIRED")
    for p in profile["design_speed"]["by_road_type"].values():
        speed=p["speed_kmh"]
        category="GE60" if number(speed) and speed>=60 else "V30_40_50" if speed in (30,40,50) else "LE20" if number(speed) and 0<speed<=20 else None
        if category is None or p["category"]!=category:
            raise ValueError("DESIGN_SPEED_CATEGORY_NOT_COVERED_BY_TABLE6")


def analytical_saturation(f_b, f_r, f_d):
    if not all(number(x) and x > 0 for x in (f_b, f_r, f_d)):
        raise ValueError("QUALIFIED_POSITIVE_F2_FACTORS_REQUIRED")
    f1, f2 = max(f_b, f_r, f_d), min(1., f_d)
    headway = f1*f2*1.8
    return dict(f_1=f1, f_2=f2, saturation_headway_sec=headway,
                model_saturation_flow_pcu_h=3600/headway)


def shared_saturation(demand, saturation, *, demand_qualified=False):
    if not demand_qualified:
        return unavailable("RELIABLE_MOVEMENT_ARRIVAL_DEMAND_PROPORTIONS_REQUIRED")
    if set(demand) != set(saturation) or not demand or any(
            not number(q) or q < 0 or not number(saturation[k]) or saturation[k] <= 0
            for k,q in demand.items()):
        return unavailable("INCOMPATIBLE_OR_MISSING_MOVEMENT_Q_AND_S")
    total = sum(demand.values())
    if not total:
        return unavailable("ZERO_MOVEMENT_DEMAND_PROPORTIONS_UNDEFINED", "NOT_APPLICABLE")
    denominator = sum(q/total/saturation[k] for k,q in demand.items())
    return metric(1/denominator, numerator=1, denominator=denominator, method="TCCS_F3_DEMAND_WEIGHTED_HARMONIC")


def protected_capacity(saturation, green, cycle, *, protected=False, complete_cycle=False):
    if not protected or not complete_cycle:
        return unavailable("F11_REQUIRES_PROTECTED_MOVEMENT_AND_COMPLETE_APPLICABLE_CYCLE")
    if not all(number(x) and x > 0 for x in (saturation, green, cycle)):
        return unavailable("VALID_S_AND_GREEN_CYCLE_REQUIRED")
    effective = green+1
    if effective > cycle:
        return unavailable("EFFECTIVE_GREEN_EXCEEDS_CYCLE")
    return metric(saturation*effective/cycle, numerator=saturation*effective, denominator=cycle,
                  effective_green_sec=effective, effective_green_ratio=effective/cycle, method="TCCS_F11")


def saturation_degree(arrival, capacity, *, compatible=False):
    if not compatible or not number(arrival) or arrival < 0 or not number(capacity) or capacity <= 0:
        return unavailable("VALID_COMPATIBLE_ARRIVAL_DEMAND_AND_CAPACITY_REQUIRED")
    return ratio(arrival,capacity,method="TCCS_F36_Q_OVER_P")


def completed_green_episodes(intervals):
    """Streaming physical-link green episodes: G↔g does not end service.

    Input is ordered by original interval end (canonical Silver order). A next
    contiguous non-green interval proves a real end. Censored/gapped starts are
    excluded; identical connection copies of one physical link are deduplicated.
    """
    active, previous, copies = {}, {}, {}
    for r in intervals:
        key = (r["tls_id"],r["link_index"])
        identity = (r["start_time"],r["end_time"],r["signal_state"])
        if copies.get(key) == identity:
            continue
        copies[key] = identity
        old = previous.get(key)
        contiguous = old is not None and math.isclose(old["end_time"],r["start_time"],abs_tol=1e-7)
        if r["signal_state"] in {"G","g"}:
            if key not in active or not contiguous:
                active[key] = dict(start=r["start_time"], valid=not r.get("left_censored") and (old is None or contiguous),
                                   protected_sec=0.,permissive_sec=0.,movements=set())
            episode = active[key]
            episode["valid"] &= not r.get("left_censored") and not r.get("right_censored")
            episode["protected_sec" if r["signal_state"]=="G" else "permissive_sec"] += r["end_time"]-r["start_time"]
            episode["movements"].add(r.get("movement_id"))
        elif key in active:
            episode = active.pop(key)
            if contiguous and episode["valid"]:
                yield dict(tls_id=key[0],link_index=key[1],start_time=episode["start"],
                    end_time=r["start_time"],protected_sec=episode["protected_sec"],
                    permissive_sec=episode["permissive_sec"],movement_id=old.get("movement_id"),
                    intersection_id=old.get("intersection_id",old.get("_intersection")),
                    approach_id=old.get("approach_id",old.get("_approach")),lane_id=old["lane_id"])
        previous[key] = r


def applicable_fixed_cycles(intervals, program_cycle, *, start, end):
    """Complete protected cycles between measured green onsets, within the window.

    A final green ending inside a window does not prove the rest of its cycle.
    Adaptive/nonperiodic programs have no accepted program_cycle and are refused.
    """
    if not number(program_cycle) or program_cycle <= 0:
        return []
    rows = sorted(intervals,key=lambda r:(r["start_time"],r["end_time"]))
    if any(r["signal_state"]=="g" for r in rows):
        return []
    onsets = []
    for a,b in zip(rows,rows[1:]):
        if (a["signal_state"] not in {"G","g"} and b["signal_state"]=="G" and
                not b.get("left_censored") and math.isclose(a["end_time"],b["start_time"],abs_tol=1e-7)):
            onsets.append(b["start_time"])
    cycles = []
    for a,b in zip(onsets,onsets[1:]):
        if a < start or b > end or not math.isclose(b-a,program_cycle,abs_tol=1e-6):
            continue
        pieces = [r for r in rows if r["end_time"]>a and r["start_time"]<b]
        observed = sum(min(b,r["end_time"])-max(a,r["start_time"]) for r in pieces)
        if not math.isclose(observed,b-a,abs_tol=1e-7):
            continue
        if any(x["end_time"]>y["start_time"]+1e-7 for x,y in zip(pieces,pieces[1:])):
            continue
        green = sum(min(b,r["end_time"])-max(a,r["start_time"]) for r in pieces if r["signal_state"]=="G")
        cycles.append(dict(start=a,end=b,green_sec=green,cycle_sec=b-a))
    return cycles


def active_network_path():
    catalog, _ = static_modules()
    configured = os.environ.get("SUMO_CONFIG")
    if not configured:
        return catalog.DEFAULT_NET_PATH
    config = Path(configured).resolve()
    element = ET.parse(config).getroot().find("input/net-file")
    if element is None:
        raise ValueError("active SUMO configuration has no net-file")
    return (config.parent / element.get("value")).resolve()


def shape_points(text):
    return [list(map(float,p.split(","))) for p in text.split()] if text else []


def path_radii(points):
    """Diagnostic three-point circumradii of a polygonal vehicle-path centerline.

    This is neither a surveyed curb radius nor an automatically qualified TCCS r.
    No regression/curve-fitting framework or inference of an absent elevation.
    """
    result = []
    for a,b,c in zip(points,points[1:],points[2:]):
        ab,bc,ac = math.dist(a[:2],b[:2]),math.dist(b[:2],c[:2]),math.dist(a[:2],c[:2])
        cross = abs((b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]))
        if ab and bc and cross > 1e-10:
            result.append(ab*bc*ac/(2*cross))
    return result


def kasa_circle_fit(points):
    """Deterministic algebraic least-squares circle fit (Kasa) on 2D points.

    Returns (radius_m, rms_error_m, max_error_m) or (None, None, None) if degenerate.
    """
    n = len(points)
    if n < 3:
        return None, None, None
    mx = sum(p[0] for p in points) / n
    my = sum(p[1] for p in points) / n
    u = [p[0] - mx for p in points]
    v = [p[1] - my for p in points]
    suu = sum(ui * ui for ui in u)
    svv = sum(vi * vi for vi in v)
    suv = sum(ui * vi for ui, vi in zip(u, v))
    det = suu * svv - suv * suv
    if abs(det) < 1e-12:
        return None, None, None
    rhs1 = 0.5 * sum(ui * (ui * ui + vi * vi) for ui, vi in zip(u, v))
    rhs2 = 0.5 * sum(vi * (ui * ui + vi * vi) for ui, vi in zip(u, v))
    uc = (rhs1 * svv - rhs2 * suv) / det
    vc = (suu * rhs2 - suv * rhs1) / det
    r_sq = uc * uc + vc * vc + (suu + svv) / n
    if r_sq <= 0:
        return None, None, None
    radius = math.sqrt(r_sq)
    errs = [abs(math.hypot(ui - uc, vi - vc) - radius) for ui, vi in zip(u, v)]
    rms = math.sqrt(sum(e * e for e in errs) / n)
    return radius, rms, max(errs)


def turning_arc_metrics(points):
    """Total arc length [m], cumulative deflection [deg], L/dtheta, and chord radius [m]."""
    if len(points) < 3:
        return dict(arc_length_m=0.0, deflection_angle_deg=0.0, curvature_radius_m=None, chord_radius_m=None)
    segs = []
    for a, b in zip(points, points[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        if length > 1e-9:
            segs.append((length, math.atan2(dy, dx)))
    total_len = sum(s[0] for s in segs)
    if len(segs) < 2:
        return dict(arc_length_m=total_len, deflection_angle_deg=0.0, curvature_radius_m=None, chord_radius_m=None)
    dtheta = 0.0
    for (_, a1), (_, a2) in zip(segs, segs[1:]):
        diff = (a2 - a1 + math.pi) % (2 * math.pi) - math.pi
        dtheta += abs(diff)
    r_curv = total_len / dtheta if dtheta > 1e-6 else None
    chord = math.dist(points[0][:2], points[-1][:2])
    r_chord = chord / (2 * math.sin(dtheta / 2)) if 1e-6 < dtheta < math.pi - 1e-4 else None
    return dict(arc_length_m=round(total_len, 4), deflection_angle_deg=round(math.degrees(dtheta), 2),
                curvature_radius_m=round(r_curv, 4) if r_curv is not None else None,
                chord_radius_m=round(r_chord, 4) if r_chord is not None else None)


def _unit_vec(p1, p2):
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    length = math.hypot(dx, dy)
    return (dx / length, dy / length) if length > 1e-9 else None


def tangent_inscribed_arc(in_points, out_points, internal_points=None):
    """Method B: exact circular arc tangent to incoming/outgoing lane end-tangents.

    Uses the incoming stop-line endpoint P_in and outgoing entry endpoint P_out as
    boundary tangent constraints: s1 = |V - P_in|, s2 = |P_out - V|, and
    R_inscribed = min(s1, s2) / tan(dtheta / 2). Also measures radial deviation
    between the inscribed circular arc and the SUMO internal polyline when supplied.
    """
    if not in_points or len(in_points) < 2 or not out_points or len(out_points) < 2:
        return None
    t_in = _unit_vec(in_points[-2][:2], in_points[-1][:2])
    t_out = _unit_vec(out_points[0][:2], out_points[1][:2])
    if t_in is None or t_out is None:
        return None
    dot = max(-1.0, min(1.0, t_in[0] * t_out[0] + t_in[1] * t_out[1]))
    dtheta = math.acos(dot)
    det = t_in[0] * t_out[1] - t_in[1] * t_out[0]
    if abs(det) < 1e-9 or dtheta < 1e-4 or dtheta > math.pi - 1e-4:
        return None
    p_in, p_out = in_points[-1][:2], out_points[0][:2]
    dx, dy = p_out[0] - p_in[0], p_out[1] - p_in[1]
    s1 = (dx * t_out[1] - dy * t_out[0]) / det
    s2 = (t_in[0] * dy - t_in[1] * dx) / det
    if s1 <= 0 or s2 <= 0:
        return None
    s_min = min(s1, s2)
    r_inscr = s_min / math.tan(dtheta / 2.0)
    vx, vy = p_in[0] + s1 * t_in[0], p_in[1] + s1 * t_in[1]
    t1x, t1y = vx - s_min * t_in[0], vy - s_min * t_in[1]
    sign = 1.0 if det > 0 else -1.0
    cx, cy = t1x + r_inscr * (-sign * t_in[1]), t1y + r_inscr * (sign * t_in[0])
    rms_dev = max_dev = None
    if internal_points:
        devs = [abs(math.hypot(p[0] - cx, p[1] - cy) - r_inscr) for p in internal_points]
        rms_dev = round(math.sqrt(sum(d * d for d in devs) / len(devs)), 4)
        max_dev = round(max(devs), 4)
    return dict(
        r_inscribed_m=round(r_inscr, 4),
        s1_m=round(s1, 4),
        s2_m=round(s2, 4),
        tangent_asymmetry_m=round(abs(s1 - s2), 4),
        tangent_deflection_deg=round(math.degrees(dtheta), 2),
        arc_to_polyline_rms_m=rms_dev,
        arc_to_polyline_max_m=max_dev,
    )


def qualify_turning_geometry(direction, points, *, in_points=None, out_points=None,
                             figure_domain=(8.0, 34.0), max_asymmetry_m=0.50,
                             max_arc_deviation_m=0.60):
    """Deterministic Phase 02 turning-geometry qualification without clamping or extrapolation.

    Uses Method B (tangent-constrained inscribed circular arc from incoming/outgoing
    lane centerlines) when incoming/outgoing alignments are supplied and pass strict
    symmetry, trajectory-agreement, and Figure 38 domain gates. Retains Kasa circle
    fit diagnostics for comparison.
    """
    if direction == "s":
        return dict(
            radius_estimation_method="NONE_STRAIGHT_MOVEMENT",
            radius_definition="STRAIGHT_NO_TURN",
            geometry_source="NETWORK_EXPLICIT",
            qualified_radius_m=None,
            estimated_radius_m=None,
            kasa_radius_m=None,
            fit_rms_error_m=None,
            fit_max_error_m=None,
            tangent_arc=None,
            arc_length_m=None,
            deflection_angle_deg=None,
            curvature_radius_m=None,
            chord_radius_m=None,
            geometry_quality="NOT_APPLICABLE_STRAIGHT",
            geometry_qualification_status="QUALIFIED",
            geometry_unavailable_reason=None,
        )
    r_kasa, rms, maxe = kasa_circle_fit(points)
    arc = turning_arc_metrics(points)
    tb = tangent_inscribed_arc(in_points, out_points, points) if (in_points and out_points) else None
    if direction == "t":
        return dict(
            radius_estimation_method="KASA_CIRCLE_FIT_INTERNAL_CENTERLINE",
            radius_definition="UNSUPPORTED_UTURN",
            geometry_source="SUMO_INTERNAL_POLYLINE",
            qualified_radius_m=None,
            estimated_radius_m=round(r_kasa, 4) if r_kasa is not None else None,
            kasa_radius_m=round(r_kasa, 4) if r_kasa is not None else None,
            fit_rms_error_m=round(rms, 4) if rms is not None else None,
            fit_max_error_m=round(maxe, 4) if maxe is not None else None,
            tangent_arc=tb,
            **arc,
            geometry_quality="SYNTHETIC_INTERNAL_CENTERLINE",
            geometry_qualification_status="UNSUPPORTED_MOVEMENT_TYPE",
            geometry_unavailable_reason="TCCS_FIG38_DOES_NOT_COVER_UTURN_MOVEMENTS",
        )
    low, high = figure_domain
    if tb is not None:
        r_est = tb["r_inscribed_m"]
        asym = tb["tangent_asymmetry_m"]
        max_dev = tb["arc_to_polyline_max_m"]
        if not (low <= r_est <= high):
            status = "RADIUS_OUT_OF_DOMAIN"
            reason = "TANGENT_INSCRIBED_RADIUS_OUTSIDE_TCCS_FIG38_DOMAIN"
            qual_r = None
            quality = "OUT_OF_DOMAIN_TANGENT_ARC"
        elif asym > max_asymmetry_m:
            status = "RADIUS_DEFINITION_MISMATCH"
            reason = "ASYMMETRIC_NON_CIRCULAR_TURN_EXCEEDS_SYMMETRY_GATE"
            qual_r = None
            quality = "ASYMMETRIC_TANGENT_ARC"
        elif max_dev is not None and max_dev > max_arc_deviation_m:
            status = "RADIUS_DEFINITION_MISMATCH"
            reason = "INSCRIBED_ARC_EXCEEDS_TRAJECTORY_AGREEMENT_GATE"
            qual_r = None
            quality = "POOR_TRAJECTORY_AGREEMENT"
        else:
            status = "QUALIFIED"
            reason = None
            qual_r = r_est
            quality = "QUALIFIED_SYMMETRIC_TANGENT_ARC"
        return dict(
            radius_estimation_method="TANGENT_CONSTRAINED_INSCRIBED_ARC",
            radius_definition="LANE_CENTERLINE_TANGENT_INSCRIBED_ARC",
            geometry_source="SUMO_INCOMING_OUTGOING_LANE_TANGENTS",
            qualified_radius_m=qual_r,
            estimated_radius_m=r_est,
            kasa_radius_m=round(r_kasa, 4) if r_kasa is not None else None,
            fit_rms_error_m=round(rms, 4) if rms is not None else None,
            fit_max_error_m=round(maxe, 4) if maxe is not None else None,
            tangent_arc=tb,
            **arc,
            geometry_quality=quality,
            geometry_qualification_status=status,
            geometry_unavailable_reason=reason,
        )
    # Fallback when incoming/outgoing lane tangents are not supplied (e.g., isolated polyline test)
    if r_kasa is None or len(points) < 3:
        return dict(
            radius_estimation_method="KASA_CIRCLE_FIT_INTERNAL_CENTERLINE",
            radius_definition="INSUFFICIENT_GEOMETRY",
            geometry_source="SUMO_INTERNAL_POLYLINE",
            qualified_radius_m=None,
            estimated_radius_m=None,
            kasa_radius_m=None,
            fit_rms_error_m=None,
            fit_max_error_m=None,
            tangent_arc=None,
            **arc,
            geometry_quality="INSUFFICIENT_POLYLINE_POINTS",
            geometry_qualification_status="INSUFFICIENT_GEOMETRY",
            geometry_unavailable_reason="INSUFFICIENT_INTERNAL_POLYLINE_GEOMETRY",
        )
    quality = "HIGH_FIT_SYNTHETIC_CENTERLINE" if rms <= 0.10 else "LOW_CIRCULARITY_SYNTHETIC_CENTERLINE"
    if not (low <= r_kasa <= high):
        status = "RADIUS_OUT_OF_DOMAIN"
        reason = "ESTIMATED_INTERNAL_CENTERLINE_RADIUS_OUTSIDE_TCCS_FIG38_DOMAIN"
    else:
        status = "RADIUS_DEFINITION_MISMATCH"
        reason = "SYNTHETIC_SUMO_INTERNAL_CENTERLINE_NOT_QUALIFIED_AS_TCCS_VEHICLE_TURNING_RADIUS"
    return dict(
        radius_estimation_method="KASA_CIRCLE_FIT_INTERNAL_CENTERLINE",
        radius_definition="SYNTHETIC_INTERNAL_CENTERLINE",
        geometry_source="SUMO_INTERNAL_POLYLINE",
        qualified_radius_m=None,
        estimated_radius_m=round(r_kasa, 4),
        kasa_radius_m=round(r_kasa, 4),
        fit_rms_error_m=round(rms, 4),
        fit_max_error_m=round(maxe, 4),
        tangent_arc=None,
        **arc,
        geometry_quality=quality,
        geometry_qualification_status=status,
        geometry_unavailable_reason=reason,
    )


def build_conflict_mapping(catalog, geometry):
    """Deterministic mapping of SUMO junction <request> foes/response to TCCS F.3.2 streams.

    Never assumes junction request indices equal TLS link indices without verification.
    Separates geometric foes, priority movements, same-phase priority conflicts, and
    TCCS F.3.2 opposing protected ('G') straight/right traffic streams (q_0).
    """
    requests_by_junction = (geometry or {}).get("junction_requests") or {}
    tls_to_node = catalog.get("tls_to_node") or {}
    programs = catalog.get("signal_programs") or {}
    conns_by_tls = defaultdict(dict)
    for c in catalog.get("connections") or ():
        tl = c.get("tl")
        idx = c.get("linkIndex")
        if tl in tls_to_node and idx is not None:
            lane_id = f"{c['from']}_{c['fromLane']}"
            mid = f"{tl}/{lane_id}>{c['to']}_{c['toLane']}/{c['dir']}"
            conns_by_tls[tl][idx] = dict(c, lane_id=lane_id, movement_id=mid)

    mapping = {}
    for tl, by_idx in conns_by_tls.items():
        reqs = requests_by_junction.get(tl) or []
        req_by_idx = {r["index"]: r for r in reqs}
        n_req = len(reqs)
        verified_alignment = bool(reqs) and set(req_by_idx) == set(by_idx)
        tl_programs = programs.get(tl) or []
        phases = tl_programs[0].get("phases", []) if tl_programs else []
        for idx, c in by_idx.items():
            mid = c["movement_id"]
            if not verified_alignment or idx not in req_by_idx:
                mapping[mid] = dict(
                    junction_id=tl,
                    request_index=idx if idx in req_by_idx else None,
                    tls_link_index=idx,
                    request_index_verified_equal_to_link_index=False,
                    geometric_foe_movements=[],
                    priority_movements=[],
                    same_phase_priority_movements=[],
                    tccs_f32_opposing_movements=[],
                    tccs_f32_opposing_lanes=[],
                    tccs_f32_opposing_lane_count=0,
                    conflict_mapping_status="UNVERIFIED_REQUEST_TO_LINK_ALIGNMENT",
                )
                continue
            req = req_by_idx[idx]
            foes_bits = req.get("foes") or ""
            resp_bits = req.get("response") or ""
            if len(foes_bits) != n_req or len(resp_bits) != n_req:
                mapping[mid] = dict(
                    junction_id=tl, request_index=idx, tls_link_index=idx,
                    request_index_verified_equal_to_link_index=False,
                    geometric_foe_movements=[], priority_movements=[],
                    same_phase_priority_movements=[], tccs_f32_opposing_movements=[],
                    tccs_f32_opposing_lanes=[], tccs_f32_opposing_lane_count=0,
                    conflict_mapping_status="INVALID_REQUEST_BITMASK_LENGTH",
                )
                continue
            # SUMO request bitstrings are right-to-left (LSB = index 0).
            foe_idxs = [i for i in range(n_req) if foes_bits[n_req - 1 - i] == "1" and i in by_idx]
            resp_idxs = [i for i in range(n_req) if resp_bits[n_req - 1 - i] == "1" and i in by_idx]
            g_phases = [pi for pi, p in enumerate(phases) if idx < len(p["state"]) and p["state"][idx] == "g"]
            same_phase_prio = [
                i for i in resp_idxs
                if any(i < len(phases[pi]["state"]) and phases[pi]["state"][i] in ("G", "g") for pi in g_phases)
            ]
            # TCCS F.3.2 q_0: opposing protected ('G') straight/right streams active in the same phase.
            f32_opposing = [
                i for i in resp_idxs
                if by_idx[i]["dir"] in ("s", "r")
                and any(i < len(phases[pi]["state"]) and phases[pi]["state"][i] == "G" for pi in g_phases)
            ]
            opposing_lanes = sorted({by_idx[i]["lane_id"] for i in f32_opposing})
            mapping[mid] = dict(
                junction_id=tl,
                request_index=idx,
                tls_link_index=idx,
                request_index_verified_equal_to_link_index=True,
                geometric_foe_movements=[by_idx[i]["movement_id"] for i in foe_idxs],
                priority_movements=[by_idx[i]["movement_id"] for i in resp_idxs],
                same_phase_priority_movements=[by_idx[i]["movement_id"] for i in same_phase_prio],
                tccs_f32_opposing_movements=[by_idx[i]["movement_id"] for i in f32_opposing],
                tccs_f32_opposing_lanes=opposing_lanes,
                tccs_f32_opposing_lane_count=len(opposing_lanes),
                conflict_mapping_status="VERIFIED",
            )
    return mapping


def build_inventory(net_path=None, *, profile=None):
    topology, ParameterRegistry = static_modules()
    from contracts.topology.v1_digest import topology_digest
    net_path = Path(net_path or active_network_path()).resolve()
    profile = profile if profile is not None else ParameterRegistry.load().tccs_engineering()
    validate_profile(profile)
    catalog = topology.build_catalog(net_path)
    geometry = topology.parse_net(net_path,include_geometry=True)["geometry"]
    network_hash = hashlib.sha256(net_path.read_bytes()).hexdigest()
    actual_digest = topology_digest(catalog)
    bound = network_hash == profile.get("network_sha256") and actual_digest == profile.get("topology_digest")
    selected = [c for c in catalog["connections"] if c["tl"] in catalog["tls_to_node"]]
    by_lane = defaultdict(list)
    for c in selected:
        by_lane[f"{c['from']}_{c['fromLane']}"].append(c)
    lane_rows, movements = [], []
    figures = profile["figures"]
    conflicts = build_conflict_mapping(catalog, geometry)
    turn_domain = tuple(figures["turning_radius"]["qualified_domain"])
    for lane_id,connections in sorted(by_lane.items()):
        raw = geometry["lanes"][lane_id]
        edge = geometry["edges"][connections[0]["from"]]
        points = shape_points(raw.get("shape"))
        explicit = raw.get("width")
        # Compiled SUMO net: an omitted lane width uses SUMO_const_laneWidth=3.2.
        width = float(explicit) if explicit is not None else 3.2
        b_source = "NETWORK_EXPLICIT" if explicit is not None else "NETWORK_DEFAULT"
        node = catalog["tls_to_node"][connections[0]["tl"]]
        approach = next((a for a,e in catalog["approach_edges"][connections[0]["tl"]].items()
                         if e == connections[0]["from"]), None)
        design = profile["design_speed"]
        candidate = design["by_road_type"].get(edge.get("type"),{})
        category = candidate.get("category") if bound and design["approval"] == "APPROVED" else None
        gradient, g_source = None, "UNAVAILABLE"
        if points and all(len(p) == 3 for p in points):
            length = sum(math.dist(a[:2],b[:2]) for a,b in zip(points,points[1:]))
            if length:
                gradient = 100*(points[-1][2]-points[0][2])/length
                g_source = "NETWORK_EXPLICIT"
        elif bound and profile["flat_gradient"]["approval"] == "APPROVED":
            gradient = profile["flat_gradient"]["value_pct"]
            g_source = "MODEL_ASSUMPTION"
        reasons = []
        try: fb = figure_lookup(figures["lane_width"],width)
        except ValueError as exc: fb = None; reasons.append("LANE_WIDTH_"+str(exc))
        try: fd = figure_lookup(figures["gradient"],gradient)
        except ValueError as exc: fd = None; reasons.append("GRADIENT_"+str(exc))
        if not bound: reasons.append("PROFILE_NETWORK_TOPOLOGY_IDENTITY_MISMATCH")
        row = dict(intersection_id=node,approach_id=approach,tls_id=connections[0]["tl"],lane_id=lane_id,
            edge_id=connections[0]["from"],road_type=edge.get("type"),road_classification_source="NETWORK_EXPLICIT",
            osm_original_tags=edge.get("params",{}),original_osm_source_available=False,
            lane_width_m=width,lane_width_source=b_source,lane_length_m=float(raw["length"]),
            lane_speed_limit_mps=float(raw["speed"]),lane_shape=points,
            lane_geometry_source="NETWORK_EXPLICIT",elevation_available=bool(points and all(len(p)==3 for p in points)),
            gradient_pct=gradient,gradient_source=g_source,design_speed_category=category,
            design_speed_source="MODEL_ASSUMPTION" if category else "UNAVAILABLE",
            proposed_design_speed=candidate, f_b=fb,f_d=fd,shared_lane=len(connections)>1,
            controlled_movement_count=len(connections),parameter_profile=profile["profile_id"],
            parameter_source=dict(width=b_source,gradient=g_source,design_speed="MODEL_ASSUMPTION" if category else "UNAVAILABLE"),
            unavailable_reasons=reasons)
        lane_rows.append(row)
        for c in connections:
            # Follow generated split internal connections rather than using only the first via.
            internal, path, current, seen = [], [], c.get("via"), set()
            while current and current not in seen:
                seen.add(current); internal.append(current)
                points_ = shape_points(geometry["lanes"].get(current,{}).get("shape"))
                path.extend(points_[1:] if path and points_ and path[-1] == points_[0] else points_)
                onward = [x for x in catalog["connections"] if f"{x['from']}_{x['fromLane']}" == current
                          and x["to"] == c["to"] and x["toLane"] == c["toLane"]]
                current = onward[0].get("via") if len(onward) == 1 else None
            radii = path_radii(path)
            out_lane_id = f"{c['to']}_{c['toLane']}"
            out_points = shape_points(geometry["lanes"].get(out_lane_id, {}).get("shape"))
            recon_cfg = profile.get("turning_radius_reconstruction") or {}
            geom_qual = qualify_turning_geometry(
                c["dir"], path, in_points=points, out_points=out_points,
                figure_domain=turn_domain,
                max_asymmetry_m=float(recon_cfg.get("max_tangent_asymmetry_m", 0.50)),
                max_arc_deviation_m=float(recon_cfg.get("max_arc_to_polyline_deviation_m", 0.60)),
            )
            issues = list(reasons)
            turning_radius_m = None
            turning_radius_source = "UNAVAILABLE"
            f_r_method = None
            if c["dir"] == "s":
                fr = 1.0
                f_r_method = "STRAIGHT_MOVEMENT_NO_TURN_CORRECTION"
            elif bound and geom_qual["geometry_qualification_status"] == "QUALIFIED" and geom_qual["qualified_radius_m"] is not None:
                turning_radius_m = geom_qual["qualified_radius_m"]
                lookup = safe_figure_lookup(figures["turning_radius"], turning_radius_m)
                fr = lookup["value"]
                if fr is not None:
                    turning_radius_source = recon_cfg.get("provenance", "NETWORK_DERIVED_TANGENT_ARC_NOT_FIELD_SURVEY")
                    f_r_method = "TCCS_FIG38_TANGENT_CONSTRAINED_INSCRIBED_ARC"
                else:
                    issues.append("TURNING_RADIUS_" + str(lookup["reason"]))
            else:
                fr = None
                issues.append(geom_qual.get("geometry_unavailable_reason") or "DERIVED_VEHICLE_PATH_RADIUS_NOT_QUALIFIED_AS_TCCS_TURN_RADIUS")
            movement_id = f"{c['tl']}/{lane_id}>{out_lane_id}/{c['dir']}"
            states = {phase["state"][c["linkIndex"]] for p in catalog["signal_programs"][c["tl"]] for phase in p["phases"]}
            classification = ("PARTIALLY_PROTECTED" if {"G","g"} <= states else "PERMISSIVE" if "g" in states
                              else "PROTECTED" if "G" in states else "UNSUPPORTED")
            m = dict(row,movement_id=movement_id,outgoing_lane_id=out_lane_id,
                internal_lane_ids=internal,internal_connection_path=path,link_index=c["linkIndex"],
                movement_direction=c["dir"],turning_radius_m=turning_radius_m,
                diagnostic_path_radius_min_m=min(radii) if radii else None,
                diagnostic_path_radius_max_m=max(radii) if radii else None,
                turning_radius_source=turning_radius_source,f_r=fr,
                f_r_method=f_r_method,
                geometry_qualification=geom_qual,
                conflict_mapping=conflicts.get(movement_id),
                signal_program_states=sorted(states),movement_service_class=classification,
                fixed_program_cycle_sec=([sum(float(x["duration"]) for x in p["phases"])
                    for p in catalog["signal_programs"][c["tl"]]]
                    if all(p["type"]=="static" for p in catalog["signal_programs"][c["tl"]]) else []),
                saturation_headway_sec=None,model_saturation_flow_pcu_h=None,unavailable_reasons=issues,
                applicability_status="UNAVAILABLE",calculation_method=METHOD)
            if bound and fb is not None and fr is not None and fd is not None:
                m.update(analytical_saturation(fb,fr,fd),applicability_status="AVAILABLE")
            movements.append(m)
    sensing = {edge for axes in catalog["sensing_edges"].values() for edges in axes.values() for edge in edges}
    route_path = net_path.parent / "intersection.rou.xml"
    vtypes = [dict(v.attrib) for v in ET.parse(route_path).getroot().findall("vType")] if route_path.exists() else []
    return dict(profile=profile,parameter_profile_identity=digest(profile),network_sha256=network_hash,
        topology_digest=actual_digest,profile_matches_network=bound,source_net=str(net_path),
        inventory_method=METHOD,scope_counts=dict(intersections=len(catalog["node_to_tls"]),
            stop_line_lanes=len(lane_rows),controlled_connections=len(movements),
            sensing_lane_segments=sum(e["numLanes"] for e in catalog["edges"] if e["id"] in sensing)),
        lanes=lane_rows,movements=movements,vehicle_definitions=vtypes,
        audit_warnings=["BUS_LENGTH_12M_AND_UNSPECIFIED_SEATS_DO_NOT_VERIFY_SMALL_BUS_CATEGORY",
                        "OSM_ROAD_TYPE_IS_NOT_VERIFIED_TCVN_FUNCTION_OR_DESIGN_SPEED"],
        scientific_reference=dict(tccs_url="https://drvn.gov.vn/upload/2006538/fck/admintcdb/TCCS%2024-2018-%20Tieu%20chuan%20dieu%20khien%20giao%20thong.pdf",
            tccs_pdf_sha256="f9fa5a488a2c39633f60d73c3d749b710673f1a86750b1d7f0998c0dc1cfd1a5",
            applicable_clauses=["F.1 Table 6 p79","F.2.1 F1/F2 p79-80","F.2.2(a) F3 p81","F.3.1 F11 p85"],
            default_width_source="SUMO v1_27_1 src/utils/common/StdDefs.h SUMO_const_laneWidth=3.2",
            radius_qualification="TCCS p120 identifies vehicle turning radius; varying polygonal internal-path curvature has no qualified effective-radius reduction"),
        figure_lookup=figures)


def inventory_for_run(context):
    """Use active geometry only for a byte-identical, topology-bound historical run."""
    inventory = build_inventory()
    manifest_hash = context.manifest.get("actual_network_hash") or (context.manifest.get("assets",{}).get("net_file",{}).get("sha256"))
    compatible = (inventory["profile_matches_network"] and manifest_hash == inventory["network_sha256"]
                  and context.topology_digest == inventory["topology_digest"])
    return inventory, compatible


def engineering_pcu(events, inventory, *, duration, compatible=True, unresolved=False):
    """Convert each boundary event in its own approach design-speed scope."""
    profile = inventory["profile"]
    if not compatible or profile["design_speed"]["approval"] != "APPROVED":
        return unavailable("TCCS_DESIGN_SPEED_ASSUMPTION_PENDING_OR_PROFILE_NETWORK_MISMATCH")
    approaches = {(r["intersection_id"],r["approach_id"]):r for r in inventory["lanes"]}
    total, valid, unknown = 0.,0,0
    for r in events:
        scope = approaches.get((r.get("intersection_id",r.get("_intersection")),r.get("approach_id",r.get("_approach"))))
        category = scope.get("design_speed_category") if scope else None
        vehicle = profile["vehicle_category"].get(r.get("vehicle_class"))
        factor = profile["equivalence_factors"].get(category,{}).get(vehicle)
        count = r.get("count",1)
        if not number(count) or count < 0:
            raise ValueError("invalid crossing class count")
        if factor is None: unknown += count
        else: total += factor*count; valid += count
    reasons = (["UNKNOWN_VEHICLE_CLASS_OR_DESIGN_SPEED_SCOPE"] if unknown else []) + (["UNRESOLVED_CROSSINGS_IN_WINDOW"] if unresolved else [])
    result = ratio(total,duration,scale=3600,reasons=reasons,valid_crossing_count=valid,
                   unknown_crossing_count=unknown,known_crossing_coverage_pct=100*valid/(valid+unknown) if valid+unknown else 100,
                   parameter_profile_identity=inventory["parameter_profile_identity"],method="TCCS_TABLE6_BOUNDARY_CLASS_COUNT",
                   provenance="MODEL_ASSUMPTION_DESIGN_SPEED_USER_APPROVED_CLASSIFICATION",population_scope="OBSERVED_BOUNDARY_CROSSINGS_ALL_SOURCE_ROLES")
    if unknown and not valid:
        result.update(value=None,status="UNAVAILABLE")
    return result


def apply_engineering(rows, inventory, *, compatible, context, signal_intervals, start, end, history=()):
    """Add qualified metrics to the existing multi-KPI analytical rows.

    Shared lane proportions are not inferred from served counts. Geometry-based
    S is a reference for the movement alone, never additive physical-lane S.
    """
    movements = {m["movement_id"]:m for m in inventory["movements"]}
    lanes = {m["lane_id"]:m for m in inventory["lanes"]}
    by_lane = defaultdict(list)
    for m in movements.values():
        by_lane[m["lane_id"]].append(m)
    exclusive = {m["movement_id"] for m in movements.values() if not m["shared_lane"]}
    actual_states = defaultdict(set)
    intervals = defaultdict(list)
    budget_exceeded = set()
    for r in signal_intervals:
        mid = r.get("movement_id")
        if r["end_time"]>start and r["start_time"]<end:
            actual_states[mid].add(r["signal_state"])
        if mid in exclusive and mid not in budget_exceeded:
            intervals[mid].append(r)
            if len(intervals[mid])>10000:
                intervals[mid].clear()
                budget_exceeded.add(mid)
    measurement = context.manifest.get("measurement",{})
    condition = measurement.get("traffic_condition","UNKNOWN")
    demand_profiles = {"NORMAL", "PEAK", "MORNING_PEAK", "EVENING_PEAK", "OVERSATURATED"}
    fixed = context.manifest.get("control_mode") in {"FIXED","FIXED_TIME"}
    for (grain,scope), body in rows.items():
        metrics = body["metrics"]
        metrics["saturation_headway_sec"] = unavailable("QUALIFIED_F2_FACTORS_FOR_ONE_LANE_MOVEMENT_REQUIRED")
        metrics["effective_green_ratio"] = unavailable("COMPLETE_APPLICABLE_PROTECTED_CYCLE_REQUIRED")
        metrics["shared_lane_saturation_flow_pcu_h"] = unavailable("ONLY_APPLIES_TO_A_SHARED_PHYSICAL_LANE", "NOT_APPLICABLE")
        metrics["empirical_saturation_flow_pcu_h"] = unavailable("PROJECT_APPROVED_ANALYTICAL_F2_METHOD_EMPIRICAL_ESTIMATION_OUT_OF_SCOPE", "NOT_APPLICABLE")
        if grain=="network": los_lanes=list(lanes.values())
        elif grain=="intersection": los_lanes=[l for l in lanes.values() if l["intersection_id"]==scope]
        elif grain=="direction": los_lanes=[l for l in lanes.values() if f"{l['intersection_id']}/{l['approach_id']}"==scope]
        elif grain=="lane": los_lanes=[lanes[scope]] if scope in lanes else []
        else: los_lanes=[]
        body["los_assessment_expected_lane_count"] = len(los_lanes)
        body["los_assessment_valid_lane_count"] = 0
        body["los_assessment_scope"] = "MONITORED_PHYSICAL_STOP_LINE_LANES_NOT_SENSING_SEGMENTS"
        body["engineering"] = dict(method=METHOD,parameter_profile=inventory["profile"]["profile_id"],
            parameter_profile_identity=inventory["parameter_profile_identity"],profile_compatible=compatible,
            traffic_condition=condition,scenario_adjustment="NONE_GEOMETRY_REFERENCE_ONLY",
            model_reference_is_not_observed_saturated_discharge=True)
        if not compatible:
            metrics["saturation_flow_pcu_h"] = unavailable("ENGINEERING_PROFILE_NETWORK_TOPOLOGY_MISMATCH")
            continue
        m = movements.get(scope) if grain=="movement" else None
        lane = lanes.get(scope) if grain=="lane" else None
        if lane:
            body["engineering"]["lane_parameters"] = lane
            if lane["shared_lane"]:
                metrics["shared_lane_saturation_flow_pcu_h"] = shared_saturation({}, {}, demand_qualified=False)
                metrics["saturation_flow_pcu_h"] = metrics["shared_lane_saturation_flow_pcu_h"]
                metrics["capacity_pcu_h"] = unavailable("SHARED_LANE_MOVEMENT_DEMAND_AND_F3_CAPACITY_METHOD_REQUIRED")
                continue
            m = by_lane[scope][0]
        if m is None:
            metrics["saturation_flow_pcu_h"] = unavailable("S_REQUIRES_SINGLE_APPLICABLE_STOP_LINE_LANE_OR_MOVEMENT_SCOPE", "NOT_APPLICABLE")
            continue
        body["engineering"]["movement_parameters"] = m
        node_conditions = sorted({str((event.get("per_node_conditions") or {}).get(
            m["intersection_id"]) or "UNKNOWN") for event in history})
        body["engineering"]["window_conditions"] = node_conditions or [condition]
        body["engineering"]["saturation_scope"] = "MOVEMENT_ALONE_REFERENCE" if m["shared_lane"] else "EXCLUSIVE_PHYSICAL_LANE"
        body["engineering"]["actual_window_service_states"] = sorted(actual_states[m["movement_id"]])
        if m["model_saturation_flow_pcu_h"] is None:
            metrics["saturation_flow_pcu_h"] = metric(None,status="UNAVAILABLE",reasons=m["unavailable_reasons"],method=METHOD)
            continue
        metrics["saturation_flow_pcu_h"] = metric(m["model_saturation_flow_pcu_h"],method=METHOD,
            f_b=m["f_b"],f_r=m["f_r"],f_d=m["f_d"],saturation_headway_sec=m["saturation_headway_sec"],
            parameter_profile_identity=inventory["parameter_profile_identity"],provenance=m["parameter_source"],
            applicability="MOVEMENT_ALONE_REFERENCE" if m["shared_lane"] else "EXCLUSIVE_PHYSICAL_LANE")
        metrics["saturation_headway_sec"] = metric(m["saturation_headway_sec"],method="TCCS_F2")
        if m["shared_lane"]:
            metrics["capacity_pcu_h"] = unavailable("SHARED_LANE_REQUIRES_QUALIFIED_MOVEMENT_PROPORTIONS_AND_CAPACITY_METHOD")
            continue
        if any(c not in demand_profiles for c in (node_conditions or [condition])):
            metrics["capacity_pcu_h"] = unavailable("SCENARIO_ADJUSTED_CAPACITY_METHOD_UNQUALIFIED_GEOMETRY_S_IS_REFERENCE_ONLY")
            continue
        if not fixed or any(event.get("control_strategy") not in {"FIXED","FIXED_TIME"} for event in history):
            metrics["capacity_pcu_h"] = unavailable("NONPERIODIC_ADAPTIVE_SERVICE_NO_APPLICABLE_FIXED_CYCLE", "NOT_APPLICABLE")
            continue
        if m["movement_service_class"] != "PROTECTED" or "g" in actual_states[m["movement_id"]]:
            metrics["capacity_pcu_h"] = unavailable("F3_PERMISSIVE_OR_PARTIALLY_PROTECTED_BRANCH_REQUIRED")
            continue
        programs = m["fixed_program_cycle_sec"]
        period = measurement.get("fixed_cycle_sec", programs[0] if len(programs)==1 else None)
        signals = intervals[m["movement_id"]]
        cycles = aligned_cycles(signals,period,start,end,measurement.get("simulation_step_length"))
        if not cycles:
            cycles = applicable_fixed_cycles(signals, period, start=start, end=end)
        if not cycles:
            metrics["capacity_pcu_h"] = unavailable("NO_COMPLETE_OBSERVED_PROTECTED_CYCLE_IN_ANALYSIS_WINDOW")
            body["engineering"]["complete_applicable_cycles"] = 0
            continue
        green = sum(c["green_sec"] for c in cycles)
        duration = sum(c["cycle_sec"] for c in cycles)
        effective = green+len(cycles)
        if effective>duration:
            metrics["capacity_pcu_h"] = unavailable("EFFECTIVE_GREEN_RATIO_OUTSIDE_APPLICABLE_RANGE")
            continue
        capacities = [protected_capacity(m["model_saturation_flow_pcu_h"],c["green_sec"],c["cycle_sec"],
                                        protected=True,complete_cycle=True) for c in cycles]
        if any(c["value"] is None for c in capacities):
            metrics["capacity_pcu_h"] = unavailable("INCOMPLETE_OR_INAPPLICABLE_F11_CYCLE")
            continue
        metrics["effective_green_sec"] = metric(effective,numerator=green,denominator=len(cycles),
            method="SUM_TCCS_F11_GREEN_PLUS_1_PER_COMPLETE_CYCLE")
        metrics["capacity_pcu_h"] = ratio(m["model_saturation_flow_pcu_h"]*effective,duration,method="TCCS_F11_CYCLE_TIME_WEIGHTED")
        metrics["effective_green_ratio"] = ratio(effective,duration,method="TCCS_F11")
        body["engineering"]["complete_applicable_cycles"] = cycles
        body["engineering"]["capacity_temporal_scope"] = (
            "WHOLE_WINDOW" if "green_end" in cycles[0] else "COMPLETE_CYCLE_SUBSET_NOT_WHOLE_WINDOW")
        if lane:
            delay = evaluate_lane(body, cycles, inventory["profile"], lane)
            metrics["model_delay_sec"] = delay
            metrics["los"] = motor_los(delay["value"])
            if delay["value"] is not None:
                metrics["degree_of_saturation"] = metric(delay["degree"],method="TCCS_F36")
                body["los_assessment_valid_lane_count"] = 1
    for key in lanes:
        metrics = rows.get(("lane", key), {}).get("metrics", {})
        delay = metrics.get("model_delay_sec", {})
        if not metrics or (delay and delay.get("reasons") != ["F5_QUALIFIED_LANE_REQUIRED"]):
            continue
        # Carry the failed prerequisite through to the heatmap, including
        # lanes rejected before the delay calculation was reached.
        for field in ("capacity_pcu_h", "saturation_flow_pcu_h"):
            reasons = metrics.get(field, {}).get("reasons")
            if reasons and reasons != ["VALID_SATURATION_FLOW_AND_EFFECTIVE_GREEN_REQUIRED"]:
                metrics["model_delay_sec"] = metric(None, status="UNAVAILABLE", reasons=reasons)
                break
    for (grain,scope), body in rows.items():
        if grain == "movement" and scope in exclusive:
            parent = rows.get(("lane",movements[scope]["lane_id"]))
            if parent and parent["metrics"]["model_delay_sec"]["value"] is not None:
                for field in ("degree_of_saturation","model_delay_sec","los"):
                    body["metrics"][field] = parent["metrics"][field]
    roll_up(rows, lanes)
