"""Supplementary speed-deficit study. Never supplies missing F.5 inputs."""
from collections import Counter, defaultdict
from math import isfinite
from xml.etree import ElementTree as ET

from de.gold.delay import motor_los
from de.gold.tccs import static_modules


def signal_wait(movements):
    """Uniform virtual arrival, at rest at stop line, no queue or yielding.

    Requires the same contiguous green window for all lane movements.
    This is a signal property, not a vehicle observation or F.5 delay.
    """
    windows = {tuple((s in ("G", "g"), duration) for s, duration in m["phases"])
               for m in movements}
    if len(windows) != 1:
        return None
    window = windows.pop()
    if sum(green for green, _ in window) != 1:
        return None
    cycle = sum(seconds for _, seconds in window)
    closed = sum(seconds for green, seconds in window if not green)
    return dict(cycle_s=cycle, closed_s=closed, uniform_wait_s=closed**2 / (2 * cycle))


class ApproachStudy:
    def __init__(self, folder, data, step):
        self.step = step
        net = folder / "intersection.net.xml"
        topology, _ = static_modules()
        sensing = topology.build_catalog(net)["sensing_edges"]
        self.zones = {}
        for tls, approaches in sensing.items():
            for name, edges in approaches.items():
                for edge in edges:
                    if edge in self.zones:
                        raise ValueError("Overlapping sensing corridors")
                    self.zones[edge] = (tls, name)
        self.zone_lane = {}
        self.speed = {}
        root = ET.parse(net)
        for edge in root.findall("edge"):
            zone = self.zones.get(edge.get("id"))
            for lane in edge.findall("lane"):
                if zone:
                    self.zone_lane[lane.get("id")] = zone
                    self.speed[lane.get("id")] = float(lane.get("speed"))
        self.types = {v.get("id"): float(v.get("maxSpeed", "0"))
                      for v in ET.parse(folder / "intersection.rou.xml").findall("vType")}
        self.exits = {(m["lane_id"], m["internal_lane_ids"][0]): m["movement_id"]
                      for m in data["movements"]}
        self.tracks = {}
        self.samples = defaultdict(list)
        self.dropped = Counter()

    def sample(self, vid, lane, cls, speed):
        prior = self.tracks.get(vid)
        zone = self.zone_lane.get(lane)
        if prior:
            old_zone, last, loss, stopped, valid = prior
            movement = self.exits.get((last, lane))
            if movement:
                if valid:
                    self.samples[last].append((loss, stopped, movement))
                else:
                    self.dropped[last] += 1
                del self.tracks[vid]
                prior = None
            elif not zone and lane.startswith(":"):
                # Bridge internal connectors. Exclude connector time from the
                # reference calculation, which only uses sensing edges.
                return
            elif old_zone != zone:
                del self.tracks[vid]
                prior = None
        if zone:
            if not prior:
                loss, stopped, valid = 0., 0., True
            reference = min(self.speed[lane], self.types.get(cls, 0.))
            if speed is None or not reference or not isfinite(float(speed)) or float(speed) < 0:
                valid = False
            else:
                v = float(speed)
                loss += self.step * max(0., 1 - v / reference)
                stopped += self.step if v < .1 else 0.
            self.tracks[vid] = zone, lane, loss, stopped, valid

    def attach(self, result):
        complete = 0
        totals = Counter()
        for r in result["rows"]:
            totals[r["node"], r["approach"]] += sum(
                sum(m["counts"]["served"].values()) for m in r["movements"])
        for row in result["rows"]:
            lane = row["lane"]
            samples = self.samples[lane]
            n = len(samples)
            served = sum(sum(m["counts"]["served"].values()) for m in row["movements"])
            row["signal"] = (None if "SIGNAL_GAP" in row["reasons"]
                             or "SIGNAL_MISMATCH" in row["reasons"]
                             else signal_wait(row["movements"]))
            row["approach_served"] = totals[row["node"], row["approach"]]
            valid = n > 0 and row["measured"] and n == served and not self.dropped[lane]
            delay = sum(s[0] for s in samples) / n if valid else None
            row["research"] = dict(completed=n, invalid=self.dropped[lane], served=served,
                pending=sum(sum(m["counts"]["final"].values()) for m in row["movements"]),
                mean_speed_deficit_s=delay,
                mean_stopped_s=sum(s[1] for s in samples) / n if valid else None,
                reference_band=motor_los(delay)["value"] if valid else None,
                by_movement=Counter(s[2] for s in samples))
            complete += int(valid)
        result["research"] = dict(method="SENSING_EDGE_SPEED_DEFICIT_V1", graded=complete,
                                  signal_lanes=sum(r["signal"] is not None for r in result["rows"]),
                                  unfinished_corridor_visits=len(self.tracks))
