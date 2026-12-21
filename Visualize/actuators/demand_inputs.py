"""Prepare normal-flow ownership without editing the user's SUMO assets."""
from pathlib import Path
import hashlib
import xml.etree.ElementTree as ET


def route_generation_provenance(routes, *, demand_seed, stochastic):
    """Record the actual deterministic preparation, without inventing a seed.

    File preparation contains no random sampling. Runtime OD/type choices use
    ScenarioDemandActuator.seed; SUMO has its separately recorded sumo_seed.
    """
    return {
        "method": "deterministic-runtime-preparation-v1",
        "seed_applicability": "NOT_APPLICABLE",
        "generator_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "demand_actuator_sha256": hashlib.sha256(Path(__file__).with_name("demand.py").read_bytes()).hexdigest(),
        "runtime_route_hashes": [hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in routes.split(",")],
        "demand_seed": int(demand_seed),
        "stochastic_demand": bool(stochastic),
    }


def runtime_route_files(config_path, run_dir, sources, *, behavior_profile="legacy", behavior_overrides=None, sublane=True):
    config_path = Path(config_path).resolve()
    config = ET.parse(config_path).getroot()
    paths = config.find("input/route-files").get("value").split(",")
    expected = {f"{sid}_{d['movement']}_{vt}": (src, d, vt)
                for sid, src in sources.items() for d in src["destinations"]
                for vt in ("motorcycle", "car", "bus", "truck", "container")}
    outputs = []
    removed = 0
    for index, path in enumerate(paths):
        original = (config_path.parent / path.strip()).resolve()
        root = ET.parse(original).getroot()
        from configuration.vehicle_behavior import apply_vehicle_behavior
        apply_vehicle_behavior(root, behavior_profile, behavior_overrides, sublane)
        for flow in list(root.findall("flow")):
            spec = expected.get(flow.get("id"))
            if spec:
                src, dest, vt = spec
                if (flow.get("from"), flow.get("to"), flow.get("via"), flow.get("type")) != (str(src["source_edge"]), str(dest["to_edge"]), str(dest["turn_edge"]), vt):
                    raise ValueError("static normal flow differs from demand configuration")
                root.remove(flow)
                removed += 1
        # SUMO resolves relative image assets from the route file location.
        for vt in root.findall("vType"):
            if vt.get("imgFile"):
                vt.set("imgFile", str((original.parent / vt.get("imgFile")).resolve()))
        output = Path(run_dir) / f"runtime_routes_{index}.rou.xml"
        ET.ElementTree(root).write(output, encoding="utf-8", xml_declaration=True)
        outputs.append(str(output.resolve()))
    if not removed:
        raise ValueError("normal baseline flows not found; cannot transfer ownership")
    return ",".join(outputs)
