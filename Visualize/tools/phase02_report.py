"""Summarize completed behavior artifacts without inferring unexecuted results."""
import json
from pathlib import Path
import re
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from configuration.vehicle_behavior import CORE_TYPES, compile_attributes, behavior_config

VIS=Path(__file__).resolve().parents[1]
ART=VIS/"artifacts"
DOC=VIS.parent/"docs"/"research"


def main():
    rows=[]
    for path in sorted((ART/"phase02-experiments").glob("E*.json")):
        result=json.loads(path.read_text(encoding="utf-8"))
        if result["status"]!="COMPLETED":
            rows.append(dict(label=path.stem,status=result["status"]))
            continue
        m,l=result["metrics"],result["lifecycle"]
        log=VIS.parent/"tmp"/f"phase02-{path.stem}.log"
        warnings=log.read_text(errors="replace") if log.exists() else ""
        braking=[float(x) for x in re.findall(r"performs emergency braking.*?time=(\d+(?:\.\d+)?)",warnings)]
        rows.append(dict(label=path.stem,status="COMPLETED",profile=result["profile"],
            duration_s=result["duration_s"],warmup_s=result["warmup_s"],
            requested=l["requested"],departed=l["departed"],arrived=l["arrived"],unfinished=l["unfinished"],
            application_pending=l["application_pending"],sumo_pending=l["sumo_pending"],conserved=l["conserved"],
            collisions=m["counts"].get("collision_records",0),junction_collisions=m["counts"].get("junction_collision_records",0),
            collided_vehicles=m["collision_unique_vehicles"],teleported=m["teleport_unique_vehicles"],
            parallel_episodes=m["counts"].get("parallel_episodes_ge_1s",0),
            oblique_proxy_episodes=m["counts"].get("oblique_proxy_episodes_ge_1s",0),
            filtering_proxy=m["counts"].get("filtering_completion_proxy",0),
            order_crossings_proxy=m["counts"].get("order_crossing_overtake_proxy",0),
            braking_warning_records=sum(t>=result["warmup_s"] for t in braking),
            wall_s=result["loop_wall_s"],real_time_factor=result["real_time_factor"],
            collector_wall_s=m["collection_wall_s"],python_rss_bytes_end=result.get("python_rss_bytes_end"),
            request_hash=result["request_hash"],phase01_route_failure_attempts=l["route_failures"]))
    (ART/"phase02-results.json").write_text(json.dumps(rows,indent=2),encoding="utf-8")
    completed={r["label"]:r for r in rows if r["status"]=="COMPLETED"}
    for name,label in (("legacy","E01-legacy"),("safe","E01-safe")):
        (ART/f"phase02-{name}-baseline.json").write_text(json.dumps(completed.get(label,{"status":"NOT VERIFIED"}),indent=2),encoding="utf-8")
    selection=dict(name=behavior_config()["name"],status="NOT_SELECTED",validation_status="UNCALIBRATED",
        active_profile="legacy",reason="Unresolved collisions; limited behavioral proxies; incomplete integrated multi-seed/condition validation",
        initial_candidate={vt:compile_attributes("integrated",vt) for vt in CORE_TYPES},
        candidate_composition=behavior_config()["composition_candidate"],production_step_s=.01)
    (ART/"phase02-selected-configuration.json").write_text(json.dumps(selection,indent=2),encoding="utf-8")
    lines=["# Phase 02 measured results", "", "All numbers below come from completed native SUMO runs through SumoBackend. 300-second screening, warmup 60 s; safety and behavior counters cover the measurement window, lifecycle totals cover the entire run. Collision records are per-step records, not unique accidents. No 10-second smoke is used as behavioral validation.","",
        "| Run | Requested / departed / arrived | App / SUMO pending | Collision records (junction) | Parallel episodes | Wall s / collector s | Conserved |",
        "|---|---|---|---|---|---|---|"]
    for r in rows:
        if r["status"]!="COMPLETED":
            lines.append(f"| {r['label']} | {r['status']} | — | — | — | — | NOT VERIFIED |")
        else:
            lines.append(f"| {r['label']} | {r['requested']} / {r['departed']} / {r['arrived']} | {r['application_pending']} / {r['sumo_pending']} | {r['collisions']} ({r['junction_collisions']}) | {r['parallel_episodes']} | {r['wall_s']:.1f} / {r['collector_wall_s']:.1f} | {r['conserved']} |")
    lines += ["", "## Interpretation and limits", "",
        "E01 legacy, safe and E02 dimension runs have identical request hashes, so their sampled input sequence is matched despite different actual traffic behavior. Junction collision detection was off in legacy and on in safe; junction collision counts therefore have unequal detection sensitivity. The safe settings remove intentional foe ignoring/red-time driving/pushing, but collisions still occurred. E01-safe collision warning at time 179.88 on 654858471#9_2 reports gap -0.01 and lateral gap approximately zero, stage move, between d_b_main_164 and d_b_main_114. Legacy reports a side collision during laneChange at 138.86 on 1267138238#1_1. Mechanistic causes remain unresolved; the observed lane/time/stage is evidence, not a causal diagnosis.", "",
        "E02 changes the physical group for all four types, not only motorcycle width. Any measured difference is a physical-group effect. The initial integrated candidate also changes composition to 80/15/2/3; its request hash should not be compared as a fixed-composition treatment against legacy. OFF necessarily uses LC2013 instead of SL2015. Longitudinal/integrated actionStepLength .1 automatically activates ballistic integration in SUMO; E05 paired tau cases share that integrator. E13-step0p1 exposed a first-tick demand dt defect and is superseded by E13-corrected-step0p1; neither is promoted as a production step change.", "",
        "Native same-lane motorcycle footprint overlaps with nonnegative lateral clearance were observed and sustained parallel episodes were measured. Oblique following, filtering and overtaking counters are operational proxies, not independent validation of those phenomena. They exclude cross-lane and internal-junction trajectories and require trajectory-level validation before scientific claims. Histograms of speed/acceleration/clearance/gap and durations are retained in each result JSON.", "",
        "Runtime measurements are real but affected by concurrent run contention; they are not isolated hardware benchmarks. Python end RSS is not peak memory or the SUMO process's RSS. Collector time includes native event getters at every simulation step and sampled subscriptions. Raw trajectory replay, full repeatability and multi-seed integrated verification remain NOT VERIFIED.", "",
        "Not executed: E04 full minGapLat grid, E06 minGap grid, E07 accel grid, E08 decel grid, E09 aggression grid, E10 70/80/90 composition sweep, E11 Morning/Evening integrated robustness, and 1200-second / three-seed verification. CLI supports these screens; they are not claimed PASS. The executed parameter groups were prioritized due runtime cost. No Phase 03 work was started."]
    DOC.mkdir(parents=True,exist_ok=True)
    (DOC/"13-phase02-results.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print(json.dumps({"completed":len(completed),"artifacts":len(rows)},indent=2))


if __name__=="__main__": main()
