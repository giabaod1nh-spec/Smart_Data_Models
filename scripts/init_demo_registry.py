"""Create an empty live-run registry for the isolated demo runtime."""
import sys
from pathlib import Path

repo = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(repo / 'Visualize'))
from runtime.active_run_registry import ActiveRunRegistry

ActiveRunRegistry(repo / 'demo_runtime/visualize/runs/active_run.sqlite3')
