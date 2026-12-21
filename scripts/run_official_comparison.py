"""Run a matched full Fixed/Adaptive pair and wait for published OFFICIAL results."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from urllib.parse import urlencode

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "Visualize")]


def checkpoint_hashes(folder):
    hashes = {
        f"agent_{node}.{suffix}": hashlib.sha256((folder / f"agent_{node}.{suffix}").read_bytes()).hexdigest()
        for node in ("A", "B", "C", "D", "M")
        for suffix in ("pt", "meta.json")
    }
    for suffix in ("pt", "meta.json"):
        global_path = folder / f"global_q_net.{suffix}"
        if global_path.is_file():
            hashes[f"global_q_net.{suffix}"] = hashlib.sha256(global_path.read_bytes()).hexdigest()
    return hashes


def command(mode, run_id, models):
    return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
            str(ROOT / "scripts/start-shared-sumo.ps1"), "-ControlMode", mode,
            "-MaxSimTime", "420", "-RunId", run_id, "-ModelsDir", str(models), "-Headless", "-Fast"]


class SpringSession(requests.Session):
    """Refresh an expired session once for reads from the configured API only."""

    def __init__(self, base, username, password):
        super().__init__()
        self.base = base.rstrip('/')
        self._credentials = {"username": username, "password": password}

    def login(self):
        response = super().request('POST', self.base + '/api/auth/login', timeout=15,
                                   json=self._credentials, allow_redirects=False)
        response.raise_for_status()
        if response.is_redirect:
            raise requests.RequestException('Authentication redirected; check the configured API base URL')

    def request(self, method, url, **kwargs):
        response = super().request(method, url, **kwargs)
        if response.status_code == 401 and method.upper() == 'GET' and url.startswith(self.base + '/api/'):
            print('Spring login session expired; signing in again to read the saved results.', flush=True)
            self.login()
            # Deliberately bypass this override: failed re-authentication must not
            # loop forever, and mutation requests are never replayed.
            response = super().request(method, url, **kwargs)
        return response


def api(session, base, path):
    response = session.get(base + path, timeout=30)
    response.raise_for_status()
    return response.json()["data"]


def pipeline_progress():
    """Best-effort heartbeat; monitoring must never alter publication eligibility."""
    parts = []
    for name, port in (("Silver", 8095), ("Gold", 8096)):
        try:
            response = requests.get(f"http://localhost:{port}/health", timeout=3)
            response.raise_for_status()
            health = response.json()
            if name == "Silver":
                lag = health.get("metrics", {}).get("source_lag", {}).get("changes", "?")
                parts.append(f"Silver={health.get('status', '?')} pending={lag} fault={health.get('fault_message', '')}")
            else:
                progress = health.get("progress", {})
                parts.append(f"Gold={health.get('state', '?')} cursor={progress.get('gold_change', '?')}/{progress.get('silver_change', '?')}")
        except (requests.RequestException, ValueError) as error:
            parts.append(f"{name}=unavailable ({type(error).__name__})")
    return " | ".join(parts)


def wait_official(session, base, run_id, timeout, output):
    deadline = time.monotonic() + timeout
    next_heartbeat = time.monotonic() + 60
    previous = None
    while time.monotonic() < deadline:
        try:
            run = api(session, base, f"/api/analytics/runs/{run_id}")
        except requests.RequestException as error:
            status = error.response.status_code if error.response is not None else None
            if status is not None and status not in (429, 502, 503, 504):
                raise
            print(f"{run_id}: temporary analytics API error ({status or type(error).__name__}); retrying without repeating the simulation", flush=True)
            time.sleep(10)
            continue
        publication = run["publication"]
        metadata = run.get("metadata", {})
        state = (publication["status"], publication.get("reason"), metadata.get("official_evaluation_status"))
        if state != previous:
            print(f"{run_id}: publication={state[0]} official={state[2]} reason={state[1]}", flush=True)
            previous = state
        if time.monotonic() >= next_heartbeat:
            print(pipeline_progress(), flush=True)
            next_heartbeat = time.monotonic() + 60
        (output / f"{run_id}-publication.json").write_text(json.dumps(run, indent=2), encoding="utf-8")
        if publication["status"] == "PUBLISHED" and not metadata.get("provisional", False):
            if metadata.get("official_evaluation_status") != "AVAILABLE":
                raise RuntimeError(f"Completed run has no OFFICIAL evaluation: {state}; see publication JSON")
            return run
        if publication["status"] in ("INELIGIBLE", "FAULTED"):
            raise RuntimeError(f"Run publication cannot proceed: {state}")
        time.sleep(10)
    raise TimeoutError(f"Timed out waiting for OFFICIAL publication of {run_id}. Run IDs and logs are preserved.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--validate-only", action="store_true", help="Check settings and models; do not start SUMO")
    parser.add_argument("--models", type=Path, default=Path(os.getenv("RL_MODELS_DIR", str(ROOT / "AI_Control_Traffic_Light/models"))))
    parser.add_argument("--api-base", default="http://localhost:8085")
    parser.add_argument("--publication-timeout", type=float, default=1800)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--resume", type=Path, help="Continue a saved pair without repeating completed runs")
    parser.add_argument("--results-only", action="store_true", help="Collect an existing completed pair; never start SUMO")
    args = parser.parse_args(argv)
    if args.results_only and not args.resume:
        parser.error('--results-only requires --resume with the saved pair directory')
    models = args.models.expanduser().resolve()
    from AI_Control_Traffic_Light.config.settings import load_rl_config
    from AI_Control_Traffic_Light.agents.agent_manager import AgentManager
    AgentManager(load_rl_config(), trainable=False).load_models(models, strict=True)
    frozen_models = checkpoint_hashes(models)
    import configuration.config as cfg
    if cfg.SIM_END_SEC != 420:
        raise ValueError("This pair requires the configured 420-second evaluation end")
    import uuid
    ids = {mode: str(uuid.uuid4()) for mode in ("FIXED", "ADAPTIVE")}
    environment = dict(os.environ, SUMO_SEED="42", WARMUP_SEC="120", SUMO_STEP_LENGTH="0.01", PUBLISH_NODES="A,B,C,D,M")
    if args.resume:
        saved = json.loads((args.resume / "pair.json").read_text(encoding="utf-8"))
        if saved["checkpoint_hashes"] != frozen_models:
            raise RuntimeError("Selected checkpoints differ from the saved pair")
        if (saved["sumo_seed"], saved["warmup_sec"], saved["end_sec"], saved["step_sec"]) != (42, 120, 420, 0.01):
            raise RuntimeError("Saved pair does not match the full comparison configuration")
        ids = saved["runs"]
        if set(ids) != {"FIXED", "ADAPTIVE"} or ids["FIXED"] == ids["ADAPTIVE"]:
            raise ValueError("Saved pair must contain two distinct Fixed/Adaptive run IDs")
        for run_id in ids.values():
            uuid.UUID(run_id)
    print("Matched pair: normal demand; SUMO seed 42; warm-up 120 s; cutoff 420 s; step 0.01 s.", flush=True)
    if args.results_only:
        print("Results-only: reading the saved completed runs; SUMO will not be started.", flush=True)
    else:
        print("Two sequential headless runs, without realtime pacing. Existing demand seed is frozen in each manifest.", flush=True)
    if args.validate_only:
        for mode, run_id in ids.items():
            print(subprocess.list2cmdline(command(mode, run_id, models)))
        print("Preflight passed. No simulation was started.")
        return 0

    # Fail before the first expensive run if the API/session or service mount is unavailable.
    session = SpringSession(args.api_base, os.getenv("TRAFFIC_USERNAME", "admin"), os.getenv("TRAFFIC_PASSWORD", "admin123"))
    session.login()
    api(session, args.api_base, "/api/analytics/runs?page=0")
    try:
        policy = api(session, args.api_base, "/api/analytics/comparison-policy")
    except requests.RequestException as error:
        raise RuntimeError("Restart Spring with 'task spring' to load the comparison fix before running this pair") from error
    if policy.get("routeGenerationPolicy") != "deterministic-runtime-preparation-v1":
        raise RuntimeError("Spring comparison policy is outdated; restart it before running simulations")
    mounts = json.loads(subprocess.check_output(["docker", "inspect", "orion-projector-v1"], text=True))[0]["Mounts"]
    run_roots = [Path(m["Source"]) for m in mounts if m["Destination"] == "/app/Visualize/artifacts/runs" and m["Type"] == "bind"]
    if len(run_roots) != 1:
        raise RuntimeError("Cannot locate the shared run registry")
    shared_runs = run_roots[0]
    if args.results_only:
        for mode, run_id in ids.items():
            path = shared_runs / run_id / 'run_manifest.json'
            manifest = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
            if manifest.get('runStatus') != 'COMPLETE' or manifest.get('control_mode') != mode:
                raise RuntimeError(f'Results-only requires a completed {mode} run {run_id}; no simulation will be started')
    with sqlite3.connect((shared_runs / "active_run.sqlite3").resolve().as_uri() + "?mode=ro", uri=True) as registry:
        if not args.results_only and registry.execute("SELECT COUNT(*) FROM runs WHERE status='RUNNING'").fetchone()[0]:
            raise RuntimeError("An existing run is still RUNNING. Finish/stop it before starting this pair.")
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    output = (args.resume or args.output or ROOT / "Visualize/artifacts/official-comparisons" / timestamp).resolve()
    if not args.resume:
        output.mkdir(parents=True, exist_ok=False)
        (output / "pair.json").write_text(json.dumps({"runs": ids, "checkpoint_hashes": frozen_models,
            "sumo_seed": 42, "warmup_sec": 120, "end_sec": 420, "step_sec": 0.01}, indent=2), encoding="utf-8")
    print(f"Evidence: {output}", flush=True)
    for mode, run_id in ids.items():
        if checkpoint_hashes(models) != frozen_models:
            raise RuntimeError("Checkpoint files changed during the pair")
        manifest_path = shared_runs / run_id / "run_manifest.json"
        if args.resume and manifest_path.is_file():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if manifest["runStatus"] != "COMPLETE" or manifest["control_mode"] != mode:
                raise RuntimeError(f"Saved run {run_id} is interrupted or has a different mode; it cannot be overwritten")
            print(f"Keeping completed {mode} run {run_id}; waiting for its publication", flush=True)
            wait_official(session, args.api_base, run_id, args.publication_timeout, output)
            continue
        if args.results_only:
            raise RuntimeError(f'Results-only mode will not start missing run {run_id}')
        print(f"Starting {mode}: {run_id}", flush=True)
        with (output / f"{mode.lower()}.log").open("w", encoding="utf-8") as log:
            process = subprocess.Popen(command(mode, run_id, models), cwd=ROOT, env=environment,
                stdout=log, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
            try:
                while process.poll() is None:
                    try:
                        stats = requests.get("http://localhost:9090/stats", timeout=4).json()
                        print(f"{mode}: simulation time {stats.get('simulation_time_sec', 'starting')} / 420 s", flush=True)
                    except requests.RequestException:
                        pass
                    time.sleep(15)
            except KeyboardInterrupt:
                process.send_signal(signal.CTRL_BREAK_EVENT)
                print("Graceful stop requested. Interrupted runs remain ineligible for OFFICIAL comparison.", flush=True)
                raise
            if process.returncode:
                raise RuntimeError(f"{mode} failed with exit code {process.returncode}; see its log")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest["runStatus"] != "COMPLETE" or manifest["control_mode"] != mode:
            raise RuntimeError(f"Unexpected final lifecycle or controller for {run_id}")
        wait_official(session, args.api_base, run_id, args.publication_timeout, output)
    if checkpoint_hashes(models) != frozen_models:
        raise RuntimeError("Checkpoint files changed during the pair")
    query = urlencode({"fixedRunId": ids["FIXED"], "adaptiveRunId": ids["ADAPTIVE"]})
    comparison = api(session, args.api_base, "/api/analytics/compare?" + query)
    (output / "comparison.json").write_text(json.dumps(comparison, indent=2), encoding="utf-8")
    if not comparison["compatible"]:
        raise RuntimeError("Comparison blocked: " + "; ".join(comparison["reasons"]))
    dashboard = "http://localhost:5173/experiments?" + urlencode({"fixed": ids["FIXED"], "adaptive": ids["ADAPTIVE"], "run": ids["ADAPTIVE"], "purpose": "OFFICIAL"})
    (output / "dashboard-url.txt").write_text(dashboard, encoding="utf-8")
    print("PASS: published compatible OFFICIAL pair. Open:\n" + dashboard, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
