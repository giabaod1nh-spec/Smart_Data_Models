"""Task 00 research definitions over canonical Silver measurements.

Pure calculations. No HTTP, source capture, controller defaults or calibration.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import math
import statistics

DEFINITION = "tccs-research-v1"
ROLE = "RUNTIME_DEMAND"
FLOW_TYPES = ("APPROACH_ARRIVAL", "STOP_LINE_CROSSING", "INTERSECTION_DEPARTURE")


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def metric(value, *, numerator=None, denominator=None, status=None, reasons=(), **extra):
    if value is not None and not number(value):
        raise ValueError("non-finite business metric")
    return dict(value=value, status=status or ("AVAILABLE" if value is not None else "NOT_APPLICABLE"),
                reasons=list(reasons), numerator=numerator, denominator=denominator, **extra)


def ratio(total, count, *, scale=1, reasons=(), **extra):
    return metric(scale * total / count if count > 0 else None, numerator=total, denominator=count,
                  status="PARTIAL" if count > 0 and reasons else None, reasons=reasons, **extra)


def unavailable(reason, status="UNAVAILABLE"):
    return metric(None, status=status, reasons=[reason])


@dataclass
class Distribution:
    """Sufficient statistics; bounded exact weighted histogram, never raw samples."""
    total: float = 0
    weight: float = 0
    maximum: float | None = None
    histogram: dict = field(default_factory=dict)
    exact: bool = True

    def add(self, value, weight=1):
        if not number(value) or value < 0 or weight <= 0:
            return
        self.total += value * weight
        self.weight += weight
        self.maximum = max(self.maximum if self.maximum is not None else value, value)
        if self.exact:
            self.histogram[value] = self.histogram.get(value, 0) + weight
            if len(self.histogram) > 10000:
                self.histogram.clear()
                self.exact = False

    def percentile(self, fraction):
        if not self.exact or not self.weight:
            return unavailable("NO_VALID_SAMPLES" if not self.weight else "EXACT_DISTRIBUTION_BUDGET_EXCEEDED")
        running = 0
        for value, weight in sorted(self.histogram.items()):
            running += weight
            if running + 1e-9 >= fraction * self.weight:
                return metric(value, numerator=running, denominator=self.weight, method="WEIGHTED_EMPIRICAL_CDF")


@dataclass
class LaneStats:
    density: Distribution = field(default_factory=lambda: Distribution(exact=False))
    density_seconds: float = 0
    vehicle_seconds: float = 0
    speed_seconds: float = 0
    speed_integral: float = 0
    measured_seconds: float = 0
    queue: Distribution = field(default_factory=Distribution)
    queued: Distribution = field(default_factory=Distribution)
    samples: int = 0
    speed_sum: float = 0
    speed_count: int = 0
    vehicles: int = 0
    stopped: int = 0
    censored_duration: float = 0
    composition: Counter = field(default_factory=Counter)
    methods: set = field(default_factory=set)
    scopes: set = field(default_factory=set)

    def sample(self, r):
        self.samples += 1
        self.methods.add((r.get("queue_measurement_method"), r.get("queue_scope")))
        self.scopes.update((s["intersection_id"], s["approach_id"]) for s in r.get("scopes", []))
        if number(r.get("speed_sum_all_kmh")) and number(r.get("valid_speed_count")):
            self.speed_sum += r["speed_sum_all_kmh"]
            self.speed_count += r["valid_speed_count"]
        if number(r.get("vehicle_count")) and number(r.get("actual_queued_vehicle_count")):
            self.vehicles += r["vehicle_count"]
            self.stopped += r["actual_queued_vehicle_count"]
        self.composition.update(r.get("vehicle_count_by_class") or {})

    def hold(self, r, duration):
        length, count = r.get("zone_length_m"), r.get("vehicle_count")
        if number(count) and count >= 0:
            self.vehicle_seconds += count * duration
            self.measured_seconds += duration
            if number(length) and length > 0:
                km = length / 1000
                self.density.add(count / km, km * duration)
                self.density_seconds += duration
            valid, speed = r.get("valid_speed_count"), r.get("speed_sum_all_kmh")
            if number(valid) and 0 < valid <= count and number(speed) and speed >= 0:
                self.speed_seconds += valid * duration
                self.speed_integral += speed * duration
        self.queue.add(r.get("queue_spatial_length_m"), duration)
        self.queued.add(r.get("actual_queued_vehicle_count"), duration)
        if r.get("queue_censored"):
            self.censored_duration += duration

    def metrics(self, expected):
        reasons = []
        if self.queue.weight + 1e-7 < expected:
            reasons.append("INCOMPLETE_LANE_TIME_COVERAGE")
        if self.censored_duration:
            reasons.append("QUEUE_ENVELOPE_CENSORED_OR_LOWER_BOUND")
        if len(self.methods) > 1:
            reasons.append("MIXED_QUEUE_MEASUREMENT_METHODS")
        missing = ["INCOMPLETE_LANE_TIME_COVERAGE"]
        return dict(
            average_density_veh_km_lane=ratio(self.density.total, self.density.weight,
                reasons=missing if self.density_seconds + 1e-7 < expected else []),
            valid_density_coverage_pct=ratio(self.density_seconds, expected, scale=100),
            time_weighted_speed_kmh=ratio(self.speed_integral, self.speed_seconds,
                reasons=missing if self.measured_seconds + 1e-7 < expected or
                self.speed_seconds + 1e-7 < self.vehicle_seconds else []),
            average_queue_spatial_length_m=ratio(self.queue.total, self.queue.weight, reasons=reasons),
            average_queued_vehicle_count=ratio(self.queued.total, self.queued.weight, reasons=reasons),
            p95_queue_spatial_length_m=self.queue.percentile(.95),
            maximum_queue_spatial_length_m=metric(self.queue.maximum),
            maximum_queued_vehicle_count=metric(self.queued.maximum),
            average_speed_kmh=ratio(self.speed_sum, self.speed_count),
            stopped_vehicle_ratio_pct=ratio(self.stopped, self.vehicles, scale=100),
            valid_queue_coverage_pct=ratio(self.queue.weight, expected, scale=100),
            censored_queue_duration_sec=metric(self.censored_duration),
        )


def trip_metrics(trips, lifecycle, start, end, cutoff):
    """Departure-cohort means and completion-window rate have separate populations."""
    eligible = {r["vehicle_id"]: r for r in trips if r.get("source_role") == ROLE}
    requests = {r["vehicle_id"]: r for r in lifecycle if r.get("source_role") == ROLE and
                r["outcome"] in {"REQUESTED", "INSERTION_PENDING", "REQUESTED_PENDING"} and
                number(r.get("planned_departure_time")) and start <= r["planned_departure_time"] < end}
    cohort = [eligible[v] for v in requests if v in eligible]
    completed = [r for r in cohort if r["outcome"] == "COMPLETED" and
                 number(r.get("arrival_time")) and r["arrival_time"] <= cutoff]
    missing_outcomes = len(requests) - len(cohort)
    missing_requests = sum(number(r.get("planned_departure_time")) and start <= r["planned_departure_time"] < end
                           and v not in requests for v, r in eligible.items())
    fields = {"average_waiting_time_sec": "waiting_time_sec", "average_travel_time_sec": "travel_time_sec",
              "average_time_loss_sec": "time_loss_sec"}
    metrics = {}
    for name, field_name in fields.items():
        values = []
        for r in completed:
            value = r.get(field_name)
            if not number(value) or value < 0:
                continue
            if field_name == "travel_time_sec" and (not number(r.get("actual_departure_time")) or
                    not math.isclose(value, r["arrival_time"] - r["actual_departure_time"], abs_tol=1e-6)):
                continue
            values.append(value)
        missing = len(completed) - len(values)
        metrics[name] = ratio(sum(values), len(values), missing_measurement_count=missing,
                              reasons=["MISSING_COMPLETED_TRIP_MEASUREMENT"] if missing else [])
        if missing and not values:
            metrics[name]["status"] = "UNAVAILABLE"
        if field_name == "travel_time_sec":
            metrics["median_travel_time_sec"] = metric(statistics.median(values) if values else None)
    inserted = [r for r in cohort if number(r.get("actual_departure_time")) and r["actual_departure_time"] <= cutoff]
    departures = [r["sumo_departure_delay_sec"] for r in inserted
                  if number(r.get("sumo_departure_delay_sec")) and r["sumo_departure_delay_sec"] >= 0]
    # Native delay handles SUMO discretization; signed planned-schedule deltas are retained separately.
    metrics["average_departure_delay_sec"] = ratio(sum(departures), len(departures),
        missing_measurement_count=len(inserted) - len(departures), method="SUMO_NATIVE_DEPART_DELAY")
    arrivals = sum(r["outcome"] == "COMPLETED" and number(r.get("arrival_time")) and
                   start <= r["arrival_time"] < end for r in eligible.values())
    metrics["throughput_veh_per_hour"] = ratio(arrivals, end - start, scale=3600)
    metrics["completion_ratio_pct"] = ratio(len(completed), len(requests), scale=100,
        reasons=["REQUEST_FINAL_OUTCOME_MISSING"] if missing_outcomes else [])
    metrics["insertion_ratio_pct"] = ratio(len(inserted), len(requests), scale=100)
    metrics["inserted_completion_ratio_pct"] = ratio(len(completed), len(inserted), scale=100)
    if missing_requests:
        for name in ("completion_ratio_pct", "insertion_ratio_pct", "inserted_completion_ratio_pct"):
            metrics[name] = unavailable("REQUEST_POPULATION_CANNOT_BE_RECONCILED")
        for name in fields:
            metrics[name]["status"] = "PARTIAL" if metrics[name]["value"] is not None else "UNAVAILABLE"
            metrics[name]["reasons"].append("REQUEST_POPULATION_CANNOT_BE_RECONCILED")
    outcomes = Counter(r["outcome"] for r in cohort)
    signed = [r["departure_delay_sec"] for r in inserted if number(r.get("departure_delay_sec"))]
    counts = dict(requested_vehicles=len(requests), inserted_vehicles=len(inserted), completed_trips=len(completed),
        unfinished_trips=outcomes["UNFINISHED"], pending_requests=outcomes["REQUESTED_PENDING"]+outcomes["INSERTION_PENDING"],
        removed_vehicles=outcomes["REMOVED"], failed_vehicles=outcomes["FAILED_INSERTION"]+outcomes["FAILED"],
        overflow_requests=outcomes["OVERFLOW"],
        cancelled_vehicles=outcomes["CANCELLED"], missing_final_outcomes=missing_outcomes,
        missing_request_records=missing_requests,
        completed_arrivals_in_window=arrivals, excluded_final_outcomes=len(trips) - len(eligible),
        teleport_vehicles=sum(bool(r.get("teleport_flag")) for r in cohort),
        final_outcome_counts=dict(outcomes), intended_departure_interval=[start, end],
        arrival_interval=[start, end], completion_cutoff_inclusive=cutoff,
        signed_departure_schedule_delta_sum_sec=sum(signed), signed_departure_schedule_delta_count=len(signed),
        signed_departure_schedule_delta_min_sec=min(signed) if signed else None,
        signed_departure_schedule_delta_max_sec=max(signed) if signed else None)
    if counts["teleport_vehicles"]:
        for name in fields:
            if metrics[name]["value"] is not None:
                metrics[name]["status"] = "PARTIAL"
                metrics[name]["reasons"].append("COHORT_CONTAINS_TELEPORTED_VEHICLES")
    return metrics, counts


def tccs_unavailable():
    return dict(pcu_flow_pcu_h=unavailable("DESIGN_SPEED_CATEGORY_AND_VEHICLE_CLASS_PROFILE_UNRESOLVED"),
        saturation_flow_pcu_h=unavailable("F2_GEOMETRY_ADJUSTMENT_FACTORS_AND_APPLICABLE_LANE_METHOD_MISSING"),
        empirical_saturation_flow_pcu_h=unavailable("SATURATED_DISCHARGE_SELECTION_METHOD_NOT_DEFINED"),
        effective_green_sec=unavailable("APPLICABLE_PROTECTED_MOVEMENT_AND_COMPLETE_CYCLE_NOT_ESTABLISHED"),
        capacity_pcu_h=unavailable("VALID_SATURATION_FLOW_AND_EFFECTIVE_GREEN_REQUIRED"),
        degree_of_saturation=unavailable("VALID_ARRIVAL_PCU_FLOW_AND_CAPACITY_REQUIRED"),
        model_delay_sec=unavailable("F5_QUALIFIED_LANE_REQUIRED"),
        los=unavailable("VALID_TCCS_MODEL_DELAY_REQUIRED"))
