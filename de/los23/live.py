"""Observe the one shared FIXED simulation. Never connect a second TraCI client."""
import hashlib
import json
from pathlib import Path
import shutil
from xml.etree import ElementTree as ET

from .profiles import StudyRegistry, private_actuator


def prepare(runtime, registry, run_dir, config, net, seed, step):
    folder = run_dir / "los23"
    folder.mkdir()
    config = Path(config).resolve()
    if step != .01 or net != config.parent / "intersection.net.xml":
        raise ValueError("Expected the registered FIXED configuration")
    shutil.copyfile(net, folder / net.name)
    shutil.copyfile(config, folder / "intersection.sumocfg")
    reg = StudyRegistry(registry, "mixed")
    reg.save(folder)
    # Commands can change the demand later. Preserve the original profiles
    # for other conditions, with no additional vehicles on the mixed branches.
    actuator = private_actuator(reg, fallback_registry=registry)
    if actuator.seed != runtime.demand.seed or runtime.demand.stochastic:
        raise ValueError("Unexpected mixed demand seed or stochastic override")
    runtime.demand = actuator
    meta = dict(profile="mixed", target_vph=sum(reg.targets.values()), seed=actuator.seed,
                sumo_seed=seed, simulation_run_id=run_dir.name, step=step,
                source_hash=hashlib.sha256((folder / "demand-profile.json").read_bytes()).hexdigest())
    (folder / "capture.json").write_text(json.dumps(meta), encoding="utf8")
    return meta


def capture_options(folder, config):
    from simulation.analytics_timing import GREEN_SECONDS
    extra = ET.Element("additional")
    for tls in sorted(GREEN_SECONDS):
        ET.SubElement(extra, "timedEvent", type="SaveTLSStates", source=tls,
                      dest=str(folder / "tls.xml.gz"))
    ET.ElementTree(extra).write(folder / "tls.add.xml")
    additions = ET.parse(config).find("input/additional-files").get("value").split(",")
    files = [Path(config).resolve().parent / f for f in additions] + [folder / "tls.add.xml"]
    return ["--additional-files", ",".join(map(str, files)),
            "--log", str(folder / "observed.log"),
            "--vehroute-output", str(folder / "observed.xml"), "--vehroute-output.exit-times",
            "--vehroute-output.write-unfinished", "--summary", str(folder / "observed-summary.xml"),
            "--fcd-output", str(folder / "fcd.xml.gz"), "--fcd-output.attributes", "id,lane,type,speed,pos"]


def finish(run_dir):
    from .__main__ import inventory, analyze
    from .actuated import fixed_plan
    from .observe import records
    from de.gold.los23 import publish
    folder = run_dir / "los23"
    meta = json.loads((folder / "capture.json").read_text(encoding="utf8"))
    demand = json.loads((run_dir / "demand_research_final.json").read_text(encoding="utf8"))
    changed = bool(demand["condition"])
    if (meta["simulation_run_id"] != run_dir.name or
            hashlib.sha256((folder / "demand-profile.json").read_bytes()).hexdigest() != meta["source_hash"]):
        raise ValueError("Changed run or traffic condition")
    events = run_dir / "runtime_events.jsonl"
    if events.exists():
        with events.open(encoding="utf8") as stream:
            for line in stream:
                event = json.loads(line)
                if event["event_type"] == "demand_profile" or (
                    event["event_type"] == "control" and event.get("control_mode") != "FIXED"
                ):
                    changed = True
    # Operational estimates retain their own identity. Never certify a changed
    # demand profile as the original controlled 4800 veh/h experiment.
    if changed and (folder / "minute-60.json").is_file():
        print("Scenario changed. Gold processes closed LOS23 minutes separately from controlled studies.")
        return
    if changed:
        raise ValueError("Demand or controller changed during mixed study")
    ticks = sum(1 for _ in records(folder / "observed-summary.xml", "step"))
    cycles, remainder = divmod(ticks, round(60 / meta["step"]))
    if cycles and remainder and (folder / f"minute-{cycles*60}.json").is_file():
        print(f"Gold processes complete LOS23 minutes through {cycles*60}s. Partial minute excluded.")
        return
    if not cycles or remainder:
        raise ValueError(f"Expected full FIXED cycles, got {ticks} steps")
    data = inventory(folder / "intersection.net.xml")
    fixed_plan(data)
    # ApproachStudy reads vehicle speed limits from the routes actually loaded
    # by the shared runner, after ownership of flows passed to the actuator.
    routes = list(run_dir.glob("runtime_routes_*.rou.xml"))
    if len(routes) != 1 or not ET.parse(routes[0]).findall("vType"):
        raise ValueError("Expected one runtime route file with vehicle definitions")
    shutil.copyfile(routes[0], folder / "intersection.rou.xml")
    names = ("intersection.net.xml", "intersection.sumocfg", "intersection.rou.xml", "demand-profile.json")
    hashes = {name: hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in names}
    summary = {k: demand[k] for k in ("requested", "accepted", "departed", "arrived", "route_failures")}
    (folder / "observed-demand.json").write_text(json.dumps({**summary, **meta}), encoding="utf8")
    analyze(folder, data, cycles*60, meta["step"], cycles, hashes, False, extended=True)
    publish(folder)


if __name__ == "__main__":
    import sys
    finish(Path(sys.argv[1]).resolve())
