"""Run from the project root with python -m de.los23 --out NEW_DIRECTORY."""
import argparse
import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from xml.etree import ElementTree as ET

from .model import inventory, report
from .field import ApproachStudy
from .observe import compare, observe


SOURCE = Path(__file__).resolve().parents[2] / "Visualize" / "Visualize"
INPUTS = ("intersection.net.xml", "intersection.rou.xml", "intersection.sumocfg",
          "detectors.add.xml", "viewsettings.xml")


def run(folder, cycles, paired, actuator=False, profile=None, gui=False, estimate=False, extended=False):
    actuator = actuator or bool(profile)
    if gui and not actuator:
        raise ValueError("Use --gui with --profile linked or --actuator")
    if cycles < 1:
        raise ValueError("Expected at least one full cycle")
    folder.mkdir(parents=True, exist_ok=False)
    hashes = {}
    for name in INPUTS:
        path = Path(shutil.copyfile(SOURCE / name, folder / name))
        hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    config = ET.parse(folder / "intersection.sumocfg")
    expected = {"net-file": INPUTS[0], "route-files": INPUTS[1],
                "additional-files": INPUTS[3], "gui-settings-file": INPUTS[4]}
    if ({e.tag: e.get("value") for e in config.find("input")} != expected
            or config.find("output") is not None
            or any(e.get("file") != "NUL" for e in ET.parse(folder / INPUTS[3]).getroot())
            or float(config.find("time/begin").get("value")) != 0):
        raise ValueError("Study requires the registered input-only configuration starting at zero")
    step = float(config.find("time/step-length").get("value"))
    data = inventory(folder / INPUTS[0])
    if actuator:
        from .actuated import fixed_plan, simulate
        fixed_plan(data)
    periods = {sum(d for _, d in m["phases"]) for m in data["movements"]}
    if len(periods) != 1:
        raise ValueError("Expected a common fixed cycle")
    seconds = cycles * periods.pop()
    if seconds > float(config.find("time/end").get("value")):
        raise ValueError("Study exceeds configured horizon")
    extra = ET.Element("additional")
    for tls in sorted({m["tls_id"] for m in data["movements"]}):
        ET.SubElement(extra, "timedEvent", type="SaveTLSStates", source=tls, dest="tls.xml.gz")
    ET.ElementTree(extra).write(folder / "tls.add.xml")
    if actuator:
        if gui:
            shutil.copytree(SOURCE / "images", folder / "images")
        simulate(folder, data, seconds, step, paired, profile, gui)
        return analyze(folder, data, seconds, step, cycles, hashes, paired, estimate, extended)
    for name in (["baseline", "observed"] if paired else ["observed"]):
        cmd = ["sumo", "-c", INPUTS[2], "--end", str(seconds), "--no-step-log",
               "--vehroute-output", name + ".xml", "--vehroute-output.write-unfinished",
               "--vehroute-output.exit-times", "--summary", name + "-summary.xml"]
        if name == "observed":
            cmd += ["--additional-files", "detectors.add.xml,tls.add.xml",
                    "--fcd-output", "fcd.xml.gz", "--fcd-output.attributes", "id,lane,type,speed,pos"]
        with (folder / (name + ".log")).open("w") as log:
            subprocess.run(cmd, cwd=folder, check=True, stdout=log, stderr=subprocess.STDOUT)
    analyze(folder, data, seconds, step, cycles, hashes, paired, estimate, extended)


def analyze(folder, data, seconds, step, cycles, hashes, paired, estimate=False, extended=False):
    study = ApproachStudy(folder, data, step)
    quality = {}
    boundaries = {} if extended else None
    counts, errors = observe(folder, data, round(seconds / step), step, study, quality=quality,
                             boundaries=boundaries)
    diff = compare(folder) if paired else None
    if diff and any(diff.values()):
        errors["*"].add("BASELINE_MISMATCH")

    stages = {}
    def publish(model, stem, *, g14=False):
        result = report(model, counts, errors, seconds, cycles, g14=g14)
        stages[stem] = result["valid"]
        if g14:
            result["coverage_stages"] = dict(stages)
            from .windows import lane_windows
            result["lane_windows"] = lane_windows(model, boundaries, errors)
        write_report(folder, result, study, quality, hashes, diff, step, stem)

    # Apply the assumption only after observation, with identical counts and phases.
    if estimate or extended:
        publish(data, "strict")
        phases = {m["movement_id"]: m["phases"] for m in data["movements"]}

        def alternative(fit):
            model = inventory(folder / INPUTS[0], estimate=True, fit=fit)
            for move in model["movements"]:
                move["phases"] = phases[move["movement_id"]]
            return model

        publish(alternative(False), "floor" if extended else "report")
        if extended:
            fitted = alternative(True)
            publish(fitted, "fit")
            publish(fitted, "report", g14=True)
    else:
        publish(data, "report")
    if diff and any(diff.values()):
        raise SystemExit("Baseline mismatch")


def write_report(folder, result, study, quality, hashes, diff, step, stem):
    result["collision_quality"] = quality
    for row in result["rows"]:
        row["collision_warnings"] = [e["time_s"] for e in quality["events"]
                                     if row["lane"] in e["affected_lanes"]]
    study.attach(result)
    demand = folder / "observed-demand.json"
    if demand.exists():
        result["actuator"] = json.loads(demand.read_text(encoding="utf8"))
    result.update(inputs=hashes, baseline_differences=diff, step_s=step,
                  sumo=subprocess.check_output(["sumo", "--version"], text=True).splitlines()[0])
    (folder / (stem + ".json")).write_text(json.dumps(result, ensure_ascii=False, indent=2,
                                                   allow_nan=False), encoding="utf-8")
    from .view import render
    render(result, folder / ("index.html" if stem == "report" else stem + ".html"))
    print(folder, result["radius_mode"], result["measured"], "measured,", result["valid"], "LOS,", diff)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--radius-mode", choices=["STRICT_TCCS", "ESTIMATED_TCCS", "EXTENDED_STUDY"],
                        default="STRICT_TCCS", help="ESTIMATED_TCCS adds the 8 m floor. EXTENDED_STUDY also tests left fits and G.14.")
    parser.add_argument("--cycles", type=int, default=2)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compare", action="store_true", help="Also run a baseline without probes")
    parser.add_argument("--actuator", action="store_true", help="Use normal ScenarioDemandActuator and FIXED demo timing")
    parser.add_argument("--gui", action="store_true", help="Show the observed run live in SUMO-GUI")
    parser.add_argument("--profile", choices=["mixed", "through", "corridors", "linked"], help="Private 4800 veh/h study using the actuator")
    parser.add_argument("--publish", action="store_true", help="Publish the mixed extended study to its dedicated Gold table")
    args = parser.parse_args()
    if args.publish and (args.profile != "mixed" or args.radius_mode != "EXTENDED_STUDY"):
        parser.error("--publish requires --profile mixed --radius-mode EXTENDED_STUDY")
    run(args.out.resolve(), args.cycles, args.compare, args.actuator, args.profile, args.gui, args.radius_mode == "ESTIMATED_TCCS",
        args.radius_mode == "EXTENDED_STUDY")
    if args.publish:
        from de.gold.los23 import publish
        publish(args.out.resolve())
