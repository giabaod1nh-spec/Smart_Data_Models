"""Read SUMO outputs without TraCI or a connection to the live stack."""
from collections import Counter, defaultdict
from gzip import open as gzopen
import re
from xml.etree import ElementTree as ET


def records(path, name):
    with (gzopen if path.suffix == ".gz" else open)(path, "rb") as stream:
        events = ET.iterparse(stream, events=("start", "end"))
        _, root = next(events)
        for event, element in events:
            if event == "end" and element.tag == name:
                yield element
                root.clear()


def buckets():
    return {key: Counter() for key in ("initial", "entered", "in", "out", "served", "final")}


def collision_events(folder, end):
    pattern = re.compile(r"Vehicle '([^']+)'; collision with vehicle '([^']+)', lane='([^']+)'.*?time=([0-9.]+)")
    path = folder / "observed.log"
    if not path.exists():
        return []
    events = []
    with path.open(encoding="utf8", errors="replace") as log:
        for line in log:
            match = pattern.search(line)
            if match and float(match[4]) < end:
                events.append(dict(time_s=float(match[4]), lane=match[3],
                                   vehicles=[match[1], match[2]], affected_lanes=[]))
    return events


def collision_quality(events, total, action, retained):
    if not total and not events:
        return "CLEAR"
    if (action != "warn" or len(events) != total
            or any(not set(e["vehicles"]) <= retained for e in events)):
        return "UNVERIFIED_COLLISION"
    return "WARNING_RETAINED"


def observe(folder, data, ticks, step, study=None, *, prefix=False, quality=None, boundaries=None):
    errors = defaultdict(set)
    counts = defaultdict(buckets)
    lanes = {l["lane_id"]: l["edge_id"] for l in data["lanes"]}
    choices = defaultdict(list)
    programs = defaultdict(list)
    for m in data["movements"]:
        choices[m["lane_id"], m["outgoing_lane_id"].rsplit("_", 1)[0]].append(m)
        programs[m["tls_id"]].append(m)

    # Validate every sampled signal, including red and yellow. Do not infer a
    # fixed program merely from its name or from the network file.
    expected = {}
    for tls, ms in programs.items():
        states = []
        for i, (_, duration) in enumerate(ms[0]["phases"]):
            signals = "".join(m["phases"][i][0] for m in sorted(ms, key=lambda x: x["link_index"]))
            states.extend([signals] * round(duration / step))
        expected[tls] = states
    seen = Counter()
    for s in records(folder / "tls.xml.gz", "tlsState"):
        tls = s.get("id")
        t = round(float(s.get("time")) / step)
        if prefix and t >= ticks:
            break
        states = expected[tls]
        if (t != seen[tls] or s.get("state") != states[t % len(states)]
                or s.get("programID") != programs[tls][0]["program"]):
            errors["*"].add("SIGNAL_MISMATCH")
        seen[tls] += 1
    if any(seen[tls] != ticks for tls in programs):
        errors["*"].add("SIGNAL_GAP")

    events = collision_events(folder, ticks * step)
    pending = defaultdict(list)
    for event in events:
        if event["lane"] in lanes:
            event["affected_lanes"].append(event["lane"])
        for vid in event["vehicles"]:
            pending[vid].append(event)
    arrived = set()
    collisions = 0
    routes = {}
    for v in records(folder / "observed.xml", "vehicle"):
        route = v.find("route")
        if route is not None:
            routes[v.get("id")] = route.get("edges").split()
            if v.get("arrival") is not None and float(v.get("arrival")) <= ticks * step:
                arrived.add(v.get("id"))
    previous = {}
    visits = Counter()
    frames = 0
    summaries = records(folder / "observed-summary.xml", "step")
    for frame in records(folder / "fcd.xml.gz", "timestep"):
        if prefix and frames == ticks:
            break
        summary = next(summaries, None)
        if (summary is None or summary.get("time") != frame.get("time")
                or int(summary.get("running")) != len(frame)
                or round(float(frame.get("time")) / step) != frames):
            errors["*"].add("FRAME_GAP")
        elif any(int(summary.get(k, 0)) for k in ("teleports", "discarded")):
            errors["*"].add("DISRUPTED_RUN")
        if summary is not None:
            collisions = max(collisions, int(summary.get("collisions", 0)))
        frames += 1
        if frames == ticks:
            arrived.update(v.get("id") for v in frame)
        current = {}
        for vehicle in frame:
            vid, lane, cls = (vehicle.get(k) for k in ("id", "lane", "type"))
            if vid in pending and lane in lanes:
                for event in pending[vid][:]:
                    if (frames - 1) * step + 1e-7 >= event["time_s"]:
                        if lane not in event["affected_lanes"]:
                            event["affected_lanes"].append(lane)
                        pending[vid].remove(event)
            if study is not None:
                study.sample(vid, lane, cls, vehicle.get("speed"))
            old = previous.pop(vid, None)
            if old and old[0] == lane:
                current[vid] = old
                continue
            change = old and lane in lanes and lanes[lane] == lanes[old[0]]
            if old:
                old_lane, move, old_cls = old
                if change:
                    counts[move["movement_id"]]["out"][old_cls] += 1
                elif move["internal_lane_ids"] and lane == move["internal_lane_ids"][0]:
                    counts[move["movement_id"]]["served"][old_cls] += 1
                else:
                    errors[old_lane].add("UNRESOLVED_CROSSING")
            if lane not in lanes:
                continue
            edges = routes.get(vid, [])
            edge = lanes[lane]
            if not change:
                visits[vid, edge] += 1
            # A U-turn can revisit an approach. Match the nth observed entry
            # to the nth occurrence on this vehicle's actual route.
            positions = [i for i, e in enumerate(edges) if e == edge]
            visit = visits[vid, edge]
            if not 0 < visit <= len(positions) or positions[visit - 1] + 1 >= len(edges):
                errors[lane].add("UNRESOLVED_ROUTE")
                continue
            candidates = choices[lane, edges[positions[visit - 1] + 1]]
            if len(candidates) > 1:
                errors[lane].add("AMBIGUOUS_MOVEMENT")
                continue
            # Vehicles can traverse a lane that cannot serve their turn, then
            # change lanes. Keep that transfer visible and require zero net.
            move = candidates[0] if candidates else dict(movement_id=lane, internal_lane_ids=[])
            counts[move["movement_id"]]["in" if change else "entered"][cls] += 1
            current[vid] = lane, move, cls
        for lane, _, _ in previous.values():
            errors[lane].add("LOST_VEHICLE")
        previous = current
        if boundaries is not None and frames % round(60 / step) == 0:
            # Capture actual end queues. A vehicle remaining on the lane
            # becomes initial inventory for the next window, not a new arrival.
            from copy import deepcopy
            boundary = deepcopy(counts)
            for _, move, cls in current.values():
                boundary[move["movement_id"]]["final"][cls] += 1
            boundaries[round(frames * step)] = boundary
    for _, move, cls in previous.values():
        counts[move["movement_id"]]["final"][cls] += 1
    if frames != ticks or (not prefix and next(summaries, None) is not None):
        errors["*"].add("FRAME_GAP")
    action = ET.parse(folder / "intersection.sumocfg").find("processing/collision.action")
    status = collision_quality(events, collisions, action.get("value") if action is not None else None,
                               arrived.intersection(routes))
    if status == "UNVERIFIED_COLLISION":
        errors["*"].add(status)
    if quality is not None:
        quality.update(status=status, count=collisions, events=events)
    return counts, errors


def compare(folder):
    """Compare deterministic outputs. Exclude only host wall-clock duration."""
    def signature(path, tag):
        for item in records(path, tag):
            item.attrib.pop("duration", None)
            yield item.attrib, [c.attrib for c in item]
    from itertools import zip_longest
    results = {}
    for suffix, tag in ((".xml", "vehicle"), ("-summary.xml", "step")):
        a, b = (signature(folder / (prefix + suffix), tag) for prefix in ("baseline", "observed"))
        results[tag] = sum(x != y for x, y in zip_longest(a, b))
    return results
