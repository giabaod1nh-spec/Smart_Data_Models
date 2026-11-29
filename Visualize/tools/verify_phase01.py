"""Exercise the existing backend, headless, without publishers or external consumers."""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation.backend import SumoBackend


def run(profile, seconds=30):
    backend = SumoBackend(use_gui=False)
    try:
        backend.start()
        backend.set_demand_profile(profile)
        while backend.simulation_time_sec < seconds:
            backend.step()
        snapshot = backend.runtime.demand.research_snapshot()
        assert snapshot["conserved"]
        assert snapshot["departure_delay_mean_s"] is None or snapshot["departure_delay_mean_s"] >= -1e-6
        return snapshot
    finally:
        backend.stop()


if __name__ == "__main__":
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 30
    results = {p: run(p, seconds) for p in ("normal", "peak", "oversaturated")}
    repeat = run("normal", seconds)
    results["normal_reproducible"] = results["normal"] == repeat
    output = Path(__file__).resolve().parents[1] / "artifacts" / "phase01-validation.json"
    output.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))
