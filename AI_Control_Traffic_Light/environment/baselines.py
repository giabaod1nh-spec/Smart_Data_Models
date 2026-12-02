"""SUMO actuated and movement-level max-pressure comparison controllers."""
from copy import deepcopy

from AI_Control_Traffic_Light.environment.action_executor import KEEP, SWITCH


def configure_actuated(backend, config):
    for sc in backend.signals.values():
        if len(sc.tls_ids) != 1:
            raise ValueError("Actuated baseline requires a physical single-TLS node")
        tl = backend._traci.trafficlight
        logic = deepcopy(tl.getAllProgramLogics(sc.tls_id)[0])
        logic.type, logic.programID = 3, "rl-actuated"
        for ph in logic.phases:
            if "y" in ph.state.lower():
                ph.minDur = ph.maxDur = ph.duration
            else:
                ph.minDur, ph.maxDur = config.min_green_sec, config.max_green_sec
        tl.setProgramLogic(sc.tls_id, logic)
        tl.setProgram(sc.tls_id, logic.programID)


def max_pressure_action(backend, node_id):
    """Sum q(in,movement)-q(out)/lane over movements served by each green."""
    import configuration.config as cfg
    from configuration.model_params import get_pcu

    traci = backend._traci
    tls = cfg.NODE_TO_TLS[node_id]
    movements = [c for c in cfg._TOPOLOGY_CATALOG["connections"] if c.get("tl") == tls]
    queues = {}
    downstream = {}
    for direction, approach in cfg.APPROACH_EDGES[tls].items():
        for lane in cfg.approach_lane_ids(tls, direction):
            for vid in traci.lane.getLastStepVehicleIDs(lane):
                if traci.vehicle.getSpeed(vid) >= cfg.HALTING_SPEED_MS:
                    continue
                route = list(traci.vehicle.getRoute(vid))
                idx = int(traci.vehicle.getRouteIndex(vid))
                try:
                    pos = route.index(approach, max(0, idx))
                except ValueError:
                    continue
                if pos + 1 < len(route):
                    key = (approach, route[pos + 1])
                    queues[key] = queues.get(key, 0.0) + get_pcu(traci.vehicle.getTypeID(vid))
    for edge in cfg.OUTGOING_EDGES[tls]:
        pcu = 0.0
        for lane in cfg.edge_lane_ids(edge):
            for vid in traci.lane.getLastStepVehicleIDs(lane):
                if traci.vehicle.getSpeed(vid) < cfg.HALTING_SPEED_MS:
                    pcu += get_pcu(traci.vehicle.getTypeID(vid))
        downstream[edge] = pcu / max(1, cfg.EDGE_LANE_COUNTS[edge])
    scores = {}
    phases = cfg._TOPOLOGY_CATALOG["signal_programs"][tls][0]["phases"]
    for name in ("NS_GREEN", "EW_GREEN"):
        state = phases[cfg.PHASE_NAME_TO_INDEX_BY_NODE[node_id][name]]["state"]
        served = {(c["from"], c["to"]) for c in movements if state[c["linkIndex"]] in "Gg"}
        scores[name] = sum(queues.get(pair, 0.0) - downstream.get(pair[1], 0.0) for pair in served)
    current = backend.signals[node_id].current_phase_name(traci)
    if "GREEN" not in current:
        return KEEP
    other = "EW_GREEN" if current == "NS_GREEN" else "NS_GREEN"
    return SWITCH if scores[other] > scores[current] + 1e-6 else KEEP
