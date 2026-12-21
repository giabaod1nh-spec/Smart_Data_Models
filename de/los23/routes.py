"""Audit configured OD candidates against realized routes for a private study."""
import argparse
import csv
import json
import os
from pathlib import Path
from xml.etree import ElementTree as ET

from .model import inventory


def probe(folder):
    """Resolve positive-weight choices via the actual insertion path at t=0.

    Separate process, no simulation steps. Requests never enter the measured run.
    """
    import traci
    from actuators.demand import ScenarioDemandActuator, VehicleRequest
    from configuration.model_params import get_registry
    from configuration.turn_routes import turn_edge_for_route_key, to_edge_for_route_key

    reg = get_registry()
    demand = ScenarioDemandActuator(seed=reg.insertion_policy().get("demand_seed", 42))
    study = folder / "demand-profile.json"
    if study.exists():
        from .profiles import StudyRegistry, private_actuator
        saved = json.loads(study.read_text(encoding="utf8"))
        reg = StudyRegistry(reg, saved["profile"])
        if saved != json.loads(json.dumps(vars(reg))):
            raise ValueError("Demand profile drift since simulation")
        demand = private_actuator(reg)
    weights = reg.export_effective_config()["composition"]["weights"]
    rows = []
    label = f"los23-probe-{os.getpid()}"
    traci.start(["sumo", "-c", str(folder / "intersection.sumocfg"),
                 "--route-files", str(folder / "runtime_routes_0.rou.xml"),
                 "--seed", "42", "--no-step-log"], label=label, doSwitch=False)
    connection = traci.getConnection(label)
    try:
        for sid, src in reg.boundary_sources().items():
            for key, share in src["route_distribution"].items():
                for vt, weight in weights.items():
                    if share <= 0 or weight <= 0:
                        continue
                    n = len(rows) + 1
                    demand._retry_requests[sid] = VehicleRequest(
                        n, sid, key, src["source_edge"], turn_edge_for_route_key(sid, key, src),
                        to_edge_for_route_key(sid, key, src), vt)
                    if not demand._try_insert(connection, sid, None):
                        raise ValueError(f"Could not resolve {key} for {vt}")
                    edges = connection.route.getEdges(f"r_{sid}_{n}")
                    rows.append(dict(key=key, type=vt, edges=edges))
    finally:
        connection.close()
    return rows


def coverage(data, candidates, realized, report):
    # A matching edge pair permits a movement but does not determine lane choice.
    def links(routes):
        return {(a, b) for route in routes for a, b in zip(route, route[1:])}
    before = links(r["edges"] for r in candidates)
    after = links(realized)
    pairs = {m["movement_id"]: (m["edge_id"], m["outgoing_lane_id"].rsplit("_", 1)[0])
             for m in data["movements"]}
    for r in report["rows"]:
        moves = r["movements"]
        def directions(links):
            return ",".join(sorted({m["dir"] for m in moves if pairs[m["id"]] in links}))
        served = sum(sum(m["counts"]["served"].values()) for m in moves)
        yield dict(node=r["node"], approach=r["approach"], lane=r["lane"],
                   candidate_turns=directions(before), realized_route_turns=directions(after),
                   served=served, pending=sum(sum(m["counts"]["final"].values()) for m in moves),
                   measured=r["measured"], model_los=r["los"], reasons=" | ".join(r["reasons"]),
                   engineering_blockers=" | ".join(r.get("engineering_blockers", [])))


def audit(folder):
    report = json.loads((folder / "report.json").read_text(encoding="utf8"))
    if "actuator" not in report:
        raise ValueError("Requires a completed --actuator run")
    data = inventory(folder / "intersection.net.xml")
    path = folder / "candidate-routes.json"
    if not path.exists():
        path.write_text(json.dumps(probe(folder), indent=2), encoding="utf8")
    candidates = json.loads(path.read_text(encoding="utf8"))
    routes = [r.get("edges").split() for r in ET.parse(folder / "observed.xml").iter("route")]
    rows = list(coverage(data, candidates, routes, report))
    with (folder / "lane-coverage.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(len(candidates), "candidate routes,", len(routes), "observed vehicle routes")
    print("Lanes without a matching observed route:", [r["lane"] for r in rows if not r["realized_route_turns"]])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    audit(parser.parse_args().study.resolve())
