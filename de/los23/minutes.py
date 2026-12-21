"""Minute boundaries from the shared TraCI collector. No extra TraCI calls."""
from collections import defaultdict
from copy import deepcopy
import json
from math import isfinite

from .actuated import fixed_plan
from .model import inventory
from .observe import buckets


class MinuteCapture:
    def __init__(self, folder, step):
        self.folder = folder
        self.step = step
        self.period = round(60 / step)
        self.tick = 0
        model = inventory(folder / "intersection.net.xml")
        fixed_plan(model)
        self.network = model["network_sha256"]
        self.edges = {l["lane_id"]: l["edge_id"] for l in model["lanes"]}
        self.choices = defaultdict(list)
        self.signals = {}
        for move in model["movements"]:
            edge = move["outgoing_lane_id"].rsplit("_", 1)[0]
            self.choices[move["lane_id"], edge].append(move)
            key = move["tls_id"], move["link_index"]
            self.signals[key] = (move["lane_id"], "".join(
                state * round(duration / step) for state, duration in move["phases"]))
        self.previous = {}
        self.counts = defaultdict(buckets)
        self.errors = defaultdict(set)
        self.conditions = defaultdict(set)
        self.last_loss = {}
        self.loss = defaultdict(dict)
        self.seen = set()
        self.empty = set(self.edges)

    def sample(self, now, states, routes, signals, conditions, mode, disrupted=False, *,
               occupancy=None, occupancy_key=None):
        tick = round(now / self.step)
        if tick != self.tick + 1:
            self.errors["*"].add("FRAME_GAP")
        self.tick = tick
        if disrupted:
            self.errors["*"].add("DISRUPTED_RUN")
        if mode != "FIXED":
            self.errors["*"].add("NON_FIXED")
        for node, condition in conditions.items():
            self.conditions[node].add(condition)
        offset = (tick - 1) % self.period
        for key, (lane, expected) in self.signals.items():
            if signals.get(key, (None,))[0] != expected[offset]:
                self.errors[lane].add("SIGNAL_MISMATCH")

        # A clear lane needs independent zero occupancy throughout the minute.
        # Missing subscriptions, even for one step, cannot establish free flow.
        for lane in tuple(self.empty):
            if (occupancy or {}).get(lane, {}).get(occupancy_key) != 0:
                self.empty.discard(lane)
        current = {}
        next_loss = {}
        for vid, state in states.items():
            # Synthetic obstructions affect real traffic but are not arrivals.
            if vid.startswith("incident_"):
                continue
            lane = state["lane"]
            old = self.previous.pop(vid, None)
            if lane in self.edges:
                self.empty.discard(lane)
                self.seen.add(lane)
                loss = state.get("time_loss")
                if isinstance(loss, (int, float)) and isfinite(loss) and loss >= 0:
                    next_loss[vid] = loss
            # Only charge increments between samples on this lane. Vehicles
            # waiting at the boundary count even without a stop-line event.
            if old and old[0] == lane:
                if vid in next_loss and vid in self.last_loss:
                    delta = next_loss[vid] - self.last_loss[vid]
                    if 0 <= delta <= self.step + 1e-6:
                        self.loss[lane][vid] = self.loss[lane].get(vid, 0.) + delta
                current[vid] = old
                continue
            change = old and self.edges.get(lane) == self.edges[old[0]]
            if old:
                old_lane, move, cls = old
                if change:
                    self.counts[move["movement_id"]]["out"][cls] += 1
                elif move["internal_lane_ids"] and lane == move["internal_lane_ids"][0]:
                    self.counts[move["movement_id"]]["served"][cls] += 1
                else:
                    self.errors[old_lane].add("UNRESOLVED_CROSSING")
            if lane not in self.edges:
                continue
            route = routes.get(vid, ())
            index = state["route_index"]
            if (index is None or not 0 <= index < len(route)-1
                    or route[index] != self.edges[lane]):
                self.errors[lane].add("UNRESOLVED_ROUTE")
                continue
            choices = self.choices[lane, route[index+1]]
            if len(choices) > 1:
                self.errors[lane].add("AMBIGUOUS_MOVEMENT")
                continue
            move = choices[0] if choices else dict(movement_id=lane, internal_lane_ids=[])
            cls = state["vehicle_class"] or "UNKNOWN"
            self.counts[move["movement_id"]]["in" if change else "entered"][cls] += 1
            current[vid] = lane, move, cls
        for lane, _, _ in self.previous.values():
            self.errors[lane].add("LOST_VEHICLE")
        self.previous = current
        self.last_loss = next_loss
        if tick % self.period == 0:
            self.close_minute(60 * (tick // self.period))

    def close_minute(self, end):
        counts = deepcopy(self.counts)
        for _, move, cls in self.previous.values():
            counts[move["movement_id"]]["final"][cls] += 1
        # Only interval deltas, never cumulative SUMO timeLoss, are aggregated.
        record = dict(empty=sorted(self.empty), seen=sorted(self.seen), losses=self.loss,
                      run=self.folder.parent.name, network=self.network, end=end, counts=counts,
                      errors={k: sorted(v) for k, v in self.errors.items()},
                      conditions={k: sorted(v) for k, v in self.conditions.items()})
        path = self.folder / f"minute-{end}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(record, allow_nan=False), encoding="utf8")
        tmp.replace(path)
        self.errors.clear()
        self.conditions.clear()
        self.loss.clear()
        self.seen.clear()
        self.empty = set(self.edges) - {lane for lane, _, _ in self.previous.values()}
