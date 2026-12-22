"""Progressive and terminal analytics in the existing Gold runtime and writer lease.

Reads canonical facts in bounded pages; publishes through GoldClickHouseRepository.
Scheduling stays inside the existing Gold owner; no additional checkpoint database or serving process.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import json
from contextvars import ContextVar
from pathlib import Path

from de.gold.research import (DEFINITION, FLOW_TYPES, LaneStats, metric, number, ratio,
                              tccs_unavailable, trip_metrics, unavailable)
from de.silver.analytics import digest
from de.silver.archive_resolver import ArchiveResolver
from de.silver.repositories import SilverClickHouseRepository
from de.gold_runtime.analytics_progress import operational_windows, progress_plan


_fence = ContextVar('analytics_owner_fence', default=None)


def check_owner(*, fresh=True):
    fence = _fence.get()
    verify = None if fence is None else (fence.verify if fresh else getattr(fence, 'alive', fence.verify))
    if verify is not None and not verify():
        raise InterruptedError('Gold analytical work cancelled or owner lost')


def writer_repository(processor):
    from de.gold_runtime.repositories import GoldClickHouseRepository
    settings = processor.silver_settings.model_copy(update={
        'clickhouse_user': processor.settings.analytics_writer_user,
        'clickhouse_password': processor.settings.analytics_writer_password,
    })
    gold = GoldClickHouseRepository(settings)
    gold.connect()
    return gold


def source_signature(parents):
    return hashlib.sha256(",".join(sorted({f"{p['event_id']}:{p['revision']}" for p in parents})).encode()).hexdigest()


def implementation_identity():
    from de.gold import delay, research, tccs
    from de.gold_runtime import analytics_progress
    return digest([Path(__file__).read_text(encoding="utf-8"),
                   Path(delay.__file__).read_text(encoding="utf-8"),
                   Path(analytics_progress.__file__).read_text(encoding="utf-8"),
                   Path(research.__file__).read_text(encoding="utf-8"),
                   Path(tccs.__file__).read_text(encoding="utf-8")])


class WindowSource:
    """Reuse one verified source snapshot across grains and overlapping windows."""

    def __init__(self, repo, run, parents):
        self.repo, self.run, self.parents = repo, run, parents
        self.pages = {}
        self.remaining = 48 * 1024 * 1024

    def iter_analytics(self, run, family, *, parents, batch_size, start=None, end=None, overlap=False):
        if run != self.run or parents is not self.parents:
            raise ValueError("Window source identity changed")
        if family not in self.pages:
            # Keep compact JSON only. Large families fall back to bounded SQL reads.
            rows = []
            budget = self.remaining
            for index, row in enumerate(self.repo.iter_analytics(
                    run, family, parents=parents, batch_size=5000)):
                if index % 1000 == 0:
                    check_owner()
                raw = row["record_json"]
                budget -= len(raw.encode("utf8")) + 512
                if budget < 0:
                    rows = None
                    break
                rows.append((row["measurement_time"], row.get("start_time"), row.get("end_time"),
                             raw, row["intersection_id"], row["approach_id"]))
            if rows is not None:
                self.remaining = budget
            self.pages[family] = rows
        if self.pages[family] is None:
            yield from self.repo.iter_analytics(run, family, parents=parents, batch_size=batch_size,
                                                start=start, end=end, overlap=overlap)
            return
        for time, left, right, raw, node, arm in self.pages[family]:
            if overlap and family == "signal_intervals":
                if (start is not None and right <= start) or (end is not None and left >= end):
                    continue
            elif (start is not None and time < start) or (end is not None and time >= end):
                continue
            yield dict(record_json=raw, intersection_id=node, approach_id=arm)


def records(repo, run, family, parents, **kwargs):
    # The source is already pinned to verified parents. Revalidate the lease at
    # each bounded page, while checking stop/OS ownership for every decoded row.
    # Writes and the publication barrier always perform a fresh lease SELECT.
    for index, row in enumerate(repo.iter_analytics(run, family, parents=parents,
                                                  batch_size=5000, **kwargs)):
        check_owner(fresh=index % 1000 == 0)
        yield dict(json.loads(row["record_json"]), _intersection=row["intersection_id"],
                   _approach=row["approach_id"])
    check_owner()


def expected_lanes(context):
    scopes = defaultdict(set)
    for node in context.participants:
        tls = context.catalog["node_to_tls"][node]
        for approach, edges in context.catalog["sensing_edges"][tls].items():
            for edge in edges:
                scopes[edge].add((node, approach))
    lanes = {}
    for edge in context.catalog["edges"]:
        if edge["id"] in scopes:
            for index in range(edge["numLanes"]):
                lanes[f"{edge['id']}_{index}"] = scopes[edge["id"]]
    if not lanes:
        raise ValueError("archived sensing topology has no measurement lanes")
    return lanes


def scope_keys(lane, lanes):
    yield ("lane", lane)
    yield ("network", "MONITORED_LANES_ALL_SOURCE_ROLES")
    scopes = lanes[lane]
    # Ambiguous scopes stay in the deduplicated network population only.
    if len(scopes) == 1:
        node, approach = next(iter(scopes))
        yield ("intersection", node)
        yield ("direction", node + "/" + approach)


def lane_window(repo, run, parents, lanes, start, end, max_gap):
    stats, expected, zones = {}, Counter(), {}
    for lane in lanes:
        for key in scope_keys(lane, lanes):
            stats.setdefault(key, LaneStats())
            expected[key] += end - start
    previous = {}
    boundaries = defaultdict(dict)

    def hold(lane, old, until):
        gap = until - old["simulation_time"]
        duration = max(0, min(end, until) - max(start, old["simulation_time"]))
        if gap < -1e-9:
            raise ValueError("lane measurement time regressed")
        if duration > 0 and gap <= max_gap + 1e-9:
            for key in scope_keys(lane, lanes):
                stats[key].hold(old, duration)

    # Read one predecessor interval and one successor interval without shifting time.
    for r in records(repo, run, "lane_samples", parents, start=max(0, start-max_gap), end=end+max_gap):
        lane = r["lane_id"]
        if lane not in lanes:
            raise ValueError("Silver lane is outside archived measurement population")
        if {(s["intersection_id"],s["approach_id"]) for s in r.get("scopes", [])} != lanes[lane]:
            raise ValueError("lane spatial mapping differs from archived sensing scopes")
        zone = r["measurement_zone_id"]
        if lane in zones and zones[lane] != zone:
            raise ValueError("overlapping/multiple lane zones need an explicit spatial mapping")
        zones[lane] = zone
        for label, boundary in (("initial", start), ("final", end)):
            if abs(r["simulation_time"] - boundary) < 1e-7:
                counts = r.get("vehicle_count_by_class")
                if isinstance(counts, dict) and sum(counts.values()) == r.get("vehicle_count"):
                    boundaries[lane][label] = counts
        if lane in previous:
            if r["simulation_time"] == previous[lane]["simulation_time"]:
                raise ValueError("duplicate lane timestamp needs a non-overlapping measurement method")
            hold(lane, previous[lane], r["simulation_time"])
        if start <= r["simulation_time"] < end:
            for key in scope_keys(lane, lanes):
                stats[key].sample(r)
        previous[lane] = r
    for lane, last in previous.items():
        if last["simulation_time"] < end:
            hold(lane, last, end)
    result = {}
    for key, state in stats.items():
        body = dict(metrics=state.metrics(expected[key]),
            population_scope="LANE_SEGMENT" if key[0] == "lane" else "MONITORED_LANE_TIME_POOLED_MEAN",
            expected_lane_duration_sec=expected[key], valid_lane_duration_sec=state.queue.weight,
            sample_count=state.samples, vehicle_class_sample_counts=dict(state.composition),
            queue_methods=sorted(state.methods, key=str), scopes=sorted(state.scopes),
            queue_aggregation="TIME_WEIGHTED_LANE_ENVELOPES_NOT_APPROACH_CONTINUOUS_QUEUE",
            los_assessment_valid_lane_count=0,
            los_assessment_expected_lane_count=round(expected[key]/(end-start)),
            measurement_zone_id=zones.get(key[1]) if key[0] == "lane" else None)
        body["metrics"]["network_total_queued_vehicle_count"] = unavailable(
            "COMMON_TIME_SPATIAL_AGGREGATION_NOT_IMPLEMENTED", "NOT_APPLICABLE")
        # Min/max/P95 share censor and coverage qualifications with the mean.
        for name in ("p95_queue_spatial_length_m", "maximum_queue_spatial_length_m", "maximum_queued_vehicle_count"):
            m = body["metrics"][name]
            if m["value"] is not None and body["metrics"]["average_queue_spatial_length_m"]["reasons"]:
                m["status"] = "PARTIAL"
                m["reasons"] += body["metrics"]["average_queue_spatial_length_m"]["reasons"]
        if state.queue.weight + 1e-7 < expected[key]:
            for name in ("average_speed_kmh", "stopped_vehicle_ratio_pct"):
                if body["metrics"][name]["value"] is not None:
                    body["metrics"][name]["status"] = "PARTIAL"
                    body["metrics"][name]["reasons"].append("INCOMPLETE_MONITORED_SAMPLE_TIME_COVERAGE")
        if not state.queue.weight:
            for name in ("average_queue_spatial_length_m", "average_queued_vehicle_count",
                         "maximum_queue_spatial_length_m", "maximum_queued_vehicle_count"):
                body["metrics"][name] = unavailable("NO_VALID_LANE_TIME_MEASUREMENTS")
        if not state.samples:
            for name in ("average_speed_kmh", "stopped_vehicle_ratio_pct"):
                body["metrics"][name] = unavailable("NO_LANE_SAMPLES_FOR_EXPECTED_POPULATION")
        elif state.speed_count < state.vehicles and state.speed_count:
            body["metrics"]["average_speed_kmh"]["status"] = "PARTIAL"
            body["metrics"]["average_speed_kmh"]["reasons"].append("MISSING_VEHICLE_SPEED_MEASUREMENTS")
        if key[0] == "lane":
            body["lane_inventory"] = boundaries.get(key[1], {})
        result[key] = body
    return result


def traffic_window(repo, run, parents, start, end, context, *, engineering=None, engineering_compatible=False):
    """Flow scopes and physical-link duration unions are never mixed crossing types."""
    flow = defaultdict(lambda: {kind: Counter() for kind in FLOW_TYPES})
    service = defaultdict(dict)
    residual = defaultdict(dict)
    movement_lanes = {}
    expected_links = defaultdict(set)
    pcu_counts = defaultdict(lambda: defaultdict(Counter))
    losses = defaultdict(lambda: defaultdict(Counter))
    # An unresolved transition bracket can affect both adjacent windows.
    unknown = sum(1 for r in records(repo, run, "quality_events", parents)
                  if r.get("kind") == "UNRESOLVED_CROSSING" and
                  r.get("time_upper_bound", r["simulation_time"]) >= start and
                  r.get("time_lower_bound", r["simulation_time"]) < end)
    episode_ids = defaultdict(set)

    def keys(r):
        node, approach = r.get("intersection_id", r.get("_intersection")), r.get("approach_id", r.get("_approach"))
        yield ("network", "MONITORED_LANES_ALL_SOURCE_ROLES")
        if node:
            yield ("intersection", node)
        if node and approach:
            yield ("direction", node + "/" + approach)
        if r.get("movement_id"):
            yield ("movement", r["movement_id"])
        if engineering is not None and r.get("lane_id"):
            yield ("lane", r["lane_id"])

    if context is not None:
        for c in context.catalog["connections"]:
            tls = c.get("tl")
            node = context.catalog["tls_to_node"].get(tls)
            if node not in context.participants or c.get("linkIndex") is None:
                continue
            lane = f"{c['from']}_{c['fromLane']}"
            approach = next((a for a, e in context.catalog["approach_edges"][tls].items() if e == c["from"]), None)
            movement = f"{tls}/{lane}>{c['to']}_{c['toLane']}/{c.get('dir')}"
            for key in keys(dict(intersection_id=node, approach_id=approach, movement_id=movement, lane_id=lane)):
                expected_links[key].add((tls, c["linkIndex"]))

    # Sample snapshots include events at their timestamp. Balance uses (a,b],
    # while the existing flow and trip metrics retain [a,b).
    served_balance = defaultdict(Counter)
    for r in records(repo, run, "crossings", parents, start=start, end=end+1e-7):
        if r["crossing_type"] == "STOP_LINE_CROSSING" and r.get("lane_id") and start < r["simulation_time"] <= end:
            served_balance[r["lane_id"]][r.get("vehicle_class") or "UNKNOWN"] += 1
        if r["simulation_time"] >= end:
            continue
        for key in keys(r):
            if r["crossing_type"] == "STOP_LINE_CROSSING" and r.get("lane_id"):
                lane = losses[key][r["lane_id"]]
                lane["served"] += 1
                loss = r.get("approach_time_loss_sec")
                if number(loss) and loss >= 0:
                    lane["seconds"] += loss
                    lane["matched"] += 1
            flow[key][r["crossing_type"]][r.get("vehicle_class") or "UNKNOWN"] += 1
            pcu_counts[key][r["crossing_type"]][(r.get("intersection_id",r.get("_intersection")),
                r.get("approach_id",r.get("_approach")),r.get("vehicle_class"))] += 1
    # A contiguous non-green interval proves the episode end; G↔g remains green.
    from de.gold.tccs import completed_green_episodes
    for episode in completed_green_episodes(records(repo, run, "signal_intervals", parents)):
        if start <= episode["end_time"] < end:
            physical = (episode["tls_id"],episode["link_index"])
            targets = {key for key, links in expected_links.items() if physical in links} if expected_links else set(keys(episode))
            for key in targets:
                episode_ids[key].add((*physical,episode["end_time"]))
    for r in records(repo, run, "signal_intervals", parents, start=start, end=end, overlap=True):
        overlap = max(0, min(end, r["end_time"]) - max(start, r["start_time"]))
        if not overlap:
            continue
        identity = (r["tls_id"], r["link_index"], r["start_time"], r["end_time"])
        entry = (r["signal_state"], overlap, r["end_time"],
                 not r.get("left_censored") and not r.get("right_censored"), r["start_time"], r["end_time"])
        movement_lanes[r["movement_id"]] = (r["tls_id"], r["link_index"], r["lane_id"])
        for key in keys(r):
            if identity in service[key] and service[key][identity] != entry:
                raise ValueError("physical signal link has divergent service intervals")
            service[key][identity] = entry
    # Residual is lane-level at a real green end, never apportioned to movements.
    for r in records(repo, run, "residual_queues", parents, start=start, end=end):
        if context is not None and r.get("_intersection"):
            tls = context.catalog["node_to_tls"][r["_intersection"]]
            r["approach_id"] = next((a for a,e in context.catalog["approach_edges"][tls].items()
                                     if e == r["lane_id"].rsplit("_",1)[0]), None)
        identity = (r["tls_id"], r["link_index"], r["lane_id"], r["green_end_time"])
        for key in keys(r):
            # Several physical links can serve the same lane at the same end.
            residual[key][(r["tls_id"], r["lane_id"], r["green_end_time"])] = r
        for movement, physical in movement_lanes.items():
            if physical == identity[:3]:
                residual[("movement", movement)][identity] = r
    result = {}
    for key in set(flow) | set(service) | set(residual) | set(expected_links) | set(episode_ids):
        metrics = {}
        counts = {kind: dict(flow[key][kind]) for kind in FLOW_TYPES}
        for kind, name in zip(FLOW_TYPES, ("approach_arrival_flow_veh_h", "stop_line_served_flow_veh_h", "intersection_departure_flow_veh_h")):
            # Approach arrival cannot be allocated to a turning movement without route evidence.
            if key[0] == "movement" and kind == "APPROACH_ARRIVAL":
                metrics[name] = unavailable("ARRIVAL_DEMAND_NOT_ALLOCATED_TO_MOVEMENT")
            else:
                metrics[name] = ratio(sum(counts[kind].values()), end-start, scale=3600,
                    reasons=["UNRESOLVED_CROSSINGS_UNKNOWN_SCOPE_IN_WINDOW"] if unknown else [])
        duration = Counter()
        links = defaultdict(list)
        for identity, (state, dt, event_end, complete, raw_start, raw_end) in service[key].items():
            duration[state] += dt
            links[identity[:2]].append((max(start, raw_start), min(end, raw_end)))
        for intervals in links.values():
            intervals.sort()
            if any(a[1] > b[0] + 1e-8 for a, b in zip(intervals, intervals[1:])):
                raise ValueError("overlapping physical signal intervals")
        observed = sum(duration.values())
        expected = len(expected_links.get(key, set(links)))*(end-start)
        service_reasons = ["INCOMPLETE_PHYSICAL_LINK_TIME_COVERAGE"] if (
            abs(observed-expected) > 1e-7 or key in expected_links and set(links) != expected_links[key]) else []
        for state, name in (("G", "protected_green_sec"), ("g", "permissive_green_sec"),
                            ("r", "red_sec"), ("y", "yellow_sec")):
            metrics[name] = (metric(duration[state], status="PARTIAL" if service_reasons else "AVAILABLE",
                                   reasons=service_reasons, duration_unit="PHYSICAL_LINK_SECONDS")
                             if links else unavailable("NO_SIGNAL_INTERVALS_FOR_SCOPE"))
        metrics["observed_green_service_ratio_pct"] = ratio(duration["G"]+duration["g"], observed, scale=100,
                                                           reasons=service_reasons)
        metrics["completed_service_episodes"] = metric(len(episode_ids[key])) if links or episode_ids[key] else unavailable("NO_SIGNAL_INTERVALS_FOR_SCOPE")
        residual_values = [r["actual_queued_vehicle_count"] for r in residual[key].values()
                           if number(r.get("actual_queued_vehicle_count"))]
        residual_censored = sum(bool(r.get("queue_censored")) for r in residual[key].values())
        metrics["observed_residual_queue_veh"] = ratio(sum(residual_values), len(residual_values),
            reasons=["RESIDUAL_QUEUE_IS_CENSORED_OR_LOWER_BOUND"] if residual_censored else [],
            method="GREEN_END_LANE_OBSERVATION_NOT_MOVEMENT_ALLOCATION_OR_F6_MODEL")
        metrics.update(tccs_unavailable())
        if key[0] in ("direction", "intersection", "lane"):
            # Keep simulation evidence separate from F.5 model_delay_sec and LOS.
            samples = losses[key]
            valid = {k: v for k, v in samples.items() if v["matched"]}
            if valid:
                worst = max(sorted(valid), key=lambda k: valid[k]["seconds"] / valid[k]["matched"])
                item = valid[worst]
                reasons = ["UNRESOLVED_CROSSINGS_UNKNOWN_SCOPE_IN_WINDOW"] if unknown else []
                if any(v["matched"] != v["served"] for v in samples.values()):
                    reasons.append("UNMATCHED_APPROACH_ENTRIES")
                metrics["critical_lane_loss_sec"] = ratio(item["seconds"], item["matched"],
                    lane_id=worst, samples={k: dict(v) for k, v in samples.items()},
                    reasons=reasons)
            else:
                metrics["critical_lane_loss_sec"] = unavailable(
                    "UNRESOLVED_CROSSINGS_UNKNOWN_SCOPE_IN_WINDOW" if unknown else "NO_MATCHED_APPROACH_ENTRIES")
            metrics["matched_crossings_pct"] = ratio(sum(v["matched"] for v in samples.values()),
                sum(counts["STOP_LINE_CROSSING"].values()), scale=100)
        if engineering is not None:
            from de.gold.tccs import engineering_pcu
            for kind, name in zip(FLOW_TYPES,("approach_arrival_flow_pcu_h","stop_line_served_flow_pcu_h","intersection_departure_flow_pcu_h")):
                events = (dict(intersection_id=node,approach_id=approach,vehicle_class=vehicle,count=n)
                          for (node,approach,vehicle),n in pcu_counts[key][kind].items())
                metrics[name] = (unavailable("ARRIVAL_DEMAND_NOT_ALLOCATED_TO_MOVEMENT")
                    if key[0]=="movement" and kind=="APPROACH_ARRIVAL" else engineering_pcu(events,engineering,
                        duration=end-start,compatible=engineering_compatible,unresolved=bool(unknown)))
            metrics["pcu_flow_pcu_h"] = unavailable("SELECT_SEPARATE_ARRIVAL_STOP_LINE_OR_DEPARTURE_PCU_FLOW", "NOT_APPLICABLE")
        result[key] = dict(metrics=metrics, crossing_class_counts=counts, physical_signal_links=len(links),
            crossing_class_flows_veh_h={kind: {c: n*3600/(end-start) for c,n in classes.items()}
                                       for kind, classes in counts.items()}, signal_state_durations_sec=dict(duration),
            observed_signal_link_duration_sec=observed, expected_signal_link_duration_sec=expected,
            unknown_scope_quality_event_count=unknown, residual_queue_sample_count=len(residual_values))
        result[key]["residual_queue_censored_sample_count"] = residual_censored
        if key[0] == "lane":
            result[key]["served_balance_by_class"] = dict(served_balance[key[1]])
    return result


def merge_window(lane, traffic):
    for key, body in traffic.items():
        target = lane.setdefault(key, dict(metrics={}, population_scope="CONTROLLED_BOUNDARIES_AND_PHYSICAL_SIGNAL_LINKS"))
        target["metrics"].update(body["metrics"])
        target.update({k: v for k, v in body.items() if k != "metrics"})
    for key, body in lane.items():
        body["metrics"].update({k: v for k, v in tccs_unavailable().items() if k not in body["metrics"]})
    return lane


def materialize_run(processor, run_id, *, provisional=False):
    """One frozen source-prefix snapshot, or final terminal evaluation."""
    if processor.namespace != "live" or not processor.lock.verify():
        raise ValueError("live Gold writer lease required")
    from de.silver.config import validate_namespace_id
    validate_namespace_id(run_id)
    repo = SilverClickHouseRepository(processor.silver_settings)
    gold = None
    token = _fence.set(processor.lock)
    try:
        repo.connect()
        gold = writer_repository(processor)
        gold.verify_analytics_schema()
        parents = repo._analytics_parents(run_id)
        completeness = repo.analytics_completeness(run_id, parents=parents) if not provisional else None
        if not provisional and completeness["status"] != "COMPLETE":
            gold.revoke_analytics(run_id, "SILVER_TERMINAL_INCOMPLETE_OR_SOURCE_INVALIDATED")
            return dict(status="UNAVAILABLE", completeness=completeness)
        resolver = ArchiveResolver(Path(repo.settings.v1_archive_root))
        manifest = json.loads((resolver.root / "runs" / run_id / "run_manifest.json").read_text(encoding="utf-8"))
        context = resolver.resolve(run_id, manifest["topologyDigest"])
        if not provisional and context.registry_status not in ('COMPLETE', 'STOPPED'):
            gold.revoke_analytics(run_id, "RUN_NOT_COMPLETE")
            return dict(status="UNAVAILABLE", reason="RUN_NOT_COMPLETE")
        measurement = context.manifest.get("measurement", {})
        through_batch = 0
        stage = 'FINAL' if context.registry_status == 'COMPLETE' else 'STOPPED_FINAL'
        if provisional:
            progress = repo.analytics_progress(run_id, parents=parents)
            plan = progress_plan(measurement, progress['safe_time'], context.registry_status,
                                 source_status=progress['status'])
            if plan['status'] != 'READY':
                return plan
            parents, through_batch = progress['parents'], progress['through_batch']
            cutoff = plan['cutoff']
            if through_batch == 0:
                return dict(status='WAITING_FOR_SILVER', reason='NO_ACKNOWLEDGED_SOURCE_PREFIX')
            stage = 'PROVISIONAL' if context.registry_status == 'RUNNING' else 'INTERRUPTED_PREFIX'
            completeness = dict(status='PREFIX_ACKNOWLEDGED', source_through_batch=through_batch,
                                terminal_complete=False, safe_source_time=progress['safe_time'])
        else:
            cutoff = completeness['actual_cutoff']
        sig = source_signature(parents)
        cadence, step = measurement.get("observation_interval_sec"), measurement.get("simulation_step_length")
        if not all(number(x) and x > 0 for x in (cutoff, cadence, step)):
            raise ValueError("valid actual cutoff, sampling cadence and simulation step required")
        from de.gold import research
        from de.gold import tccs
        engineering, engineering_compatible = tccs.inventory_for_run(context)
        engineering_identity = digest(engineering)
        from de.gold_runtime import analytics_progress
        implementation = implementation_identity()
        prior = gold.analytics_snapshot(run_id) if provisional else None
        if (prior and prior['status'] == 'PUBLISHED'
                and prior['metadata'].get('publication_stage') == stage
                and prior['metadata'].get('lifecycle_status') == context.registry_status
                and prior['metadata'].get('actual_cutoff', -1) >= cutoff
                and prior['metadata'].get('manifest_identity') == context.manifest_identity
                and prior['metadata'].get('source_signature') == source_signature([
                    p for p in parents if p['sequence'] <= prior['metadata'].get('source_through_batch', 0)])
                and prior['metadata'].get('materializer_implementation_identity') == implementation
                and prior['metadata'].get('engineering_inventory_identity') == engineering_identity):
            return dict(status='PUBLISHED', result_id=prior['result_id'], idempotent=True,
                        actual_cutoff=prior['metadata']['actual_cutoff'], publication_stage=stage)
        result_id = digest(dict(source=sig, manifest=context.manifest_identity, definition=DEFINITION,
                                implementation=implementation,
                                completeness=completeness, catalog=context.catalog_file_hash,
                                engineering_identity=engineering_identity, publication_stage=stage,
                                lifecycle_status=context.registry_status))
        if gold.analytics_is_published(run_id, result_id):
            return dict(status="PUBLISHED", result_id=result_id, idempotent=True)
        lanes = expected_lanes(context)
        trips = list(records(repo, run_id, "trip_outcomes", parents))
        lifecycle = list(records(repo, run_id, "lifecycle", parents))
        changes = [r for r in records(repo, run_id, "scenario_events", parents)
                   if r.get("kind") == "RESEARCH_CONTEXT"]
        start, end = measurement.get("evaluation_start"), measurement.get("evaluation_end")
        evaluation = "AVAILABLE" if number(start) and number(end) and 0 <= start < end <= cutoff else (
            "NOT_APPLICABLE" if number(start) and cutoff <= start else "UNAVAILABLE")
        if provisional:
            evaluation = 'PENDING_FINALIZATION'
        elif context.registry_status != 'COMPLETE':
            evaluation = 'STOPPED_BEFORE_PLANNED_COMPLETION'
        metadata = dict(manifest=context.manifest, manifest_identity=context.manifest_identity,
            topology_digest=context.topology_digest, actual_cutoff=cutoff, completeness=completeness,
            metric_definition_version=DEFINITION, official_evaluation_status=evaluation,
            materializer_implementation_identity=implementation,
            engineering_parameter_profile=engineering["profile"],engineering_inventory_identity=engineering_identity,
            engineering_profile_compatible=engineering_compatible,engineering_method=tccs.METHOD,
            diagnostic_interval=[0, cutoff], comparison_ready=False,
            publication_stage=stage, provisional=provisional, lifecycle_status=context.registry_status,
            source_through_batch=through_batch, source_signature=sig,
            analysis_interval=[start, cutoff] if number(start) and cutoff > start else None,
            termination_reason=context.manifest.get('termination_reason'),
            comparison_readiness_reasons=["NO_COMPATIBLE_PAIRED_RUN_VALIDATED", "CHECK_ALL_REQUIRED_SEEDS_AND_ROUTE_IDENTITIES"],
            measurement_population="RUNTIME_DEMAND for trips; ALL_SOURCE_ROLES for monitored lanes and crossings")
        gold.begin_analytics(run_id, result_id, sig, through_batch=through_batch, metadata=metadata)
        count = 0
        pending_rows, pending_bytes = [], 0

        def flush():
            nonlocal pending_bytes
            if pending_rows:
                check_owner()
                gold.write_analytics_rows(run_id, result_id, pending_rows)
                pending_rows.clear()
                pending_bytes = 0

        def write(grain, scope, a, b, purpose, body):
            nonlocal count, pending_bytes
            check_owner()
            row = dict(grain=grain, scope_id=scope, window_start=a, window_end=b, purpose=purpose,
                       metric_definition_version=DEFINITION, **body)
            size = len(json.dumps(row, ensure_ascii=False, allow_nan=False).encode('utf-8'))
            if pending_rows and (len(pending_rows) >= 128 or pending_bytes + size > 1024*1024):
                flush()
            pending_rows.append(row)
            pending_bytes += size
            if pending_bytes >= 1024*1024:
                flush()
            count += 1

        source = WindowSource(repo, run_id, parents)
        windows = [(0., cutoff, "DIAGNOSTIC")]
        windows.extend(operational_windows(measurement, cutoff,
            provisional=provisional and context.registry_status == 'RUNNING'))
        if evaluation == "AVAILABLE":
            windows.append((float(start), float(end), "OFFICIAL"))
        for a, b, purpose in windows:
            calculated = merge_window(lane_window(source, run_id, parents, lanes, a, b, cadence+step),
                                      traffic_window(source, run_id, parents, a, b, context,
                                          engineering=engineering,engineering_compatible=engineering_compatible))
            interrupted = any(r.get("outcome") == "TELEPORT_STARTED" and a <= r["simulation_time"] <= b
                              for r in lifecycle)
            history = [r for r in changes if r["simulation_time"] <= a][-1:] + [
                r for r in changes if a < r["simulation_time"] < b]
            for (grain, scope), body in calculated.items():
                if grain == "lane":
                    body["balance_interrupted"] = interrupted
            tccs.apply_engineering(calculated,engineering,compatible=engineering_compatible, history=history,
                context=context,signal_intervals=records(source,run_id,"signal_intervals",parents),start=a,end=b)
            for (grain, scope), body in sorted(calculated.items()):
                for field in ("lane_inventory","balance_interrupted","served_balance_by_class"):
                    body.pop(field, None)
                body['metadata'] = metadata
                write(grain, scope, a, b, purpose, body)
            metrics, counts = trip_metrics(trips, lifecycle, a, b, cutoff)
            if provisional:
                # Native final TripInfo outcomes are not yet available during a
                # live run. Keep lane/boundary metrics; never manufacture trip 0s.
                metrics = {name: unavailable('FINAL_TRIPINFO_AND_TERMINAL_COHORT_NOT_AVAILABLE')
                           for name in metrics}
                counts = dict(requested_vehicles=counts['requested_vehicles'],
                    inserted_vehicles=None, completed_trips=None, unfinished_trips=None,
                    pending_requests=None, outcomes_finalized=False,
                    intended_departure_interval=[a, b], source_cutoff=cutoff,
                    reason='FINAL_TRIPINFO_AND_TERMINAL_COHORT_NOT_AVAILABLE')
            write("run", "RUNTIME_DEMAND_PLANNED_DEPARTURE_COHORT", a, b, purpose,
                  dict(metrics=metrics, counts=counts, metadata=metadata))
        if evaluation != "AVAILABLE":
            missing = {name: unavailable('RUN_STILL_RUNNING_OR_TERMINAL_DATA_INCOMPLETE' if provisional else
                       'RUN_STOPPED_BEFORE_PLANNED_COMPLETION' if context.registry_status != 'COMPLETE' else
                       "EVALUATION_NOT_STARTED_BEFORE_CUTOFF" if evaluation == "NOT_APPLICABLE"
                       else "EVALUATION_INTERVAL_OR_CUTOFF_INCOMPLETE", evaluation) for name in
                       ("average_waiting_time_sec", "average_travel_time_sec", "average_queue_spatial_length_m",
                        "average_queued_vehicle_count", "throughput_veh_per_hour", "completion_ratio_pct")}
            write("run", "RUNTIME_DEMAND_PLANNED_DEPARTURE_COHORT", float(start or 0), float(end or 0),
                  "OFFICIAL", dict(metrics=missing, counts=None, metadata=metadata))
        write("catalog", run_id, 0, cutoff, "CATALOG", dict(metrics={}, metadata=metadata))
        flush()
        # Guard source/manifest changes across the bounded scan, then commit last.
        final_context = resolver.resolve(run_id, context.topology_digest, context.generation)
        final_parents = repo._analytics_parents(run_id)
        if provisional:
            final_parents = [p for p in final_parents if p['sequence'] <= through_batch]
        if (source_signature(final_parents) != sig or
                (not provisional and repo.analytics_completeness(run_id) != completeness) or
                final_context.manifest_identity != context.manifest_identity or
                final_context.catalog_file_hash != context.catalog_file_hash):
            gold.revoke_analytics(run_id, "SOURCE_OR_MANIFEST_CHANGED_DURING_MATERIALIZATION")
            raise RuntimeError("source changed before Gold publication; retry with current source")
        if final_context.registry_status != context.registry_status:
            # Lifecycle transition alone does not invalidate an already published prefix.
            raise RuntimeError('run lifecycle changed; retry with current lifecycle')
        final_engineering, final_compatible = tccs.inventory_for_run(final_context)
        if digest(final_engineering) != engineering_identity or final_compatible != engineering_compatible:
            gold.revoke_analytics(run_id,"ENGINEERING_PROFILE_OR_ACTIVE_NETWORK_CHANGED")
            raise ValueError("engineering parameters changed before Gold publication")
        check_owner()
        gold.publish_analytics(run_id, result_id, sig, count, through_batch=through_batch, metadata=metadata)
        return dict(status="PUBLISHED", result_id=result_id, rows=count, evaluation_status=evaluation,
                    actual_cutoff=cutoff, idempotent=False, publication_stage=stage)
    finally:
        _fence.reset(token)
        if gold is not None:
            gold.close()
        repo.close()
