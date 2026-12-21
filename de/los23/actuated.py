"""Run the project's normal demand and FIXED demo plan on a private SUMO."""
import json
import os
from types import SimpleNamespace
from xml.etree import ElementTree as ET


def fixed_plan(data):
    from simulation.analytics_timing import GREEN_SECONDS
    for move in data["movements"]:
        phases = move["phases"]
        green = GREEN_SECONDS[move["tls_id"]]
        move["phases"] = [(s, float(green) if i in (0, 2) else duration)
                          for i, (s, duration) in enumerate(phases)]
        if sum(d for _, d in move["phases"]) != 60:
            raise ValueError("Unexpected demo cycle")


def simulate(folder, data, seconds, step, paired, profile=None, gui=False):
    import traci
    import configuration.config as cfg
    from actuators.demand_inputs import runtime_route_files
    from configuration.model_params import get_registry
    from configuration.vehicle_behavior import behavior_config
    from runtime.network_controller import NetworkRuntimeController
    from simulation.analytics_timing import configure_fixed_cycle

    if behavior_config()["active_profile"] != "legacy" or cfg.SUMO_STEP_LENGTH != step:
        raise ValueError("Only the current legacy behavior and configured step are supported")
    config = folder / "intersection.sumocfg"
    routes = runtime_route_files(config, folder, get_registry().boundary_sources())
    if ET.parse(routes).find("flow") is not None:
        raise ValueError("XML demand still present after ownership transfer")
    tls = [SimpleNamespace(tls_id=t) for t in sorted({m["tls_id"] for m in data["movements"]})]
    for name in (["baseline", "observed"] if paired else ["observed"]):
        runtime = NetworkRuntimeController(sorted({m["intersection_id"] for m in data["movements"]}))
        if profile:
            from .profiles import StudyRegistry, private_actuator
            reg = StudyRegistry(get_registry(), profile)
            reg.save(folder)
            runtime.demand = private_actuator(reg)
        runtime.demand._baseline_owned = True
        cmd = ["sumo", "-c", str(config), "--seed", str(cfg.SIM_SEED), "--route-files", routes,
               "--no-step-log", "--log", str(folder / (name + ".log")),
               "--vehroute-output", str(folder / (name + ".xml")), "--vehroute-output.exit-times",
               "--vehroute-output.write-unfinished", "--summary", str(folder / (name + "-summary.xml"))]
        if name == "observed":
            if gui:
                cmd[0] = "sumo-gui"
                cmd += ["--start", "--delay", "4", "--quit-on-end"]
            cmd += ["--additional-files", str(folder / "detectors.add.xml") + "," + str(folder / "tls.add.xml"),
                    "--fcd-output", str(folder / "fcd.xml.gz"), "--fcd-output.attributes", "id,lane,type,speed,pos"]
        label = f"los23-{os.getpid()}-{name}"
        traci.start(cmd, label=label, doSwitch=False)
        connection = traci.getConnection(label)
        try:
            configure_fixed_cycle(connection.trafficlight, tls)
            if gui and name == "observed":
                view = connection.gui.getIDList()[0]
                connection.gui.setOffset(view, 374., 366.)
                connection.gui.setZoom(view, 100.)
            for i in range(round(seconds / step)):
                if profile:
                    # Static experiments have no overlays or control messages.
                    # Retain the full actuator tick and count outcomes from SUMO files.
                    runtime.demand.tick(connection, round(i * step, 6) - round((i-1) * step, 6))
                    connection.simulationStep()
                    continue
                runtime.pre_step_actuators(connection, round(i * step, 6))
                connection.simulationStep()
                runtime.demand.research_on_step(connection)
        finally:
            connection.close()
        snapshot = runtime.demand.research_snapshot()
        if profile:
            vehicles = ET.parse(folder / (name + ".xml")).findall("vehicle")
            departed = [v for v in vehicles if float(v.get("depart", "-1")) >= 0]
            arrived = sum(v.get("arrival") is not None for v in departed)
            snapshot = dict(requested=snapshot["requested"], accepted=snapshot["accepted"],
                            departed=len(departed), arrived=arrived,
                            route_failures=snapshot["route_failures"], target_vph=sum(reg.targets.values()))
        snapshot.update(seed=runtime.demand.seed, sumo_seed=cfg.SIM_SEED, profile=profile or "normal")
        (folder / (name + "-demand.json")).write_text(json.dumps(snapshot, indent=2), encoding="utf8")
