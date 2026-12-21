"""
trip_collector.py — Accumulate trip / waiting metrics from TraCI.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Set

log = logging.getLogger(__name__)


class TripCollector:
    def __init__(self, max_records: int = 5000, *, detailed: bool = False):
        self.max_records = max_records
        self.records: List[dict] = []
        self.total_exited = 0
        self._seen_depart: Set[str] = set()
        self._depart_time: Dict[str, float] = {}
        self.detailed = detailed
        self.total_waiting_seconds = 0.0
        self.completed_travel_seconds = 0.0
        self.completed_trips_with_time = 0
        self._wait_by_vehicle = {}
        self._last_sim_t = 0.0

    def enable_measurements(self, sink, demand) -> None:
        """Separate facts; the legacy preview and active waiting API stay unchanged."""
        self._measurement_sink = sink
        self._measurement_demand = demand
        self._measurement_active = {}
        self._measurement_teleported = set()

    def _measurement_base(self, vid):
        request = self._measurement_demand._requests.get(vid)
        return dict(vehicle_id=vid,
                    vehicle_class=request.vehicle_type if request else None,
                    planned_departure_time=request.scheduled_departure if request else None,
                    actual_departure_time=None, arrival_time=None, travel_time_sec=None,
                    waiting_time_sec=None, time_loss_sec=None, departure_delay_sec=None,
                    teleport_flag=vid in self._measurement_teleported,
                    source_role=("RUNTIME_DEMAND" if request else
                                 "SYNTHETIC_INCIDENT" if vid.startswith("incident_") else
                                 "EMERGENCY" if vid.startswith("ev_") else "OTHER_SUMO_INPUT"))

    def on_demand_measurement(self, vid, outcome, sim_t, **details):
        self._measurement_sink("lifecycle", dict(self._measurement_base(vid),
            outcome=outcome, simulation_time=sim_t, **details))

    def measurement_departed(self, t, vid, now):
        record = self._measurement_base(vid)
        # Cache public identity before any rain/workzone vType clone disappears.
        record["vehicle_class"] = t.vehicle.getTypeID(vid)
        record.update(outcome="ACTIVE", simulation_time=now, first_observed_time=now,
                      quality="LIVE_TOTALS_PENDING_TRIPINFO")
        self._measurement_active[vid] = record
        self._measurement_sink("lifecycle", dict(record))

    def measurement_class(self, vid):
        return self._measurement_active.get(vid, {}).get("vehicle_class")

    def measurement_role(self, vid):
        return self._measurement_active.get(vid, {}).get("source_role", "UNKNOWN")

    def measurement_cache(self, vid, values, tc, now):
        record = self._measurement_active.get(vid)
        if record is None:
            return
        depart = values.get(tc.VAR_DEPARTURE)
        if isinstance(depart, (float, int)) and depart >= 0:
            record["actual_departure_time"] = depart
            planned = record["planned_departure_time"]
            delay = values.get(tc.VAR_DEPART_DELAY)
            if planned is None and isinstance(delay, (float, int)) and delay >= 0:
                planned = depart - delay
                record["planned_departure_time"] = planned
            record["departure_delay_sec"] = depart - planned if planned is not None else None
        # Native timeLoss while the vehicle still exists. Total waiting is filled
        # from TripInfo, never from the accumulated-waiting memory window.
        loss = values.get(tc.VAR_TIMELOSS)
        record["last_observed_time_loss_sec"] = loss if isinstance(loss, (float, int)) and loss >= 0 else None
        record["last_observed_time"] = now

    def measurement_step(self, now, states, arrived, starting, teleporting):
        for vid in starting:
            self._measurement_teleported.add(vid)
            if vid in self._measurement_active:
                self._measurement_active[vid]["teleport_flag"] = True
                self._measurement_sink("lifecycle", dict(self._measurement_active[vid],
                    outcome="TELEPORT_STARTED", simulation_time=now))
        for vid in arrived:
            record = self._measurement_active.pop(vid, self._measurement_base(vid))
            # getTime() labels the *end* of a TraCI step. SUMO TripInfo will supply
            # the exact native arrival/duration, including its time-step convention.
            record.update(outcome="COMPLETED", simulation_time=now,
                          arrival_observed_time=now, revision=1,
                          quality="TERMINAL_TOTALS_PENDING_TRIPINFO")
            self._measurement_sink("trips", dict(record))
        for vid in list(self._measurement_active):
            if vid not in states and vid not in teleporting:
                record = self._measurement_active.pop(vid)
                self._depart_time.pop(vid, None)
                self._seen_depart.discard(vid)
                record.update(outcome="REMOVED", simulation_time=now, revision=1,
                              quality="DISAPPEARED_WITHOUT_ARRIVAL_TOTALS_PENDING")
                self._measurement_sink("trips", dict(record))

    def measurement_cutoff(self, now):
        for record in self._measurement_active.values():
            self._measurement_sink("trips", dict(record, outcome="UNFINISHED", revision=1,
                simulation_time=now, cutoff=now, quality="RIGHT_CENSORED_TOTALS_PENDING_TRIPINFO"))
        for vid, state in self._measurement_demand._research_states.items():
            if state not in ("running", "arrived", "removed"):
                outcome = {"application_pending": "REQUESTED_PENDING", "sumo_pending": "INSERTION_PENDING",
                           "rejected": "FAILED_INSERTION", "cancelled": "CANCELLED", "overflow": "OVERFLOW"}.get(state, "UNKNOWN")
                self._measurement_sink("trips", dict(self._measurement_base(vid),
                    outcome=outcome, revision=1, simulation_time=now, cutoff=now,
                    quality="NOT_DEPARTED", demand_state=state))

    def measurement_tripinfo(self, attributes, cutoff):
        def number(key):
            try:
                value = float(attributes[key])
                return value if value >= 0 else None
            except (KeyError, ValueError):
                return None
        vid = attributes["id"]
        record = self._measurement_active.pop(vid, self._measurement_base(vid))
        depart, arrival = number("depart"), number("arrival")
        planned = record["planned_departure_time"]
        if planned is None and depart is not None and number("departDelay") is not None:
            planned = depart - number("departDelay")
        vaporized = attributes.get("vaporized", "")
        outcome = ("REMOVED" if vaporized and vaporized != "end" else "COMPLETED" if arrival is not None else
                   "UNFINISHED" if depart is not None else "INSERTION_PENDING")
        record.update(vehicle_class=record["vehicle_class"] or attributes.get("vType"),
            planned_departure_time=planned, actual_departure_time=depart, arrival_time=arrival,
            travel_time_sec=number("duration") if depart is not None else None,
            waiting_time_sec=number("waitingTime") if depart is not None else None,
            time_loss_sec=number("timeLoss") if depart is not None else None,
            departure_delay_sec=depart-planned if depart is not None and planned is not None else None,
            sumo_departure_delay_sec=number("departDelay"), outcome=outcome,
            simulation_time=arrival if arrival is not None else cutoff, cutoff=cutoff,
            revision=2, quality="SUMO_TRIPINFO" if outcome == "COMPLETED" else "SUMO_TRIPINFO_CENSORED",
            native_vtype=attributes.get("vType"), vaporized_reason=vaporized or None,
            teleport_flag=vid in self._measurement_teleported)
        self._measurement_sink("trips", record)

    def on_step(self, traci_module, sim_t: float) -> None:
        try:
            for vid in traci_module.simulation.getDepartedIDList():
                self._depart_time[vid] = sim_t
                self._seen_depart.add(vid)
                if self.detailed:
                    from traci.constants import VAR_SPEED
                    existing = traci_module.vehicle.getSubscriptionResults(vid) or {}
                    traci_module.vehicle.subscribe(vid, list(set(existing) | {VAR_SPEED}))
        except Exception:
            pass

        try:
            arrived = list(traci_module.simulation.getArrivedIDList())
        except Exception:
            arrived = []

        for vid in arrived:
            self.total_exited += 1
            self._seen_depart.discard(vid)
            depart = self._depart_time.pop(vid, None)
            travel = round(sim_t - depart, 2) if depart is not None else None
            waiting = self._wait_by_vehicle.pop(vid, 0.0) if self.detailed else None
            if travel is not None:
                self.completed_travel_seconds += travel
                self.completed_trips_with_time += 1
            time_loss = None
            vtype = None
            try:
                # Arrived vehicles may already be gone; best-effort from last known
                pass
            except Exception:
                pass
            rec = {
                "vehicle_id": vid,
                "depart_sim_t": depart,
                "arrive_sim_t": sim_t,
                "travel_time_sec": travel,
                "waiting_time_sec": waiting,
                "time_loss_sec": time_loss,
                "vehicle_type": vtype,
            }
            self.records.append(rec)
            if len(self.records) > self.max_records:
                self.records = self.records[-self.max_records :]

        # Sample waiting time for active vehicles into optional side channel
        if self.detailed:
            from traci.constants import VAR_SPEED
            import configuration.config as cfg
            dt = max(0.0, sim_t - self._last_sim_t)
            for vid, data in traci_module.vehicle.getAllSubscriptionResults().items():
                if float(data.get(VAR_SPEED, float("inf"))) < cfg.HALTING_SPEED_MS:
                    self.total_waiting_seconds += dt
                    self._wait_by_vehicle[vid] = self._wait_by_vehicle.get(vid, 0.0) + dt
            self._last_sim_t = sim_t
        try:
            for vid in traci_module.vehicle.getIDList():
                if vid not in self._depart_time:
                    self._depart_time[vid] = sim_t
        except Exception:
            pass

    def snapshot_waiting_stats(self, traci_module) -> Dict[str, Any]:
        waits: List[float] = []
        try:
            for vid in traci_module.vehicle.getIDList():
                try:
                    waits.append(float(traci_module.vehicle.getAccumulatedWaitingTime(vid)))
                except Exception:
                    pass
        except Exception:
            pass
        if not waits:
            return {"active_waiting_mean_sec": 0.0, "active_waiting_max_sec": 0.0}
        return {
            "active_waiting_mean_sec": round(sum(waits) / len(waits), 2),
            "active_waiting_max_sec": round(max(waits), 2),
        }
