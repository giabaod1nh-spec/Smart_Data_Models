"""Offline analysis of recorded events; no capacity values invented from presets."""
from collections import Counter,defaultdict
import csv
import json
from pathlib import Path
import statistics
import sys
import hashlib
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from observation.meu import meu_flow
from observation.discharge_estimation import estimate_cycle
from actuators.demand import ScenarioDemandActuator
from actuators.demand import VehicleRequest
from actuators.arrival import ArrivalClock
from configuration.model_params import get_registry


def replay_request_metadata(run):
    """Replay scheduler only; never use fake submission counters as SUMO results."""
    demand=ScenarioDemandActuator(run["seed"])
    demand.set_profile("normal")
    demand.set_traffic_condition("NORMAL",total_vph=run["configured_total_vph"])
    sources=get_registry().boundary_sources()
    clocks={(sid,delta):ArrivalClock(f"{run['seed']}:{sid}:{delta}") for sid in demand._buckets for delta in (True,False)}
    profiles={(sid,delta):demand._od.rate_profile(sid,float(sources[sid]["baseline_veh_per_hour"]),delta) for sid,delta in clocks}
    requests={};clock=0;sequence=0
    for step in range(round(run["duration_s"]/.01)):
        dt=.01 if step==0 else round(step*.01,2)-round((step-1)*.01,2)
        end=clock+dt
        for (sid,delta),arrival_clock in clocks.items():
            for scheduled in arrival_clock.advance_profile(end,profiles[(sid,delta)]):
                sequence+=1
                demand._sampling_time=scheduled
                request=VehicleRequest(sequence,sid,*demand._pick_route_vtype(sid,sequence),scheduled,delta)
                requests[f"d_{sid}_{sequence}"]=request
        clock=end
    digest=hashlib.sha256(json.dumps([(r.source_id,r.route_key,r.vehicle_type,round(r.scheduled_departure,6)) for r in requests.values()]).encode()).hexdigest()
    return requests if digest==run["request_hash"] else None

VIS=Path(__file__).resolve().parents[1]
ART=VIS/"artifacts"/"phase04"
DOC=VIS.parent/"docs"/"research"


def analyze(path):
    run=json.loads(path.read_text(encoding="utf-8"))
    if run["status"]!="COMPLETED": return None
    m=run["measurements"];window=m["window"];duration=window["duration_s"]
    movements=defaultdict(Counter)
    for event in m["events"]:
        if event["kind"] in ("stopline_crossing","priority_crossing") and window["start_s"]<=event["time"]<window["end_s"]:
            key=(int((event["time"]-window["start_s"])/10),event["edge"],event["movement"])
            movements[key][event["vtype"]]+=1
    analysis=dict(source=path.name,status="COMPLETED",measurement_window=window,
                  implementation_checkpoint="historical screening before duplicate-edge routing fix",
                  configured_vph=run["configured_total_vph"],requested_full_run=m["lifecycle"]["requested"],
                  requested_window=m["requested_in_window"],routable_window=m["routable_requested_in_window"],
                  unassessed_or_unroutable_window=m["unassessed_or_unroutable_in_window"],
                  entry_veh_per_h=m["flows"]["network_entry"]["flow_veh_per_h"],
                  exit_veh_per_h=m["flows"]["physical_exit"]["flow_veh_per_h"],
                  completed_window=m["flows"]["completed_trip"]["vehicle_count"],
                  application_pending=m["lifecycle"]["application_pending"],sumo_pending=m["lifecycle"]["sumo_pending"],
                  conserved=m["lifecycle"]["conserved"],
                  collision_episodes_starting_in_window=sum(window["start_s"]<=c["time"]<window["end_s"] for c in m["collision_episodes"]),
                  teleport_starts=sum(e["kind"]=="teleport_start" and window["start_s"]<=e["time"]<window["end_s"] for e in m["events"]),
                  route_failure_attempts=m["lifecycle"]["route_failures"],wall_s=run["wall_s"],
                  request_hash=run["request_hash"],meu_entry=m["flows"]["network_entry"],reference_network_capacity=None)
    analysis["window_flows_by_vehicle_type"]={kind:meu_flow(Counter(e["vtype"] for e in m["events"]
        if e["kind"]==kind and window["start_s"]<=e["time"]<window["end_s"]),duration)
        for kind in ("network_entry","physical_exit","completed_trip")}
    inventory=json.loads(path.with_name(path.stem+"-inventory.json").read_text(encoding="utf-8"))
    road_intervals=defaultdict(lambda:dict(mean_vehicle_count=0,mean_stopped_vehicle_count=0))
    for item in m["series"]:
        road=road_intervals[item["start_s"]]
        road["mean_vehicle_count"]+=item["mean_vehicle_count"]
        road["mean_stopped_vehicle_count"]+=item["mean_queue_count"]
    analysis["on_road_intervals"]=[dict(start_s=start,**values) for start,values in sorted(road_intervals.items())]
    first,last=analysis["on_road_intervals"][0],analysis["on_road_intervals"][-1]
    analysis["stopped_vehicle_growth_first_to_last_interval"]=last["mean_stopped_vehicle_count"]-first["mean_stopped_vehicle_count"]
    analysis["running_full_run"]=m["lifecycle"]["running"]
    analysis["unfinished_full_run"]=m["lifecycle"]["unfinished"]
    analysis["departed_full_run"]=m["lifecycle"]["departed"]
    analysis["arrived_full_run"]=m["lifecycle"]["arrived"]
    analysis["departure_delay_mean_s"]=m["lifecycle"]["departure_delay_mean_s"]
    lane_groups=[]
    for row in m["saturation"]:
        tls=inventory["lane_groups"][row["group"]]["tls"]
        programs=[p for p in inventory["signal_programs"] if p["id"]==tls and p["type"]=="static"]
        cycles=[{**c,"expected_cycle_s":programs[0]["cycle_s"]} if len(programs)==1 else c for c in row["cycles"]]
        times=[e["time"] for e in m["events"] if e["kind"]=="stopline_crossing" and e["group"]==row["group"]]
        estimates=[estimate_cycle(c,times,[b["start_s"] for b in row["valid_bins"]]) for c in cycles]
        accepted=[c for c in estimates if c["status"]=="CONDITIONAL_ESTIMATE"]
        enough=len(accepted)>=3 and row["valid_saturated_seconds"]>=10 and sum(sum(b["counts"].values()) for b in row["valid_bins"])>=10
        lane_groups.append(dict(group=row["group"],status="CONDITIONAL_ESTIMATE" if enough else "NOT VERIFIED",
            valid_seconds=row["valid_saturated_seconds"],saturated_flow_candidate_veh_per_h=row["observed_saturated_flow_candidate_veh_per_h"],
            capacity_veh_per_h=statistics.mean(c["capacity_veh_per_h"] for c in accepted) if enough else None,
            conditional_cycle_estimates=estimates,excluded_reason_counts=row["excluded_bins"],
            per_second_exclusion_details=row.get("excluded_windows","NOT CAPTURED by initial screening collector revision")))
    analysis["lane_groups"]=lane_groups
    replay=replay_request_metadata(run)
    analysis["scheduler_replay_hash_matches"]=replay is not None
    if replay is not None:
        requested=Counter((r.source_id,r.route_key) for r in replay.values() if window["start_s"]<=r.scheduled_departure<window["end_s"])
        actual=Counter((replay[e["vehicle"]].source_id,replay[e["vehicle"]].route_key) for e in m["events"]
                       if e["kind"]=="network_entry" and e["vehicle"] in replay and window["start_s"]<=e["time"]<window["end_s"])
        analysis["requested_by_primary_approach_movement"]=[dict(source=sid,route_key=key,
             primary_approach_edge=inventory["boundary_sources"][sid]["turn_from_edge"],
             requested_window_cohort=n,actual_entry_event_window=actual[(sid,key)]) for (sid,key),n in sorted(requested.items())]
        all_entries={e["vehicle"] for e in m["events"] if e["kind"]=="network_entry"}
        analysis["not_physically_departed_by_source_at_end"]=dict(Counter(r.source_id for vid,r in replay.items() if vid not in all_entries))
    analysis["movement_flows"]=[dict(start_s=window["start_s"]+i*10,edge=edge,movement=movement,flow=meu_flow(counts,10))
                                for (i,edge,movement),counts in sorted(movements.items())]
    priority=[]
    for edge,metadata in inventory["edges"].items():
        if not str(metadata.get("downstream_junction_type","")).startswith("priority"): continue
        counts=Counter(e["vtype"] for e in m["events"] if e["kind"]=="priority_crossing" and e["edge"]==edge and window["start_s"]<=e["time"]<window["end_s"])
        samples=[r for r in m["series"] if r["edge"]==edge]
        priority.append(dict(edge=edge,flow=meu_flow(counts,duration),
                             mean_queue_count=statistics.mean(r["mean_queue_count"] for r in samples) if samples else None,
                             reference_capacity_veh_per_h=None,status="NOT VERIFIED",
                             reason="throughput only; sustained valid unconstrained demand and independent capacity plateau not established"))
    analysis["priority_approaches"]=priority
    analysis["capacity_identification"]="NOT VERIFIED"
    analysis["capacity_gate_reasons"]=[reason for reason,test in (
        ("unassessed_or_unroutable_requested_cohort",analysis["unassessed_or_unroutable_window"]>0),
        ("collision_episodes",analysis["collision_episodes_starting_in_window"]>0),
        ("fewer_than_three_valid_saturation_cycles",not any(x["capacity_veh_per_h"] is not None for x in lane_groups)),
        ("single_seed_transient_screening_only",True)) if test]
    return analysis


def main():
    ART.mkdir(parents=True,exist_ok=True);DOC.mkdir(parents=True,exist_ok=True)
    rows=[analyze(ART/f"demand-{rate}.json") for rate in (2400,4800,9600,16000)]
    if any(row is None for row in rows): raise RuntimeError("screening runs have not all completed")
    (ART/"demand-throughput.json").write_text(json.dumps(rows,indent=2),encoding="utf-8")
    with (ART/"demand-throughput.csv").open("w",newline="",encoding="utf-8") as f:
        fields=["configured_vph","requested_window","routable_window","entry_veh_per_h","exit_veh_per_h","application_pending","sumo_pending","conserved","capacity_identification"]
        writer=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore");writer.writeheader();writer.writerows(rows)
    with (ART/"flow-density-speed.csv").open("w",newline="",encoding="utf-8") as f:
        fields=["configured_vph","start_s","end_s","edge","density_veh_per_lane_km","mean_speed_mps","arrival_veh_per_h","discharge_veh_per_h","mean_queue_count","queue_extent_proxy_m"]
        writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader()
        for rate in (2400,4800,9600,16000):
            raw=json.loads((ART/f"demand-{rate}.json").read_text())
            for item in raw["measurements"]["series"]:
                writer.writerow({**{k:item[k] for k in fields if k in item},"configured_vph":rate,
                                 "arrival_veh_per_h":item["arrival"]["flow_veh_per_h"],"discharge_veh_per_h":item["discharge"]["flow_veh_per_h"]})
    with (ART/"approach-saturation.csv").open("w",newline="",encoding="utf-8") as f:
        fields=["configured_vph","group","status","valid_seconds","saturated_flow_candidate_veh_per_h","capacity_veh_per_h"]
        writer=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore");writer.writeheader()
        for row in rows:
            writer.writerows({**g,"configured_vph":row["configured_vph"]} for g in row["lane_groups"])
    recommendations={condition:dict(status="NOT VERIFIED",nominal_current_vph=total,recommended_vph=None,
                     reason="Reference capacity not identified; preserve existing time-dependent directional OD and production defaults")
                     for condition,total in (("NORMAL",4800),("MORNING_PEAK",16000),("EVENING_PEAK",16000))}
    (ART/"demand-recommendations.json").write_text(json.dumps(recommendations,indent=2),encoding="utf-8")
    consistency={"kind":"cross_collector_aggregate_consistency","formal_same_code_trajectory_repeat":"NOT VERIFIED"}
    prior=VIS/"artifacts"/"phase02-experiments"/"E02-dimensions.json"
    if prior.exists():
        old=json.loads(prior.read_text(encoding="utf-8"))
        keys=("requested","departed","arrived","application_pending","sumo_pending","running","conserved")
        lifecycle={key:old["lifecycle"][key] for key in keys}
        current=json.loads((ART/"demand-4800.json").read_text(encoding="utf-8"))
        current_lifecycle={key:current["measurements"]["lifecycle"][key] for key in keys}
        consistency.update(prior_artifact=str(prior),prior_request_hash=old.get("request_hash"),
                           current_request_hash=rows[1]["request_hash"],
                           request_hash_matches=old.get("request_hash")==rows[1]["request_hash"],
                           prior_lifecycle=lifecycle,current_lifecycle=current_lifecycle,
                           aggregate_lifecycle_matches=lifecycle==current_lifecycle)
    (ART/"reproducibility.json").write_text(json.dumps(dict(scheduler_replay_all_match=all(r["scheduler_replay_hash_matches"] for r in rows),
        cross_collector=consistency,multiple_seed_capacity_verification="NOT VERIFIED"),indent=2),encoding="utf-8")
    lines=["# Phase 04 screening results", "", "Checkpoint: IMPLEMENTED — NOT VALIDATED. All four historical screening runs completed before the duplicate-edge routing fix; they have not been rerun. Existing backend, fresh instances, seed 42, experimental dimensions profile. 300 s runs; measurement [60,300). Actual flows are independent event counts, not theoretical fundamental-diagram curves.","",
           "| Configured veh/h | Requested / routable in window | Actual entry veh/h | Physical route-exit veh/h | App / SUMO pending at end | Collision episodes | Conservation |",
           "|---|---|---|---|---|---|---|"]
    for r in rows:lines.append(f"| {r['configured_vph']} | {r['requested_window']} / {r['routable_window']} | {r['entry_veh_per_h']:.1f} | {r['exit_veh_per_h']:.1f} | {r['application_pending']} / {r['sumo_pending']} | {r['collision_episodes_starting_in_window']} | {r['conserved']} |")
    lines += ["", "Capacity identification: **NOT VERIFIED**. Do not equate the largest observed throughput, a plateau, or an empirical reference with network capacity. Per-run gates are in demand-throughput.json. Shared physical lane groups are not multiplied by movement count; serial segments are never summed into capacity.","",
              "Per-approach estimates and exclusions: Visualize/artifacts/phase04/approach-saturation.csv and demand-throughput.json. The conditional effective-green estimator is an offline analysis of recorded crossing times and valid bins. The initial collector recorded aggregate exclusion reasons but not every excluded second; detailed exclusion timestamps are supported by the final collector, not retroactively fabricated for these runs.","",
              "No evidence supports changing Normal/Morning/Evening production targets yet. Nominal first-900-second totals are 4800/16000/16000; at 900 s the existing profiles reduce to 75% and return to normal movement mix. Morning and Evening retain different earlier movement weights. No capacity-ratio sweep or 1200-second extrapolation was started under unresolved route/safety confounding.","",
              "See flow-density-speed.csv for measured per-edge interval data. Empty edges have zero density and undefined speed. Flow at multiple serial edges may count the same vehicle at different boundaries; it is not network throughput. MEU coverage is explicit; any unknown truck/class prevents a complete-equivalent-flow value. Existing PCU values and actual vehicles remain unchanged."]
    lines += ["", "On-road accumulation (distinct non-internal edge occupancy; interval means, including stopped vehicles):", "",
              "| Configured veh/h | First / last 10-s stopped count | Running / unfinished at end | Route failure attempts | SUMO-loop wall seconds |",
              "|---|---|---|---|---|"]
    for r in rows:
        first,last=r["on_road_intervals"][0],r["on_road_intervals"][-1]
        lines.append(f"| {r['configured_vph']} | {first['mean_stopped_vehicle_count']:.2f} / {last['mean_stopped_vehicle_count']:.2f} | {r['running_full_run']} / {r['unfinished_full_run']} | {r['route_failure_attempts']} | {r['wall_s']:.1f} |")
    lines += ["", "These endpoint differences describe transient queue growth, not a fitted stationary trend. An aggregate excludes internal-lane occupancy and upstream application/SUMO pending vehicles. Higher realized throughput across screening points does not establish a stable capacity plateau. Request replay uses existing arrival/sampling logic and is accepted only when the entire native-run request SHA256 matches; no simulated departures are inferred from that replay. See reproducibility.json for cross-collector consistency and unverified behavioral repeat limits."]
    (DOC/"18-phase04-results.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print(json.dumps([{k:r[k] for k in ("configured_vph","entry_veh_per_h","exit_veh_per_h","conserved","capacity_gate_reasons")} for r in rows],indent=2))


if __name__=="__main__":main()
