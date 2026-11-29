"""Capacity screening through the existing backend; never changes production demand."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from simulation.backend import SumoBackend
from configuration.model_params import get_registry
from observation.capacity_inventory import capacity_inventory
from observation.capacity_research import CapacityResearch
from phase02_experiment import audit

ART=Path(__file__).resolve().parents[1]/"artifacts"/"phase04"


def run(args):
    if not 0<=args.warmup<args.seconds or args.rate<=0:
        raise ValueError("invalid duration or screening rate")
    artifact_dir=ART.parent/getattr(args,"artifact_subdir","phase04")
    artifact_dir.mkdir(parents=True,exist_ok=True)
    output=artifact_dir/(args.label+".json")
    if output.exists():
        raise FileExistsError(f"preserve existing artifact: choose a new label instead of {args.label!r}")
    import configuration.config as cfg
    cfg.SIM_SEED=args.seed
    backend=SumoBackend(use_gui=False,behavior_experiment={"profile":"dimensions"})
    result=dict(status="RUNNING",label=args.label,configured_total_vph=args.rate,seed=args.seed,
                profile="dimensions (experimental, not accepted Phase 02 baseline)",duration_s=args.seconds,warmup_s=args.warmup)
    vis=Path(__file__).resolve().parents[1]
    result["source_sha256"]={str(p.relative_to(vis)):hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (vis/"actuators"/"demand.py",vis/"observation"/"capacity_research.py",
                  vis/"observation"/"discharge_estimation.py",vis/"tools"/"phase04_experiment.py",
                  vis/"actuators"/"capacity.py",vis/"actuators"/"incident.py",
                  vis/"runtime"/"scenario_runtime.py",vis/"simulation"/"traci_adapter.py",
                  vis/"configuration"/"model_parameters.yaml")}
    try:
        backend.start()
        backend.runtime.demand.seed=args.seed
        backend.set_demand_profile("normal")
        backend.runtime.demand.set_traffic_condition("NORMAL",total_vph=args.rate)
        condition=getattr(args,"condition","NORMAL")
        result["condition"]=condition
        if condition!="NORMAL":
            if condition in ("RAIN","ACCIDENT","CONSTRUCTION") and args.rate!=4800:
                raise ValueError("disturbance research uses the existing NORMAL 4800 veh/h demand")
            for kind in ("RAIN","ACCIDENT","CONSTRUCTION"):
                override={}
                if args.event_start is not None:override["start_s"]=args.event_start
                if args.event_duration is not None:override["duration_s"]=args.event_duration
                backend.runtime.condition_overrides[kind]=override
            nodes=backend.publish_nodes if condition=="RAIN" else [args.target_node]
            if condition in ("MORNING_PEAK","EVENING_PEAK"):nodes=backend.publish_nodes
            for node in nodes:backend.set_scenario(condition,target_intersection=node)
        result["effective_conditions"]=get_registry().traffic_conditions()
        result["audit"]=audit(backend)
        if abs(float(result["audit"]["options"]["step-length"])-.01)>1e-12:
            raise ValueError("Phase 04 requires effective step-length 0.01 s")
        inventory=capacity_inventory(Path(__file__).resolve().parents[1]/"Visualize",result["audit"],get_registry())
        result["od_segments"]=backend.runtime.demand._od.segments
        output.write_text(json.dumps(result,indent=2),encoding="utf-8")
        (artifact_dir/(args.label+"-inventory.json")).write_text(json.dumps(inventory,indent=2),encoding="utf-8")
        observer=CapacityResearch(backend._traci,inventory,{},warmup=args.warmup)
        wall=time.perf_counter()
        probes=[];last_phase=None;weather_witness={}
        while backend.simulation_time_sec<args.seconds:
            backend.step()
            if backend.runtime._condition_failures:
                raise RuntimeError(f"condition application failed: {backend.runtime._condition_failures}")
            observer.tick(backend.simulation_time_sec,backend.runtime.demand._requests,
                [vid for vids in backend.runtime.incident.active_by_node.values() for vid in vids])
            for vid,original in backend.runtime.capacity.weather_originals.items():
                if vid not in weather_witness and len(weather_witness)<4:
                    weather_witness[vid]=dict(time_s=backend.simulation_time_sec,original=dict(original),
                        rain={k:getattr(backend._traci.vehicle,"get"+k)(vid) for k in original})
            phase={n:s["phase"] for n,s in backend.runtime._condition_states.items()}
            if phase!=last_phase:
                probes.append(dict(time_s=backend.simulation_time_sec,phases=phase,
                    weather={vid:dict(original=values,effective={k:getattr(backend._traci.vehicle,"get"+k)(vid) for k in values})
                             for vid,values in backend.runtime.capacity.weather_originals.items()},
                    workzones={n:dict(lane=z["lane"],closed=z["closed"],allowed=backend._traci.lane.getAllowed(z["lane"]),
                              disallowed=backend._traci.lane.getDisallowed(z["lane"]),speed_mps=backend._traci.lane.getMaxSpeed(z["lane"]))
                               for n,z in backend.runtime.capacity.workzones.items()}))
                last_phase=phase
        result["wall_s"]=time.perf_counter()-wall
        result["measurements"]=observer.export(backend.simulation_time_sec,backend.runtime.demand)
        result["condition_events"]=list(backend.runtime._condition_events)
        result["condition_probes"]=probes
        result["weather_witness"]=weather_witness
        alive=set(backend._traci.vehicle.getIDList())
        for vid,witness in weather_witness.items():
            witness["at_end"]={k:getattr(backend._traci.vehicle,"get"+k)(vid) for k in witness["original"]} if vid in alive else None
        result["restoration"]=dict(weather_originals_remaining=len(backend.runtime.capacity.weather_originals),
            workzones_remaining=len(backend.runtime.capacity.workzones),incident_owned=backend.runtime.incident.active_by_node,
            lanes={lane:dict(allowed=backend._traci.lane.getAllowed(lane),disallowed=backend._traci.lane.getDisallowed(lane),
                  speed_mps=backend._traci.lane.getMaxSpeed(lane)) for lane in backend.runtime.capacity.registry._resources})
        result["request_hash"]=hashlib.sha256(json.dumps([(r.source_id,r.route_key,r.vehicle_type,round(r.scheduled_departure,6)) for r in backend.runtime.demand._requests.values()]).encode()).hexdigest()
        result["status"]="COMPLETED"
    except Exception as error:
        result["status"]="FAILED"
        result["error"]=repr(error)
        raise
    finally:
        backend.stop()
        output.write_text(json.dumps(result,indent=2),encoding="utf-8")
    print(json.dumps({k:result[k] for k in ("label","status","wall_s")},indent=2))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("label")
    p.add_argument("--rate",type=float,required=True)
    p.add_argument("--seconds",type=float,default=300)
    p.add_argument("--warmup",type=float,default=60)
    p.add_argument("--seed",type=int,default=42)
    p.add_argument("--condition",choices=("NORMAL","MORNING_PEAK","EVENING_PEAK","RAIN","ACCIDENT","CONSTRUCTION"),default="NORMAL")
    p.add_argument("--artifact-subdir",choices=("phase04","phase06"),default="phase04")
    p.add_argument("--target-node",default="A")
    p.add_argument("--event-start",type=float)
    p.add_argument("--event-duration",type=float)
    run(p.parse_args())
