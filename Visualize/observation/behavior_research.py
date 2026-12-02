"""Sampled passive measurements; no vehicle control or public payload changes."""
from collections import Counter, defaultdict
import math
import time


class Distribution:
    def __init__(self, bin_width=.5):
        self.count = 0
        self.total = 0.0
        self.minimum = None
        self.maximum = None
        self.width = bin_width
        self.bins = Counter()

    def add(self, value):
        if not math.isfinite(value):
            return
        self.count += 1
        self.total += value
        self.minimum = value if self.minimum is None else min(self.minimum, value)
        self.maximum = value if self.maximum is None else max(self.maximum, value)
        self.bins[str(round(math.floor(value / self.width) * self.width, 6))] += 1

    def export(self):
        return dict(n=self.count, mean=self.total/self.count if self.count else None,
                    min=self.minimum, max=self.maximum, bin_width=self.width, histogram=dict(self.bins))


class BehaviorResearch:
    def __init__(self, traci, dimensions, *, interval=.2, warmup=60):
        import traci.constants as tc
        self.tc = tc
        self.traci = traci
        self.dimensions = dimensions
        self.sublane = float(traci.simulation.getOption("lateral-resolution")) > 0
        self.interval = interval
        self.warmup = warmup
        self.next_sample = 0
        self.stats = defaultdict(Distribution)
        self.counts = Counter()
        self.active = {}
        self.previous = {}
        self.types = {}
        self.trips = {}
        self.waiting = {}
        self.overhead = 0.0
        self.collision_ids = set()
        self.emergency_ids = set()
        self.teleport_ids = set()
        self.first_vehicle_parameters = {}

    def tick(self, now):
        started = time.perf_counter()
        t, tc = self.traci, self.tc
        for vid in t.simulation.getDepartedIDList():
            self.types[vid] = t.vehicle.getTypeID(vid)
            kind = self.types[vid]
            if now >= self.warmup:
                self.counts["departed."+kind] += 1
            if kind not in self.first_vehicle_parameters:
                values = {"vehicle_id":vid, "speedMode":t.vehicle.getSpeedMode(vid),
                          "laneChangeMode":t.vehicle.getLaneChangeMode(vid)}
                for key in ("lcPushy", "lcAssertive", "lcSublane", "lcAccelLat"):
                    if not self.sublane and key != "lcAssertive":
                        values[key] = {"status":"NOT_APPLICABLE", "model":"LC2013"}
                        continue
                    try:
                        values[key] = t.vehicle.getParameter(vid,"laneChangeModel."+key)
                    except Exception as error:
                        values[key] = {"status":"UNKNOWN", "error":str(error)}
                self.first_vehicle_parameters[kind] = values
            self.trips[vid] = now
            t.vehicle.subscribe(vid, (tc.VAR_SPEED, tc.VAR_ACCELERATION, tc.VAR_LANE_ID,
                                      tc.VAR_LANEPOSITION, tc.VAR_LANEPOSITION_LAT,
                                      tc.VAR_ACCUMULATED_WAITING_TIME))
        for vid in t.simulation.getArrivedIDList():
            if now >= self.warmup and vid in self.trips:
                self.stats[f"{self.types[vid]}.travel_time_s"].add(now-self.trips[vid])
                self.stats[f"{self.types[vid]}.last_observed_wait_s"].add(self.waiting.get(vid, 0))
                self.counts[f"arrived.{self.types[vid]}"] += 1
        if now >= self.warmup:
            collisions = t.simulation.getCollisions()
            for c in collisions:
                self.counts["collision_records"] += 1
                self.counts["junction_collision_records"] += int(c.lane.startswith(":"))
                self.collision_ids.update((c.collider, c.victim))
            emergency = t.simulation.getEmergencyStoppingVehiclesIDList()
            self.counts["emergency_stop_vehicle_steps"] += len(emergency)
            self.emergency_ids.update(emergency)
            self.teleport_ids.update(t.simulation.getStartingTeleportIDList())
        if now + 1e-8 < self.next_sample:
            self.overhead += time.perf_counter()-started
            return
        self.next_sample = now+self.interval
        results = t.vehicle.getAllSubscriptionResults()
        lanes = defaultdict(list)
        for vid, data in results.items():
            kind = self.types.get(vid)
            if kind not in self.dimensions or not data:
                continue
            lane = data[tc.VAR_LANE_ID]
            if not lane or lane.startswith(":"):
                continue
            speed, accel = data[tc.VAR_SPEED], data[tc.VAR_ACCELERATION]
            pos, lat = data[tc.VAR_LANEPOSITION], data[tc.VAR_LANEPOSITION_LAT]
            self.waiting[vid] = data[tc.VAR_ACCUMULATED_WAITING_TIME]
            length, width = self.dimensions[kind]
            lanes[lane].append((pos, lat, speed, length, width, vid, kind))
            if now >= self.warmup:
                for key, val in (("speed_mps",speed), ("accel_mps2",accel), ("lat_offset_m",lat)):
                    self.stats[f"{kind}.{key}"].add(val)
                if kind == "motorcycle" and 0 <= speed <= 40/3.6:
                    self.stats["motorcycle.dynamic_width_reference_m"].add(.07*speed+.80)
        current = set()
        if now >= self.warmup:
            for lane, vehicles in lanes.items():
                vehicles.sort()
                for i, back in enumerate(vehicles):
                    for front in vehicles[i+1:]:
                        distance = front[0]-back[0]
                        if distance > 25:
                            break
                        pair = tuple(sorted((back[5], front[5])))
                        clearance = abs(front[1]-back[1])-(front[4]+back[4])/2
                        gap = distance-front[3]
                        self.stats["same_lane.lateral_clearance_m"].add(clearance)
                        self.stats["interaction."+"_".join(sorted((back[6],front[6])))+".lateral_clearance_m"].add(clearance)
                        self.stats["same_lane.longitudinal_gap_m"].add(gap)
                        if back[2] > .1 and gap >= 0:
                            self.stats["same_lane.gap_time_proxy_s"].add(gap/back[2])
                        if back[6] == front[6] == "motorcycle" and gap < 0 and clearance >= 0:
                            current.add(("parallel", pair))
                            self.stats["parallel.overlap_m"].add(-gap)
                            self.stats["parallel.separation_m"].add(abs(front[1]-back[1]))
                        if back[6] == "motorcycle" and 0 <= gap <= 15 and abs(front[1]-back[1]) >= .2 and abs(front[2]-back[2]) <= 3:
                            current.add(("oblique_proxy", pair))
                        if back[6] == "motorcycle" and front[6] != "motorcycle" and front[2] <= 2 and 0 <= gap <= 10:
                            self.counts["filtering_opportunity_pair_samples"] += 1
                        # Order crossing on the same lane is a passive overtaking
                        # proxy. Filtering additionally requires a slow non-MC peer.
                        previous = self.previous.get((lane, pair))
                        if previous and previous[0] != back[5] and now-previous[1] <= 2*self.interval:
                            self.counts["order_crossing_overtake_proxy"] += 1
                            if front[6] == "motorcycle":
                                self.counts["motorcycle_order_crossing_overtake_proxy"] += 1
                            mc = back if back[6] == "motorcycle" else front
                            other = front if mc is back else back
                            if mc[6] == "motorcycle" and other[6] != "motorcycle" and other[2] <= 2 and mc[0] > other[0] and clearance >= 0:
                                self.counts["filtering_completion_proxy"] += 1
                        self.previous[(lane,pair)] = (back[5],now)
            for key in current:
                self.active.setdefault(key, now)
            for key in list(self.active):
                if key not in current:
                    duration = now-self.active.pop(key)
                    if duration >= 1:
                        self.counts[key[0]+"_episodes_ge_1s"] += 1
                        self.stats[key[0]+".duration_s"].add(duration)
        self.previous = {k:v for k,v in self.previous.items() if now-v[1] <= 2*self.interval}
        self.overhead += time.perf_counter()-started

    def export(self):
        return dict(sample_interval_s=self.interval, warmup_s=self.warmup,
                    scope="same-lane, non-internal lanes; pair metrics are operational proxies",
                    counts=dict(self.counts), distributions={k:v.export() for k,v in self.stats.items()},
                    collision_unique_vehicles=len(self.collision_ids), emergency_stop_unique_vehicles=len(self.emergency_ids),
                    teleport_unique_vehicles=len(self.teleport_ids), collection_wall_s=self.overhead,
                    first_vehicle_parameters=self.first_vehicle_parameters,
                    ongoing_episodes=len(self.active))
