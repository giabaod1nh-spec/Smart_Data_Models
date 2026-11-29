"""Controlled condition experiment through the existing SumoBackend."""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation.backend import SumoBackend


def experiment(condition, seconds):
    backend = SumoBackend(use_gui=False)
    try:
        backend.start()
        backend.set_demand_profile(condition.lower())
        # Equal total and allocation isolate OD movement bias.
        backend.runtime.demand.set_traffic_condition(condition, total_vph=16000)
        while backend.simulation_time_sec < seconds:
            backend.step()
            if not backend.runtime.demand.research_snapshot()["conserved"]:
                raise AssertionError("conservation failure")
        return backend.runtime.demand.research_snapshot()
    finally:
        backend.stop()


if __name__ == "__main__":
    condition = sys.argv[1]
    seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 120
    result = experiment(condition, seconds)
    output = Path(__file__).resolve().parents[1] / "artifacts" / f"phase01-od-{condition}.json"
    output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
