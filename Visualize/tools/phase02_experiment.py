"""Fresh-run behavior experiments through the integrated SumoBackend."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation.backend import SumoBackend
from configuration.model_params import get_registry
from configuration.vehicle_behavior import CORE_TYPES
from observation.behavior_research import BehaviorResearch

ARTIFACTS = Path(__file__).resolve().parents[1]/"artifacts"/"phase02-experiments"


def audit(backend):
    t = backend._traci
    getters = {"length":"Length", "width":"Width", "height":"Height", "maxSpeed":"MaxSpeed",
               "speedFactor":"SpeedFactor", "speedDev":"SpeedDeviation", "accel":"Accel",
               "decel":"Decel", "emergencyDecel":"EmergencyDecel", "tau":"Tau", "minGap":"MinGap",
               "sigma":"Imperfection", "vClass":"VehicleClass", "minGapLat":"MinGapLat",
               "maxSpeedLat":"MaxSpeedLat", "latAlignment":"LateralAlignment",
               "actionStepLength":"ActionStepLength", "impatience":"Impatience"}
    values = {}
    for vt in t.vehicletype.getIDList():
        values[vt] = {key: getattr(t.vehicletype,"get"+method)(vt) for key,method in getters.items()}
    options = {key:t.simulation.getOption(key) for key in ("step-length", "lateral-resolution", "collision.action",
               "collision.check-junctions", "time-to-teleport", "max-depart-delay", "lanechange.duration", "time-to-impatience", "step-method.ballistic")}
    lanes = {lane: {"width":t.lane.getWidth(lane), "speed":t.lane.getMaxSpeed(lane),
                    "allowed":t.lane.getAllowed(lane), "disallowed":t.lane.getDisallowed(lane)}
             for lane in t.lane.getIDList() if not lane.startswith(":")}
    net = Path(__file__).resolve().parents[1]/"Visualize"/"intersection.net.xml"
    route = net.with_name("intersection.rou.xml")
    return dict(sumo_version=t.getVersion(), options=options, vtypes=values, lanes=lanes,
                input_vtypes={vt.get("id"):dict(vt.attrib) for vt in ET.parse(route).getroot().findall("vType")},
                network_sha256=hashlib.sha256(net.read_bytes()).hexdigest(),
                config_hash=get_registry().config_hash, startup_command=backend.research_sumo_command)


def run(args):
    if args.seconds <= 0 or not 0 <= args.warmup < args.seconds or args.interval <= 0:
        raise ValueError("require duration > warmup >= 0 and positive sample interval")
    if args.motorcycle_share is not None and not 0 <= args.motorcycle_share <= 1:
        raise ValueError("motorcycle share must be in [0,1]")
    if args.parameter and args.value is None:
        raise ValueError("parameter override requires --value")
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    experiment = {"profile":args.profile}
    if args.resolution is not None:
        experiment["lateral_resolution"] = args.resolution
    if args.step is not None:
        experiment["step_length"] = args.step
    if args.parameter:
        experiment["overrides"] = {"motorcycle":{args.parameter:args.value}}
    backend = SumoBackend(use_gui=False, behavior_experiment=experiment)
    wall = time.perf_counter()
    result = {"status":"RUNNING", "label":args.label, "profile":args.profile,
              "condition":args.condition, "duration_s":args.seconds, "warmup_s":args.warmup,
              "seed":args.seed, "experimental":True, "calibrated":False}
    vis = Path(__file__).resolve().parents[1]
    result["source_sha256"] = {str(p.relative_to(vis)):hashlib.sha256(p.read_bytes()).hexdigest()
                               for folder in ("actuators", "configuration", "simulation", "observation")
                               for p in (vis/folder).glob("*.py")}
    result["registry_sha256"] = hashlib.sha256((vis/"configuration"/"model_parameters.yaml").read_bytes()).hexdigest()
    import configuration.config as cfg
    cfg.SIM_SEED = args.seed
    try:
        backend.start()
        backend.runtime.demand.seed = args.seed
        backend.set_demand_profile(args.condition.lower())
        if args.motorcycle_share is not None:
            weights = dict(motorcycle=args.motorcycle_share, car=(1-args.motorcycle_share)*.75,
                           bus=(1-args.motorcycle_share)*.10, truck=(1-args.motorcycle_share)*.15)
            for row in backend.runtime.demand._od.segments:
                row["composition"] = weights
        result["audit"] = audit(backend)
        output = ARTIFACTS/(args.label+".json")
        output.write_text(json.dumps(result,indent=2),encoding="utf-8")
        dimensions = {k:(v["length"],v["width"]) for k,v in result["audit"]["vtypes"].items()}
        observer = BehaviorResearch(backend._traci, dimensions, interval=args.interval,warmup=args.warmup)
        loop_wall = time.perf_counter()
        while backend.simulation_time_sec < args.seconds:
            backend.step()
            observer.tick(backend.simulation_time_sec)
        result["loop_wall_s"] = time.perf_counter()-loop_wall
        result["real_time_factor"] = args.seconds/result["loop_wall_s"]
        result["metrics"] = observer.export()
        result["lifecycle"] = backend.runtime.demand.research_snapshot()
        requests = backend.runtime.demand._requests.values()
        result["request_hash"] = hashlib.sha256(json.dumps([(r.source_id,r.route_key,r.vehicle_type,round(r.scheduled_departure,6)) for r in requests]).encode()).hexdigest()
        result["status"] = "COMPLETED"
        try:
            import psutil
            result["python_rss_bytes_end"] = psutil.Process().memory_info().rss
        except ImportError:
            result["python_rss_bytes_end"] = None
    except Exception as error:
        result["status"] = "FAILED"
        result["error"] = repr(error)
        raise
    finally:
        backend.stop()
        result["total_wall_s"] = time.perf_counter()-wall
        (ARTIFACTS/(args.label+".json")).write_text(json.dumps(result,indent=2),encoding="utf-8")
    print(json.dumps({k:result[k] for k in ("label","status","loop_wall_s","request_hash")},indent=2))


if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("label")
    p.add_argument("--profile",default="legacy",choices=("legacy","safe","dimensions","lateral","longitudinal","integrated"))
    p.add_argument("--seconds",type=float,default=300)
    p.add_argument("--warmup",type=float,default=60)
    p.add_argument("--interval",type=float,default=.2)
    p.add_argument("--resolution",type=float)
    p.add_argument("--step",type=float)
    p.add_argument("--seed",type=int,default=42)
    p.add_argument("--condition",default="NORMAL",choices=("NORMAL","MORNING_PEAK","EVENING_PEAK"))
    p.add_argument("--parameter")
    p.add_argument("--value",type=float)
    p.add_argument("--motorcycle-share",type=float)
    run(p.parse_args())
