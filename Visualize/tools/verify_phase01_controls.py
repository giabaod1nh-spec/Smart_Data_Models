"""Record restart and mapper/publication behavior on the real backend."""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation.backend import SumoBackend
from app.traci_runner import publish_once
from integration.orion.entity_mapper import build_all_entities
from api import control_api


if __name__ == "__main__":
    backend = SumoBackend(use_gui=False)
    results = {}
    try:
        backend.start()
        backend.set_demand_profile("normal")
        while backend.simulation_time_sec < 5:
            backend.step()
        control_api.engine = backend
        health = control_api.health()
        assert set(health["insertion_stats"]) == {"scheduled_total", "inserted_total", "failed_total", "pending_total"}
        captured = []
        published = publish_once(backend, captured.append, build_all_entities)
        results["consumer_mapping"] = {"published_return": published, "captured_entities": len(captured),
                                        "valid_id_type": all("id" in e and "type" in e for e in captured),
                                        "transport": "in-process callback; no live broker/Orion"}
        previous = backend.runtime.demand.research_snapshot()
        backend.stop()
        backend.start()
        results["same_instance_restart"] = {
            "sumo_time": backend.simulation_time_sec,
            "demand_time": backend.runtime.demand._clock,
            "requested_before": previous["requested"],
            "requested_after": backend.runtime.demand.research_snapshot()["requested"],
            "status": "PASS" if backend.runtime.demand._clock == 0 else "FAIL"}
    finally:
        backend.stop()
    from verify_od_phase01 import experiment
    first = experiment("NORMAL", 10)
    second = experiment("NORMAL", 10)
    results["same_seed_reproducibility"] = {"status": "PASS" if first == second else "FAIL",
                                             "seconds": 10, "requested": first["requested"]}
    output = Path(__file__).resolve().parents[1] / "artifacts" / "phase01-controls.json"
    output.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))
