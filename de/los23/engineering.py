"""TCCS 24:2018, pp. 79–81 and 85–87. Chart lookups stay in-domain. The optional 8 m floor is a sensitivity test."""
from math import dist, isfinite

from de.gold.tccs import analytical_saturation, protected_capacity, qualify_turning_geometry


def figure38(radius):
    """Read the plotted line through (8,1.18), (20,1), (34,1)."""
    if radius is None or not 8 <= radius <= 34:
        return None
    return 1 + .015 * max(0., 20 - radius)


def left_fit(path, geometry):
    """Study-only Kasa radius for a consistently left-turning SUMO centreline."""
    if len(set(map(tuple, path))) < 5:
        return None
    for a, b, c in zip(path, path[1:], path[2:]):
        if (b[0]-a[0])*(c[1]-b[1]) <= (b[1]-a[1])*(c[0]-b[0]):
            return None
    radius = geometry["kasa_radius_m"]
    error = geometry["fit_max_error_m"]
    if radius is None or not 0 < radius <= 34 or error is None or not 0 <= error <= .60:
        return None
    return dict(radius_m=radius, max_error_m=error, rms_m=geometry["fit_rms_error_m"],
                points=len(path), source="KASA_INTERNAL_CENTERLINE_STUDY")


def extend_turn(m, incoming, outgoing, *, estimate=False, fit=False):
    if m["movement_direction"] not in {"r", "l"} or m["model_saturation_flow_pcu_h"] is not None:
        return
    geometry = qualify_turning_geometry(m["movement_direction"], m["internal_connection_path"],
                                        in_points=incoming, out_points=outgoing,
                                        figure_domain=(8., 34.))
    radius = geometry["qualified_radius_m"]
    assumed = False
    fitted = None
    if estimate and geometry["geometry_qualification_status"] == "RADIUS_OUT_OF_DOMAIN":
        raw = geometry["estimated_radius_m"]
        if raw is None or not 0 < raw < 8:
            return
        # Re-run the shape checks masked by the domain rejection. Keep the
        # original geometry unqualified, even when the sensitivity test passes.
        shape = qualify_turning_geometry(m["movement_direction"], m["internal_connection_path"],
                                         in_points=incoming, out_points=outgoing,
                                         figure_domain=(0., 34.))
        if shape["geometry_qualification_status"] != "QUALIFIED":
            if fit and m["movement_direction"] == "l" and shape["geometry_qualification_status"] == "RADIUS_DEFINITION_MISMATCH":
                fitted = left_fit(m["internal_connection_path"], geometry)
            if not fitted:
                reason = shape["geometry_unavailable_reason"]
                if reason and reason not in m["unavailable_reasons"]:
                    m["unavailable_reasons"] = [*m["unavailable_reasons"], reason]
                return
            raw = fitted["radius_m"]
        assumed = True
        radius = max(8., raw)
    elif geometry["geometry_qualification_status"] != "QUALIFIED":
        return
    factor = figure38(radius)
    if factor is None or m["f_b"] is None or m["f_d"] is None:
        return
    m.update(analytical_saturation(m["f_b"], factor, m["f_d"]),
             geometry_qualification=geometry, f_r=factor,
             f_r_method="ESTIMATED_FLOOR_8M" if assumed else "FIG38_LINEAR_8_20",
             turning_radius_m=radius, applicability_status="ESTIMATED" if assumed else "AVAILABLE")
    if fitted:
        m["study_fit"] = fitted
        m["f_r_method"] = "KASA_FLOOR_8M" if raw < 8 else "KASA_FIG38"
    m["unavailable_reasons"] = [k for k in m["unavailable_reasons"]
                                if k != "TANGENT_INSCRIBED_RADIUS_OUTSIDE_TCCS_FIG38_DOMAIN"]


def first_crossing(path, opposing):
    """Metres along the turn centreline to the first opposing centreline crossing."""
    def cross(a, b):
        return a[0] * b[1] - a[1] * b[0]

    def delta(a, b):
        return b[0] - a[0], b[1] - a[1]

    length = 0.
    for a, b in zip(path, path[1:]):
        hits = []
        for c, d in zip(opposing, opposing[1:]):
            v, w, offset = delta(a, b), delta(c, d), delta(a, c)
            determinant = cross(v, w)
            if abs(determinant) < 1e-10:
                continue
            t = cross(offset, w) / determinant
            u = cross(offset, v) / determinant
            if 0 <= t <= 1 and 0 <= u <= 1:
                hits.append(length + t * dist(a, b))
        if hits:
            return min(hits)
        length += dist(a, b)
    return None


# Figure 43 p.86, approximate chart readings every 100 units. Only the two
# curves bracketing the actual FIXED ratios. Never extend the plot below zero.
FIG43 = ((480, 390, 310, 240, 175, 115, 62, 15),
         (600, 500, 410, 335, 270, 207, 152, 100))


def figure43(q0, f):
    if not 0 <= q0 <= 700 or not .4 <= f <= .5:
        return None
    i = min(int(q0 / 100), 6)
    def read(points):
        return points[i] + (points[i+1] - points[i]) * (q0 / 100 - i)
    lo, hi = map(read, FIG43)
    return lo + (hi - lo) * (f - .4) / .1


def permissive_capacity(q0, green, cycle, saturation, storage_m, pcu_length_m):
    """F.12–14 for exclusively permissive left, single opposing lane."""
    values = (q0, green, cycle, storage_m, pcu_length_m)
    if any(v is None or not isfinite(v) or v < 0 for v in values):
        return None
    if not 0 < green < cycle or not pcu_length_m:
        return None
    ratio = (green+1) / cycle
    pm = figure43(q0, ratio)
    pc = storage_m / pcu_length_m * 3600 / cycle
    p0 = protected_capacity(saturation, green, cycle, protected=True, complete_cycle=True)["value"]
    return dict(q0_pcu_h=q0, green_ratio=ratio, storage_m=storage_m, pcu_length_m=pcu_length_m,
                Ppm=pm, Ppc=pc, Ppt=0., P0=p0, P=min(pm + pc, p0) if pm is not None and p0 else None,
                source="F12_F14_FIG43_APPROX", assumptions="centreline conflict, PCU basis, car length")


def left_study(rows, data):
    index = {m["id"]: (r, m) for r in rows for m in r["movements"]}
    paths = {m["movement_id"]: m["internal_connection_path"] for m in data["movements"]}
    length = next((float(v["length"]) for v in data["vehicle_definitions"] if v["id"] == "car"), None)
    opposite = {"South": "North", "North": "South", "East": "West", "West": "East"}
    for r, m in index.values():
        greens = [d for s, d in m["phases"] if s == "g"]
        if m["dir"] != "l" or not greens:
            continue
        peers = [index[k] for k in m["conflicts"]["same_phase_priority"]
                 if index[k][1]["dir"] in ("s", "r")]
        lanes = sorted({row["lane"] for row, _ in peers})
        crossings = [first_crossing(paths[m["id"]], paths[p["id"]])
                     for _, p in peers if p["dir"] == "s"]
        q0 = (sum(p["q"] for _, p in peers)
              if peers and all(p["q"] is not None for _, p in peers) else None)
        verified = (len(lanes) == 1 and len(greens) == 1 and q0 is not None and
                    not any(s == "G" for s, _ in m["phases"]) and
                    all(row["node"] == r["node"] and row["approach"] == opposite[r["approach"]]
                        for row, _ in peers) and len(crossings) == 1 and crossings[0] is not None)
        m["opposing_candidates"] = dict(lanes=lanes, movements=[p["id"] for _, p in peers],
                                        q_pcu_h=q0, verified_for_f32=verified)
        if verified:
            m["f32"] = permissive_capacity(q0, greens[0], sum(d for _, d in m["phases"]),
                                           m["S"], crossings[0], length)
