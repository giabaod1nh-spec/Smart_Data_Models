"""
SumoBackend — TraCI facade with multi-node snapshot/control + command queue.
"""
from __future__ import annotations

import logging
import json
import os
import shutil
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import configuration.config as cfg
from control.runtime_state import SimulationRuntimeState
from control.command_executor import drain_with_tracking
from configuration.model_params import get_registry
from runtime.run_manifest import atomic_write_json, build_and_write_manifest, read_verified_v1_manifest
from runtime.active_run_registry import ActiveRunRegistry, current_runtime_owner
from runtime.run_heartbeat import RunHeartbeatWorker
from runtime.run_lifecycle_reconciler import ensure_reconciler_started, reconcile_before_activation
from simulation.scenario_manager import SumoScenarioManager
from simulation.signal_controller import SumoSignalController
from observation.snapshot_provider import SumoSnapshotProvider
from runtime.command_queue import CommandQueue
from runtime.network_controller import NetworkRuntimeController
from observation.trip_collector import TripCollector

log = logging.getLogger(__name__)


class SumoBackend:
    def __init__(
        self,
        sumo_config: Optional[os.PathLike] = None,
        use_gui: Optional[bool] = None,
        publish_node: Optional[str] = None,
        publish_nodes: Optional[List[str]] = None,
        simulation_run_id: Optional[str] = None,
        v1_observations: bool = False,
        v1_publishing: bool = False,
        behavior_experiment: Optional[dict] = None,
        analytics_measurements: bool = False,
        seed: Optional[int] = None,
        demand_seed: Optional[int] = None,
        stochastic_demand: bool = False,
        trip_metrics: bool = False,
        planned_cutoff: Optional[float] = None,
    ):
        if v1_publishing and not v1_observations:
            raise ValueError("V1 publishing requires V1 observation generation")
        self.sumo_config = cfg.SUMO_CONFIG if sumo_config is None else sumo_config
        self.sumo_seed = cfg.SIM_SEED if seed is None else int(seed)
        self.planned_cutoff = planned_cutoff if planned_cutoff and planned_cutoff > 0 else cfg.SIM_END_SEC
        self.demand_seed = demand_seed
        self.use_gui = cfg.SUMO_GUI if use_gui is None else use_gui
        nodes = publish_nodes or cfg.PUBLISH_NODES
        for n in nodes:
            if n not in cfg.NODE_TO_TLS:
                raise ValueError(f"Unknown publish node '{n}'. Known: {list(cfg.NODE_TO_TLS)}")
        self.publish_nodes = list(nodes)
        self.publish_node = publish_node or self.publish_nodes[0]

        self._traci = None
        self.behavior_experiment = dict(behavior_experiment or {})
        self._started = False
        self._runtime_state = SimulationRuntimeState.STOPPED
        self.command_registry = None
        self.commands = CommandQueue()
        self.trips = TripCollector(detailed=trip_metrics)
        self.analytics_measurements = analytics_measurements
        self.analytics = None

        self.signals: Dict[str, SumoSignalController] = {}
        self.scenarios: Dict[str, SumoScenarioManager] = {}
        self.snapshots: Dict[str, SumoSnapshotProvider] = {}
        for node in self.publish_nodes:
            tls = cfg.NODE_TO_TLS[node]
            self.signals[node] = SumoSignalController(
                tls,
                node_id=node,
                tls_ids=cfg.tls_ids_for_node(node),
                grouped_axes=cfg.GROUPED_TLS_AXES.get(node),
            )
            self.scenarios[node] = SumoScenarioManager(tls)
            self.snapshots[node] = SumoSnapshotProvider(tls, node)

        # Compat aliases for primary node
        self.tls_id = cfg.NODE_TO_TLS[self.publish_node]
        self.signal = self.signals[self.publish_node]
        self.scenario = self.scenarios[self.publish_node]
        self.snapshot_provider = self.snapshots[self.publish_node]

        self.current_scenario = "normal"
        self.per_node_scenario: Dict[str, str] = {n: "normal" for n in self.publish_nodes}
        self.trip_records: list = self.trips.records
        self.last_spawn_count = 0
        self.simulation_time_sec = 0.0
        self._exited_total = 0
        # Last snapshots / stats built on the TraCI simulation thread.
        # Control API must read these caches — TraCI is not thread-safe.
        self._snapshot_cache: Dict[str, dict] = {}
        self._stats_cache: dict = {}
        self._last_cache_sim_t: float = -1e9
        # TraCI runner: publish on next loop iteration (bypass publish_interval).
        self._publish_asap: bool = False
        # Observation/context cadence (not every TraCI micro-step when step_length≪1s)
        self._cache_interval_sec: float = float(os.getenv("OBSERVATION_INTERVAL_SEC", "1.0"))
        self._last_obs_sim_t: float = -1e9
        self._observation_seq: int = 0
        self._completed_simulation_steps: int = 0
        self.v1_observations_enabled = v1_observations
        self.v1_publishing = v1_publishing
        self.v1_run_registry = None
        self.v1_run_generation = None
        self.runtime_owner = None
        self.runtime_owner_id: Optional[str] = None
        self.heartbeat_worker: Optional[RunHeartbeatWorker] = None
        self.v1_failed_cycle_count = 0
        self.v1_successful_cycle_count = 0
        self.v1_topology_context = None
        self.last_v1_cycle = None
        self._last_v1_failure_logged = None
        self._v1_participating_nodes = tuple(self.publish_nodes)
        self._v1_runtime_catalog_bytes = None
        self._v1_catalog_freeze_error = None
        if v1_observations:
            try:
                self._v1_runtime_catalog_bytes = json.dumps(
                    cfg._TOPOLOGY_CATALOG, sort_keys=True, ensure_ascii=False, allow_nan=False,
                ).encode("utf-8")
            except (TypeError, ValueError) as exc:
                self._v1_catalog_freeze_error = str(exc)
                log.error("V1 catalog freeze failed: %s", exc)
        self.simulation_run_id: Optional[str] = None
        self.requested_simulation_run_id = simulation_run_id
        self.run_manifest: Optional[dict] = None
        self.runtime = NetworkRuntimeController(
            self.publish_nodes,
            demand_seed=demand_seed, stochastic_demand=stochastic_demand,
            **({"catalog": json.loads(self._v1_runtime_catalog_bytes)} if self._v1_runtime_catalog_bytes else {}),
        )
        self.control_mode = "FIXED"
        # Cooperative DQN controller (AI_Control_Traffic_Light) — lazy-loaded on
        # first switch to ADAPTIVE; fixed mode does not load model checkpoints.
        self._rl_controller = None
        self.runtime.set_control_mode("FIXED")
        for sig in self.signals.values():
            sig.preemption_enabled = False

    def start(self, *, control_mode: Optional[str] = None) -> None:
        if control_mode is not None and control_mode not in ("FIXED", "PREEMPTION_ENABLED", "MANUAL", "ADAPTIVE"):
            raise ValueError("Unknown initial control mode")
        self._runtime_state = SimulationRuntimeState.STARTING
        cfg.ensure_sumo_tools_on_path()
        if not os.environ.get("SUMO_HOME", "").strip():
            log.warning("SUMO_HOME is not set. TraCI import may fail.")
        try:
            from simulation.traci_adapter import TraCIAdapter
            traci = TraCIAdapter()
        except ImportError as e:
            raise RuntimeError(
                "Cannot import traci. Set SUMO_HOME. Detail: " + str(e)
            ) from e

        binary = cfg.resolve_sumo_binary(self.use_gui)
        config_path = str(self.sumo_config)
        if not os.path.isfile(config_path):
            raise FileNotFoundError(f"SUMO config not found: {config_path}")
        config_xml = ET.parse(config_path).getroot()
        net_setting = config_xml.find("./input/net-file")
        if net_setting is None or not net_setting.get("value"):
            raise ValueError(f"SUMO config has no input/net-file: {config_path}")
        net_path = (Path(config_path).resolve().parent / net_setting.get("value")).resolve()
        from topology.catalog import verify_against_net
        topology_errors = verify_against_net(net_path, cfg.TOPOLOGY_CATALOG_PATH)
        if topology_errors:
            raise RuntimeError("SUMO topology preflight failed: " + "; ".join(topology_errors))

        self.simulation_run_id = self.requested_simulation_run_id or str(uuid.uuid4())
        for snap in self.snapshots.values():
            snap.simulation_run_id = self.simulation_run_id

        reg = get_registry()
        allow_missing = os.getenv("ALLOW_MISSING_RUN_MANIFEST", "").lower() in (
            "1", "true", "yes",
        )
        topo_hash = None
        cat_path = cfg.GENERATED_ROOT / "network_topology_catalog.json"
        if self._v1_runtime_catalog_bytes is not None:
            topo_hash = json.loads(self._v1_runtime_catalog_bytes).get("topology_hash")
        elif cat_path.is_file():
            try:
                topo_hash = json.loads(cat_path.read_text(encoding="utf-8")).get("topology_hash")
            except Exception:
                topo_hash = None
        run_dir = cfg.ARTIFACTS_DIR / "runs" / self.simulation_run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        self.run_manifest_path = run_dir / "run_manifest.json"
        # Prepare and hash the exact SUMO route files before freezing run identity.
        from actuators.demand_inputs import runtime_route_files, route_generation_provenance
        from configuration.vehicle_behavior import behavior_config
        experiment = self.behavior_experiment
        behavior_profile = experiment.get("profile", behavior_config()["active_profile"])
        resolution = experiment.get("lateral_resolution", .4 if behavior_profile in ("lateral", "integrated") else None)
        mixed = None
        if os.environ.get("SUMO_LOS23_MIXED") == "1":
            if not self.analytics_measurements or (control_mode or self.control_mode) != "FIXED":
                raise ValueError("Mixed LOS capture requires FIXED and measurements")
            from de.los23.live import prepare, capture_options
            mixed = prepare(self.runtime, reg, run_dir, config_path, net_path, self.sumo_seed, cfg.SUMO_STEP_LENGTH)
        routes = runtime_route_files(config_path, run_dir, reg.boundary_sources(),
                                     behavior_profile=behavior_profile,
                                     behavior_overrides=experiment.get("overrides"),
                                     sublane=resolution != -1)
        route_provenance = route_generation_provenance(routes,
            demand_seed=self.runtime.demand.seed, stochastic=self.runtime.demand.stochastic)
        if not self.v1_observations_enabled and cat_path.is_file():
            dest_cat = run_dir / "network_topology_catalog.json"
            shutil.copy2(cat_path, dest_cat)
            try:
                copied = json.loads(dest_cat.read_text(encoding="utf-8"))
                copied_hash = copied.get("topology_hash")
                if topo_hash and copied_hash and topo_hash != copied_hash:
                    raise RuntimeError(
                        f"topology_hash mismatch: runtime={topo_hash} "
                        f"catalog={copied_hash}"
                    )
            except RuntimeError:
                raise
            except Exception as e:
                log.warning("Could not verify topology_hash after copy: %s", e)
        elif not self.v1_observations_enabled:
            log.warning("Topology catalog missing at %s — run package incomplete", cat_path)
        if self.v1_observations_enabled and self._v1_runtime_catalog_bytes:
            from observation.canonical_cycle import freeze_run_catalog

            # cfg mappings were derived from this in-memory catalog at import time.
            # Never re-read the mutable generated file to derive V1 topology.
            runtime_catalog = json.loads(self._v1_runtime_catalog_bytes)
            dest_cat = run_dir / "network_topology_catalog.json"
            self.v1_topology_context = freeze_run_catalog(
                self.simulation_run_id, runtime_catalog, dest_cat,
            )
            if self.v1_topology_context.archive_ready:
                archived_errors = verify_against_net(net_path, dest_cat)
                if archived_errors:
                    self.v1_topology_context = self.v1_topology_context.__class__(
                        self.v1_topology_context.simulation_run_id,
                        self.v1_topology_context.catalog_json,
                        self.v1_topology_context.topology_digest,
                        self.v1_topology_context.archive_path,
                        False,
                        "archived catalog/net mismatch: " + "; ".join(archived_errors),
                    )
            mappings_differ = dict(runtime_catalog.get("node_to_tls", {})) != cfg.NODE_TO_TLS or any(
                tuple(runtime_catalog.get("node_to_tls_groups", {}).get(n, ())) != cfg.tls_ids_for_node(n)
                for n in self._v1_participating_nodes
            ) or any(
                runtime_catalog.get("approach_edges", {}).get(cfg.NODE_TO_TLS[n], {})
                != cfg.APPROACH_EDGES.get(cfg.NODE_TO_TLS[n], {})
                or runtime_catalog.get("sensing_edges", {}).get(cfg.NODE_TO_TLS[n], {})
                != cfg.SENSING_EDGES.get(cfg.NODE_TO_TLS[n], {})
                for n in self._v1_participating_nodes
            ) or topo_hash != runtime_catalog.get("topology_hash")
            if mappings_differ and self.v1_topology_context is not None:
                self.v1_topology_context = self.v1_topology_context.__class__(
                    self.v1_topology_context.simulation_run_id,
                    self.v1_topology_context.catalog_json,
                    self.v1_topology_context.topology_digest,
                    self.v1_topology_context.archive_path,
                    False,
                    "runtime topology mappings differ from frozen catalog",
                )
            if self.v1_topology_context is not None and not self.v1_topology_context.archive_ready:
                log.error("V1 catalog not ready: %s", self.v1_topology_context.error)
        elif self.v1_observations_enabled:
            log.error("V1 catalog not ready: %s", self._v1_catalog_freeze_error)
        if self.v1_publishing and (
            self.v1_topology_context is None or not self.v1_topology_context.archive_ready
        ):
            reason = self.v1_topology_context.error if self.v1_topology_context else self._v1_catalog_freeze_error
            raise RuntimeError(f"V1 catalog archive is not ready: {reason}")
        if self.v1_publishing:
            runs_dir = cfg.ARTIFACTS_DIR / "runs"
            self.v1_run_registry = ActiveRunRegistry(runs_dir / "active_run.sqlite3")
            reconcile_before_activation(
                self.v1_run_registry,
                runs_dir,
                new_run_id=self.simulation_run_id,
                heartbeat_timeout_sec=cfg.RUN_HEARTBEAT_TIMEOUT_SEC,
            )
            self.runtime_owner = current_runtime_owner()
            self.runtime_owner_id = self.runtime_owner.owner_id
            self.v1_run_generation = self.v1_run_registry.next_generation()
        fixed_demo = self.analytics_measurements and (control_mode or self.control_mode) == "FIXED"
        self.run_manifest = build_and_write_manifest(
            registry=reg,
            artifacts_root=cfg.ARTIFACTS_DIR,
            simulation_run_id=self.simulation_run_id,
            scenario=self.runtime.state.demand_profile_id,
            sumo_seed=self.sumo_seed,
            python_random_seed=self.sumo_seed,
            allow_missing_manifest=allow_missing and not self.v1_publishing,
            network_hash_mismatch_mode=os.getenv("NETWORK_HASH_MODE", "compat"),
            demand_seed=self.demand_seed if self.demand_seed is not None else int(reg.insertion_policy().get("demand_seed", cfg.SIM_SEED)),
            control_mode=control_mode or self.control_mode,
            route_generation_metadata=route_provenance,
            topology_hash=topo_hash,
            topology_digest=(self.v1_topology_context.topology_digest
                             if self.v1_topology_context and self.v1_topology_context.archive_ready else None),
            participating_intersection_ids=(list(self._v1_participating_nodes)
                                            if self.v1_topology_context and self.v1_topology_context.archive_ready else None),
            run_generation=self.v1_run_generation,
            run_status="READY" if self.v1_publishing else None,
            measurement_metadata=({
                "measurement_profile": "tccs-source-v1",
                **({"fixed_cycle_sec": 60} if fixed_demo else {}),
                "transport": "OBSERVATION_V1_OUTBOX" if self.v1_publishing else "DEBUG_ONLY",
                "traffic_condition": self.runtime.demand._condition_name or (
                    "NORMAL" if self.runtime.state.demand_profile_id == "normal" else None),
                "supported_conditions": sorted(cfg.RESEARCH_TRAFFIC_CONDITIONS),
                "controller_identity": {"strategy": control_mode or self.control_mode, "git_commit_reference": "git_commit",
                                        "model_checkpoint": None, "controller_seed": None},
                "network_identity_reference": "assets.net_file.sha256",
                "demand_profile_identity": {"profile": "mixed" if mixed else self.runtime.state.demand_profile_id,
                                            **({"source_hash": mixed["source_hash"]} if mixed else {}),
                                            "config_hash": reg.config_hash},
                "vehicle_composition_identity": reg.export_effective_config().get("composition"),
                "simulation_step_length": self.behavior_experiment.get("step_length", cfg.SUMO_STEP_LENGTH),
                "observation_interval_sec": self._cache_interval_sec,
                "warmup_duration": cfg.WARMUP_SEC,
                "operational_window_origin": cfg.WARMUP_SEC,
                "analysis_profile": "short-progressive-v1",
                "evaluation_start": cfg.WARMUP_SEC, "evaluation_end": self.planned_cutoff,
                "planned_cutoff": self.planned_cutoff, "actual_cutoff_source": "analytics scenario_events.CUTOFF",
                "status": "MEASUREMENT_ONLY_NOT_EXPERIMENT_ACCEPTANCE",
            } if self.analytics_measurements else None),
        )
        if self.v1_publishing:
            read_verified_v1_manifest(
                run_dir / "run_manifest.json", run_id=self.simulation_run_id,
                topology_digest=self.v1_topology_context.topology_digest,
                participants=self._v1_participating_nodes,
                generation=self.v1_run_generation,
            )
        self.runtime.attach_run_dir(run_dir)
        log.info(
            "Run provenance: run_id=%s demand_profile=%s config_hash=%s schema=%s",
            self.simulation_run_id,
            self.runtime.state.demand_profile_id,
            reg.config_hash[:12],
            reg.schema_version,
        )

        sumo_cmd = [binary, "-c", config_path, "--start", "--seed", str(self.sumo_seed)]
        sumo_cmd.extend(["--route-files", routes])
        if behavior_profile != "legacy":
            sumo_cmd.extend(["--collision.check-junctions", "true"])
        if resolution is not None:
            sumo_cmd.extend(["--lateral-resolution", str(resolution)])
        if "step_length" in experiment:
            sumo_cmd.extend(["--step-length", str(experiment["step_length"])])
        self.runtime.demand._baseline_owned = True
        if not self.use_gui or os.getenv("SUMO_QUIT_ON_END", "").lower() in ("1", "true", "yes"):
            sumo_cmd.append("--quit-on-end")
        if os.getenv("SUMO_STEP_LENGTH") and "step_length" not in experiment:
            sumo_cmd.extend(["--step-length", str(cfg.SUMO_STEP_LENGTH)])

        if self.analytics_measurements:
            from observation.analytics_collector import MeasurementCollector
            self.analytics = MeasurementCollector(self.simulation_run_id, run_dir, net_path,
                                                  self.publish_nodes, self.trips, self.runtime,
                                                  outbox_mode=self.v1_publishing)
            sumo_cmd.extend(["--tripinfo-output", str(self.analytics.tripinfo_path),
                             "--tripinfo-output.write-unfinished", "true",
                             "--tripinfo-output.write-undeparted", "true"])

        if mixed:
            from de.los23.minutes import MinuteCapture
            folder = run_dir / "los23"
            shutil.copyfile(routes.split(",")[0], folder / "intersection.rou.xml")
            self.analytics.los23 = MinuteCapture(folder, cfg.SUMO_STEP_LENGTH)
            sumo_cmd.extend(capture_options(folder, config_path))
        self.research_sumo_command = list(sumo_cmd)
        log.info("Starting SUMO: %s", " ".join(sumo_cmd))
        try:
            traci.connect(sumo_cmd)
            self._traci = traci
            missing_tls = set(cfg.NODE_TO_TLS.values()) - set(traci.trafficlight.getIDList())
            if missing_tls:
                raise RuntimeError(f"Selected TLS missing from TraCI: {sorted(missing_tls)}")
            e1_ids = set(traci.inductionloop.getIDList())
            e2_ids = set(traci.lanearea.getIDList())
            missing_detectors = []
            for tls_id in cfg.NODE_TO_TLS.values():
                for direction, edge in cfg.APPROACH_EDGES[tls_id].items():
                    for i, _ in enumerate(cfg.edge_lane_ids(edge)):
                        if cfg.detector_id_e1(tls_id, direction, i) not in e1_ids:
                            missing_detectors.append(cfg.detector_id_e1(tls_id, direction, i))
                        if cfg.detector_id_e2(tls_id, direction, i) not in e2_ids:
                            missing_detectors.append(cfg.detector_id_e2(tls_id, direction, i))
                for edge in cfg.OUTGOING_EDGES[tls_id]:
                    for i, _ in enumerate(cfg.edge_lane_ids(edge)):
                        detector_id = cfg.detector_id_e2_out(tls_id, edge, i)
                        if detector_id not in e2_ids:
                            missing_detectors.append(detector_id)
            if missing_detectors:
                raise RuntimeError(f"Selected detectors missing from TraCI: {missing_detectors[:8]}")
            self.simulation_time_sec = float(traci.simulation.getTime())
            for signal in self.signals.values():
                signal.initialize(traci)
            self.runtime.on_start(traci)
            # Apply the requested policy only after TraCI and signals exist, but
            # before activating the run registry or publishing observations.
            self._started = True
            if control_mode is not None:
                self.set_control_mode(control_mode)
            if self.analytics is not None:
                from runtime.run_manifest import _sha256_file
                if fixed_demo:
                    from simulation.analytics_timing import configure_fixed_cycle
                    configure_fixed_cycle(traci.trafficlight, self.signals.values())
                self.analytics.start(traci, self.simulation_time_sec)
                self.analytics.accumulator.add("scenario_events", dict(kind="RUN_STARTED",
                    simulation_time=self.simulation_time_sec, simulation_step_length=traci.simulation.getDeltaT(),
                    sumo_command=list(sumo_cmd),
                    runtime_route_files=[dict(path=p, sha256=_sha256_file(Path(p))) for p in routes.split(",")]))
            if self.v1_publishing:
                self.v1_run_registry.activate(self.run_manifest, owner=self.runtime_owner)
                log.info(
                    "Runtime ownership established run=%s generation=%s owner=%s pid=%s started_at=%s",
                    self.simulation_run_id,
                    self.v1_run_generation,
                    self.runtime_owner.owner_id if self.runtime_owner else None,
                    self.runtime_owner.pid if self.runtime_owner else None,
                    self.runtime_owner.started_at if self.runtime_owner else None,
                )
                self.run_manifest["runStatus"] = "RUNNING"
                atomic_write_json(run_dir / "run_manifest.json", self.run_manifest)
                read_verified_v1_manifest(
                    run_dir / "run_manifest.json", run_id=self.simulation_run_id,
                    topology_digest=self.v1_topology_context.topology_digest,
                    participants=self._v1_participating_nodes,
                    generation=self.v1_run_generation,
                )
                self.heartbeat_worker = RunHeartbeatWorker(
                    self.v1_run_registry,
                    self.simulation_run_id,
                    runtime_owner_id=self.runtime_owner_id,
                    generation=self.v1_run_generation,
                    interval_sec=cfg.RUN_HEARTBEAT_INTERVAL_SEC,
                )
                self.heartbeat_worker.start()
                if cfg.RUN_RECONCILER_AUTOSTART:
                    try:
                        ensure_reconciler_started(
                            cfg.ARTIFACTS_DIR / "runs",
                            interval_sec=cfg.RUN_RECONCILE_INTERVAL_SEC,
                            heartbeat_timeout_sec=cfg.RUN_HEARTBEAT_TIMEOUT_SEC,
                        )
                    except Exception as rec_err:
                        log.warning("Could not start detached lifecycle reconciler: %s", rec_err)
        except Exception:
            self.stop_heartbeat()
            if self.v1_publishing and self.v1_run_registry:
                try:
                    selected = self.v1_run_registry.selected()
                    if selected and selected["run_id"] == self.simulation_run_id:
                        self.set_v1_run_status("INCOMPLETE", reason="SUMO startup failed")
                except Exception as status_error:
                    log.error("Could not record failed V1 startup: %s", status_error)
            try:
                traci.close()
            except Exception as close_error:
                log.warning("TraCI cleanup after start failure: %s", close_error)
            self._traci = None
            self._started = False
            self._runtime_state = SimulationRuntimeState.FAILED
            raise
        self._started = True
        self._runtime_state = SimulationRuntimeState.RUNNING
        # Live WebSocket stream (additive — does not affect Orion/demand/TLS control)
        try:
            from streaming.live_vehicle_stream import init_live_stream

            net_xml = Path(config_path).resolve().parent / "intersection.net.xml"
            if not net_xml.is_file():
                net_xml = cfg.SUMO_ASSET_ROOT / "intersection.net.xml"
            init_live_stream(
                net_xml=net_xml,
                signals=self.signals,
                publish_nodes=self.publish_nodes,
            )
        except Exception as e:
            log.warning("live stream init skipped: %s", e)
        log.info(
            "SUMO started. nodes=%s primary=%s/%s",
            self.publish_nodes, self.publish_node, self.tls_id,
        )

    def step(self) -> bool:
        """
        Locked tick lifecycle (Phase 2.0A):
          pre_step → simulationStep → post_step_observation
          → context_tick → update_caches → (publish external)
        """
        self._require_started()
        traci = self._traci
        phases: List[str] = []

        # --- pre_step ---
        phases.append("pre_step")
        handlers = {
            "force_phase": lambda node_id, phase: self.force_phase(node_id, phase),
            "set_green_duration": lambda node_id, seconds: self.set_green_duration(node_id, seconds),
            "set_scenario": lambda scenario, target_intersection=None, target_direction=None: self.set_scenario(
                scenario, target_intersection, target_direction, dashboard=True
            ),
            "set_demand_profile": lambda profile, target_intersection=None: self.set_demand_profile(
                profile, target_intersection=target_intersection
            ),
            "add_overlay": lambda **kw: self.add_overlay(**kw),
            "remove_overlay": lambda overlay_id: self.remove_overlay(overlay_id),
            "set_control_mode": lambda mode: self.set_control_mode(mode),
        }
        if self.command_registry is None:
            self.commands.drain(handlers)
        else:
            drain_with_tracking(self.commands, handlers, self.command_registry, self)
        # Actuators that schedule insertions / expire overlays before SUMO advances
        try:
            self.runtime.pre_step_actuators(traci, self.simulation_time_sec)
        except Exception as e:
            log.debug("pre_step_actuators: %s", e)

        self._sync_recovered_scenarios()

        # --- simulationStep ---
        if self.analytics is not None:
            self.analytics.observe_signals(traci, self.simulation_time_sec, "AFTER_PRE_STEP_COMMANDS")
        phases.append("simulationStep")
        try:
            traci.simulation_step()
            self._completed_simulation_steps += 1
            if self.analytics is not None:
                self.analytics.after_step(traci, float(traci.simulation.getTime()))
                capture = getattr(self.analytics, "los23", None)
                if capture is not None:
                    conditions = dict(self.runtime.state.per_node_scenarios)
                    for node, state in self.runtime._condition_states.items():
                        conditions[node] = ("normal" if state["phase"] == "RECOVERY"
                                            else state["condition"].lower())
                    capture.sample(self.analytics.time, self.analytics.states, self.analytics.routes,
                                   self.analytics.signals, conditions, self.control_mode,
                                   bool(self.analytics.teleporting),
                                   occupancy=traci.lane.getAllSubscriptionResults(),
                                   occupancy_key=self.analytics.tc.LAST_STEP_OCCUPANCY)
        except Exception:
            self._runtime_state = SimulationRuntimeState.FAILED
            raise
        for sig in self.signals.values():
            sig.tick_pending(traci)
            if sig.manual_mode:
                sig.apply_manual_hold(traci)
            else:
                sig.update_preemption(traci)
        tracker = getattr(self, "_command_tracker", None)
        if tracker is not None:
            tracker.tick(self)
        self.simulation_time_sec = float(traci.simulation.getTime())

        try:
            self.runtime.demand.research_on_step(traci)
            self.runtime.post_step_conditions(traci,self.simulation_time_sec)
        except Exception as e:
            log.warning("Demand research lifecycle collection failed: %s", e)

        # --- ADAPTIVE mode: DQN agents decide every decision_interval_sec ---
        if self.control_mode == "ADAPTIVE" and self._rl_controller is not None:
            self._rl_controller.maybe_tick(self)
        if self.analytics is not None:
            self.analytics.observe_signals(traci, self.simulation_time_sec, "AFTER_POST_STEP_CONTROLLERS")
            self.analytics.scenario_events(self.simulation_time_sec, self.control_mode)

        # --- live vehicle stream (throttled; never blocks TraCI on WS I/O) ---
        if cfg.LIVE_STREAM_ENABLED:
            try:
                from streaming.live_vehicle_stream import (
                    get_live_stream_hub,
                    get_vehicle_stream_collector,
                )

                collector = get_vehicle_stream_collector(
                    signals=self.signals,
                    publish_nodes=self.publish_nodes,
                )
                frame = collector.maybe_collect(traci, self.simulation_time_sec)
                if frame is not None:
                    frame['simulationRunId'] = self.simulation_run_id
                    get_live_stream_hub().publish(frame)
            except Exception as e:
                log.debug("live stream tick: %s", e)

        # --- post_step bookkeeping (every TraCI step) ---
        self.trips.on_step(traci, self.simulation_time_sec)
        self.trip_records = self.trips.records
        try:
            self._exited_total += int(traci.simulation.getArrivedNumber())
        except Exception:
            pass

        # Observation + context at OBSERVATION_INTERVAL (same-cycle, not prior-cycle lag).
        # TraCI step may be 0.01s; full snapshot every micro-step is not viable.
        do_observe = (
            self.simulation_time_sec - self._last_obs_sim_t >= self._cache_interval_sec
            or self._last_obs_sim_t < 0
        )
        if do_observe:
            if self.analytics is not None:
                self.analytics.sample_lanes(traci, self.simulation_time_sec)
                if not self.analytics.outbox_mode:
                    self.analytics.export()
            phases.append("post_step_observation")
            self._observation_seq += 1
            obs_seq = self._observation_seq
            fresh_snaps: Dict[str, dict] = {}
            v1_sources: Dict[str, dict] = {}
            for node_id in self.publish_nodes:
                try:
                    phys = self._build_physical_snapshot_dict(
                        node_id, capture_quality=self.v1_observations_enabled,
                    )
                    phys["observation_seq"] = obs_seq
                    phys["source_observation_seq"] = obs_seq
                    if self.v1_observations_enabled:
                        v1_sources[node_id] = phys
                        # V2 compatibility view receives its original numeric values.
                        phys = dict(phys)
                        phys.pop("_measurement_quality", None)
                    fresh_snaps[node_id] = phys
                except Exception as e:
                    log.debug("physical snapshot %s: %s", node_id, e)

            phases.append("context_tick")
            try:
                self.runtime.context_tick(
                    traci, self.simulation_time_sec, fresh_snaps, self.signals
                )
            except Exception as e:
                log.debug("context_tick: %s", e)

            phases.append("update_caches")
            for node_id, phys in fresh_snaps.items():
                merged = self._merge_context_into_snapshot(node_id, phys)
                merged["observation_seq"] = obs_seq
                merged["source_observation_seq"] = obs_seq
                merged["context_source_observation_seq"] = obs_seq
                # Optional RF anomaly annotate (no-op if model missing / disabled)
                try:
                    from ml.runtime import get_rolling_classifier

                    get_rolling_classifier().annotate_snapshot(node_id, merged)
                except Exception as e:
                    log.debug("traffic RF annotate %s: %s", node_id, e)
                self._snapshot_cache[node_id] = merged
            if self.v1_observations_enabled:
                from observation.canonical_cycle import generate_v1_cycle

                # Attach the same context and identity as V2, while retaining
                # quality metadata from the single physical TraCI collection.
                cycle_sources = {}
                for node_id, raw in v1_sources.items():
                    merged = self._snapshot_cache.get(node_id)
                    if merged is not None and merged.get("observation_seq") == obs_seq:
                        source = self._attach_publish_identity(node_id, merged)
                        source["_measurement_quality"] = raw["_measurement_quality"]
                        cycle_sources[node_id] = source
                self.last_v1_cycle = generate_v1_cycle(
                    context=self.v1_topology_context,
                    participating_nodes=self._v1_participating_nodes,
                    sources=cycle_sources,
                    simulation_time_seconds=self.simulation_time_sec,
                    simulation_step=self._completed_simulation_steps,
                    cycle_sequence=obs_seq,
                )
                if self.last_v1_cycle.success:
                    self._last_successful_v1_cycle = self.last_v1_cycle
                if not self.last_v1_cycle.success:
                    failure = (self.last_v1_cycle.failure_code, self.last_v1_cycle.failure_reason)
                    if failure != self._last_v1_failure_logged:
                        log.warning("V1 cycle %s failed: %s: %s", obs_seq, *failure)
                        self._last_v1_failure_logged = failure
                elif self._last_v1_failure_logged is not None:
                    log.info("V1 cycle %s recovered", obs_seq)
                    self._last_v1_failure_logged = None
            try:
                self._stats_cache = self._build_stats_now()
                self._stats_cache["last_tick_phases"] = list(phases)
                self._stats_cache["last_context_sim_t"] = self.runtime.state.last_context_sim_t
                self._stats_cache["observation_interval_sec"] = self._cache_interval_sec
                self._stats_cache["observation_seq"] = obs_seq
            except Exception as e:
                log.debug("stats cache: %s", e)
            self._last_cache_sim_t = self.simulation_time_sec
            self._last_obs_sim_t = self.simulation_time_sec
            self.runtime.state.last_tick_phases = list(phases)
        else:
            phases.append("skip_observation")

        # publish_tick is owned by traci_runner (interval Orion) — not here
        try:
            if traci.simulation.getMinExpectedNumber() <= 0 and self.simulation_time_sec >= cfg.SIM_END_SEC:
                return False
        except Exception:
            pass
        return True

    def stop(self) -> None:
        if self._traci is not None:
            self._runtime_state = SimulationRuntimeState.STOPPING
            analytics_error = None
            if self.analytics is not None:
                try:
                    self.analytics.finalize_before_close(self._traci,
                        float(self._traci.simulation.getTime()), self.control_mode)
                except Exception as exc:
                    analytics_error = exc
                    self.analytics.collection_errors.append(str(exc))
                    log.exception("Terminal measurement capture failed")
            try:
                self.runtime.clear_conditions(self._traci)
            except Exception as e:
                log.warning("Condition cleanup on stop failed: %s",e)
            try:
                run_dir = cfg.ARTIFACTS_DIR / "runs" / self.simulation_run_id
                atomic_write_json(run_dir / "demand_research_final.json", self.runtime.demand.research_snapshot())
            except Exception as e:
                log.warning("Cannot write final demand research snapshot: %s", e)
            try:
                self._traci.close()
                log.info("TraCI closed.")
            except Exception as e:
                log.warning("traci.close() error: %s", e)
                if self.analytics is not None:
                    self.analytics.collection_errors.append(str(e))
            finally:
                self._traci = None
                self._started = False
                self._runtime_state = SimulationRuntimeState.STOPPED
            if self.analytics is not None:
                self.analytics.reconcile_after_close()
            if analytics_error is not None:
                raise RuntimeError("Terminal measurements incomplete") from analytics_error

    def stop_heartbeat(self) -> None:
        worker = getattr(self, "heartbeat_worker", None)
        if worker is not None:
            try:
                worker.stop(timeout=2.0)
            except Exception as exc:
                log.warning("Heartbeat worker stop failed: %s", exc)
            finally:
                self.heartbeat_worker = None

    def set_v1_run_status(self, status: str, *, failed_cycle=None, reason: str | None = None) -> None:
        """Record the run outcome outside the observation-only Kafka topic."""
        if not self.v1_publishing or self.v1_run_registry is None:
            return
        self.stop_heartbeat()
        run_dir = cfg.ARTIFACTS_DIR / "runs" / self.simulation_run_id
        evidence = None
        if status == "INCOMPLETE":
            self.v1_failed_cycle_count += 1
            failure = {
                "simulationRunId": self.simulation_run_id,
                "cycleSequence": getattr(failed_cycle, "cycle_sequence", None),
                "failureCode": getattr(failed_cycle, "failure_code", None) or (
                    "PERSISTENCE_FAILURE" if failed_cycle is not None else "RUNTIME_FAILURE"
                ),
                "reason": reason or getattr(failed_cycle, "failure_reason", None),
                "failedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "failedCycleCount": self.v1_failed_cycle_count,
            }
            atomic_write_json(run_dir / "v1_failed_cycle.json", failure)
            evidence = failure
        elif reason:
            evidence = {"reason": reason}
        res = self.v1_run_registry.transition_status(
            self.simulation_run_id,
            status,
            runtime_owner_id=getattr(self, "runtime_owner_id", None),
            generation=getattr(self, "v1_run_generation", None),
            reason=reason,
            evidence=evidence,
        )
        if self.run_manifest is not None:
            self.run_manifest["runStatus"] = res.status
            self.run_manifest["failedCycleCount"] = self.v1_failed_cycle_count
            atomic_write_json(run_dir / "run_manifest.json", self.run_manifest)

    def _attach_publish_identity(self, node_id: str, snap: dict) -> dict:
        """Ensure Orion mapper always sees run/scenario identity (RT-DE Contract v1)."""
        out = dict(snap)
        out["simulation_run_id"] = self.simulation_run_id
        out["scenario"] = self.per_node_scenario.get(node_id) or self.current_scenario
        out["control_mode"] = self.control_mode
        if self.control_mode == "MANUAL":
            out["timing_mode"] = "MANUAL"
        elif self.control_mode == "PREEMPTION_ENABLED":
            out["timing_mode"] = "EMERGENCY_PRIORITY"
        elif self.control_mode == "ADAPTIVE":
            out["timing_mode"] = "ADAPTIVE"
        else:
            out["timing_mode"] = "FIXED_TIME"
        return out

    def get_snapshot(self, node_id: str = "A", *, fresh: bool = False) -> dict:
        """
        Return snapshot for node.

        fresh=False (default): prefer TraCI-thread cache (safe for Control API).
        fresh=True: rebuild now — call only from the simulation thread.
        """
        self._require_started()
        if node_id not in self.snapshots:
            raise KeyError(f"Node '{node_id}' not in publish_nodes {self.publish_nodes}")
        if not fresh:
            cached = self._snapshot_cache.get(node_id)
            if cached is not None:
                return self._attach_publish_identity(node_id, cached)
        return self._attach_publish_identity(node_id, self._build_snapshot_now(node_id))

    def get_snapshot_fresh(self, node_id: str = "A") -> dict:
        """Force rebuild from TraCI — call only from the simulation thread."""
        return self.get_snapshot(node_id, fresh=True)

    def _build_physical_snapshot_dict(self, node_id: str, *, capture_quality: bool = False) -> dict:
        """Post-step physical observation only (no context merge yet)."""
        snap = self.snapshots[node_id].build_snapshot(
            self._traci, self.signals[node_id], self.scenarios[node_id],
            **({"capture_quality": True} if capture_quality else {}),
        )
        snap["node_id"] = node_id
        return snap

    def _merge_context_into_snapshot(self, node_id: str, phys: dict) -> dict:
        """Additive Strategy C: attach local/network context onto physical snapshot dict."""
        snap = dict(phys)
        try:
            from runtime.layer_contracts import (
                CONTEXT_SCHEMA_VERSION,
                PHYSICAL_SNAPSHOT_SCHEMA_VERSION,
            )

            nstate = self.runtime.state.nodes.get(node_id)
            if nstate:
                snap["derived_traffic_state"] = nstate.aggregate_traffic_state
                snap["aggregate_traffic_state"] = nstate.aggregate_traffic_state
                snap["derived_aggregate_context"] = nstate.aggregate_traffic_state
                snap["derived_phenomena"] = nstate.derived_phenomena.to_dict()
                snap["operational_state"] = dict(nstate.operational_state)
                snap["probable_causes"] = list(nstate.probable_causes)
                snap["direction_contexts"] = {
                    k: v.traffic_state for k, v in nstate.directions.items()
                }
                snap["direction_states"] = {
                    k: {
                        "traffic_state": v.traffic_state,
                        "queue_length_m": v.queue_length_m,
                        "pcu": v.pcu,
                    }
                    for k, v in nstate.directions.items()
                }
            snap["physical_snapshot_schema_version"] = PHYSICAL_SNAPSHOT_SCHEMA_VERSION
            snap["context_schema_version"] = CONTEXT_SCHEMA_VERSION
            snap["link_states"] = {
                lid: st
                for lid, st in (self.runtime.state.link_states or {}).items()
                if st.get("upstream_node") == node_id or st.get("downstream_node") == node_id
            }
        except Exception as e:
            log.debug("merge context %s: %s", node_id, e)
        return snap

    def _build_snapshot_now(self, node_id: str) -> dict:
        phys = self._build_physical_snapshot_dict(node_id)
        # Preserve last observation_seq when rebuilding mid-cycle (do not invent a new cycle).
        phys["observation_seq"] = self._observation_seq
        phys["source_observation_seq"] = self._observation_seq
        snap = self._merge_context_into_snapshot(node_id, phys)
        snap["observation_seq"] = self._observation_seq
        snap["source_observation_seq"] = self._observation_seq
        snap["context_source_observation_seq"] = self._observation_seq
        self._snapshot_cache[node_id] = snap
        return dict(snap)

    def build_entity_mapping_input(self, node_id: str) -> dict:
        """Legacy-flat EntityMappingInput for Orion (dict form)."""
        from runtime.layer_contracts import (
            CONTEXT_SCHEMA_VERSION,
            PHYSICAL_SNAPSHOT_SCHEMA_VERSION,
        )

        snap = self.get_snapshot(node_id, fresh=False)
        return {
            "physical_snapshot": snap,
            "local_context": (self.runtime.state.nodes.get(node_id).to_dict()
                              if node_id in self.runtime.state.nodes else None),
            "network_context": {
                "probable_causes": snap.get("probable_causes") or [],
                "link_states": snap.get("link_states") or {},
                "network_summary": self.runtime.state.network_summary,
            },
            "provenance": {
                "simulation_run_id": self.simulation_run_id,
                "observation_seq": snap.get("observation_seq", self._observation_seq),
                "source_observation_seq": snap.get("source_observation_seq", self._observation_seq),
                "simulation_time_s": snap.get("simulation_time_sec"),
                "config_hash": get_registry().config_hash,
                "physical_snapshot_schema_version": PHYSICAL_SNAPSHOT_SCHEMA_VERSION,
                "context_schema_version": CONTEXT_SCHEMA_VERSION,
            },
        }

    def _refresh_caches(self) -> None:
        """Rebuild snapshot/stats caches on the TraCI thread."""
        for node_id in self.publish_nodes:
            try:
                self._build_snapshot_now(node_id)
            except Exception as e:
                log.debug("snapshot cache refresh %s: %s", node_id, e)
        try:
            self._stats_cache = self._build_stats_now()
        except Exception as e:
            log.debug("stats cache refresh: %s", e)

    def _invalidate_caches(self) -> None:
        self._snapshot_cache.clear()
        self._stats_cache = {}
        self._last_cache_sim_t = -1e9

    def request_publish_asap(self) -> None:
        """Ask traci_runner to emit a publish cycle on the next loop tick."""
        self._publish_asap = True

    def should_publish_asap(self) -> bool:
        return bool(self._publish_asap)

    def clear_publish_asap(self) -> None:
        self._publish_asap = False

    def force_phase(self, node_id: str, phase: str) -> None:
        self._require_started()
        self._assert_node(node_id)
        self.signals[node_id].force_phase(self._traci, phase)
        if self.control_mode == "MANUAL":
            self.signals[node_id].apply_manual_hold(self._traci)
        self._invalidate_caches()
        self.request_publish_asap()

    def set_green_duration(self, node_id: str, seconds: int) -> None:
        self._require_started()
        self._assert_node(node_id)
        self.signals[node_id].set_green_duration(self._traci, seconds)
        self._invalidate_caches()

    def set_scenario(
        self,
        scenario: str,
        target_intersection: Optional[str] = None,
        target_direction: Optional[str] = None,
        *, dashboard: bool = False,
    ) -> dict:
        """Apply canonical scenario at target_intersection only (physical-first)."""
        self._require_started()
        if not target_intersection:
            raise ValueError("target_intersection is required")
        node = target_intersection
        self._assert_node(node)
        condition = scenario.strip().upper()
        scenario = cfg.normalize_scenario_id(scenario)
        if scenario not in cfg.CANONICAL_SCENARIO_IDS:
            raise ValueError(f"Unknown scenario '{scenario}'")

        result = self.runtime.apply_node_scenario(
            self._traci, node, condition, self.simulation_time_sec, dashboard=dashboard
        )
        direction = cfg.incident_approach_direction(node) if scenario == "incident" else target_direction
        self.scenarios[node].set_scenario(self._traci, result['scenarioId'], direction)
        self.per_node_scenario[node] = result['scenarioId']
        self.current_scenario = self._scenario_summary()
        self._invalidate_caches()
        self.request_publish_asap()
        return result

    def _sync_recovered_scenarios(self):
        # Timed dashboard disturbances revert to normal demand when the overlay expires.
        for node, state in self.runtime._condition_states.items():
            if (state["phase"] != "RECOVERY" or not state.get("dashboard")
                    or self.per_node_scenario.get(node) == "normal"):
                continue
            self.scenarios[node].set_scenario(self._traci, "normal")
            self.per_node_scenario[node] = "normal"
            self.runtime.state.per_node_scenarios[node] = "normal"
            self.current_scenario = self._scenario_summary()
            self._invalidate_caches()
            self.request_publish_asap()

    def _scenario_summary(self) -> str:
        vals = set(self.per_node_scenario.values())
        if len(vals) == 1:
            return next(iter(vals))
        return "mixed"

    def set_demand_profile(
        self,
        profile: str,
        target_intersection: Optional[str] = None,
    ) -> dict:
        self._require_started()
        research_condition = profile.strip().upper()
        profile = cfg.normalize_demand_profile_id(profile)
        if profile not in cfg.DEMAND_PROFILE_IDS:
            raise ValueError(f"Unknown demand profile '{profile}'")
        node = None
        if target_intersection:
            node = target_intersection
            self._assert_node(node)
        # The legacy demand selector also changes public scenario metadata.
        # Clear its old physical condition first rather than retaining rain or
        # work-zone effects behind a new demand-only scenario label.
        targets=[node] if node else self.publish_nodes
        if profile=="peak" and any(n not in targets and s["disturbance"]!="NONE" and s["phase"]!="RECOVERY"
                for n,s in self.runtime._condition_states.items()):
            raise ValueError("combined peak+disturbance across target nodes is unsupported")
        from runtime.scenario_runtime import clear_node_scenario_effects
        for n in targets:clear_node_scenario_effects(self.runtime,self._traci,n)
        info = self.runtime.set_demand_profile(profile, target_intersection=node)
        # Public profile aliases/response metadata stay compatible. A network-wide
        # condition changes the internal traffic model, not the wire contract.
        if research_condition in ("NORMAL", "MORNING_PEAK", "EVENING_PEAK"):
            self.runtime.demand.set_traffic_condition(research_condition, target_node=node)
        self.current_scenario = profile
        if node:
            self.per_node_scenario[node] = profile
            if node in self.scenarios:
                self.scenarios[node].current_scenario = profile
        else:
            for n in self.publish_nodes:
                self.per_node_scenario[n] = profile
                if n in self.scenarios:
                    self.scenarios[n].current_scenario = profile
        try:
            self._traci.simulation.setScale(1.0)
        except Exception:
            pass
        self._invalidate_caches()
        self.request_publish_asap()
        return info

    def add_overlay(
        self,
        *,
        overlay_type: str,
        intersection_id: str,
        direction: Optional[str] = None,
        segment_role: Optional[str] = None,
        target_edge: Optional[str] = None,
        target_lanes: Optional[list] = None,
        duration_s: Optional[float] = None,
        overlay_id: Optional[str] = None,
    ) -> dict:
        self._require_started()
        self._assert_node(intersection_id)
        return self.runtime.add_overlay(
            self._traci,
            overlay_type=overlay_type,
            intersection_id=intersection_id,
            direction=direction,
            segment_role=segment_role,
            target_edge=target_edge,
            target_lanes=target_lanes,
            duration_s=duration_s,
            sim_t=self.simulation_time_sec,
            overlay_id=overlay_id,
        )

    def remove_overlay(self, overlay_id: str) -> bool:
        self._require_started()
        ok = self.runtime.remove_overlay(self._traci, overlay_id)
        self._invalidate_caches()
        return ok if ok else True  # idempotent success when overlay missing

    def set_control_mode(self, mode: str) -> None:
        """FIXED=auto cycle, MANUAL=officer hold, PREEMPTION_ENABLED=EV override,
        ADAPTIVE=cooperative DQN agents (AI_Control_Traffic_Light)."""
        if mode not in ("FIXED", "PREEMPTION_ENABLED", "MANUAL", "ADAPTIVE"):
            raise ValueError(
                "control_mode must be FIXED|PREEMPTION_ENABLED|MANUAL|ADAPTIVE"
            )
        self._require_started()

        if mode == "ADAPTIVE":
            controller = self._get_rl_controller()
            # Validate/load checkpoints before publishing an ADAPTIVE state.
            # An unavailable model must leave the current controller active.
            controller.enable(self)
            self.runtime.set_control_mode(mode)
            self.control_mode = mode
            self._invalidate_caches()
            self.request_publish_asap()
            return

        # Leaving ADAPTIVE: release the agent hold before applying the new mode.
        if self.control_mode == "ADAPTIVE" and self._rl_controller is not None:
            try:
                self._rl_controller.disable(self)
            except Exception as e:
                log.warning("RL controller disable failed: %s", e)

        self.runtime.set_control_mode(mode)
        self.control_mode = mode
        for sig in self.signals.values():
            if mode == "MANUAL":
                sig.set_manual_mode(self._traci, True)
            elif mode == "PREEMPTION_ENABLED":
                sig.set_manual_mode(self._traci, False)
                sig.preemption_enabled = True
            else:
                sig.set_manual_mode(self._traci, False)
                sig.preemption_enabled = False
                sig.preemption_active = False
        self._invalidate_caches()
        self.request_publish_asap()

    def _get_rl_controller(self):
        """Load the NumPy DQN controller only when ADAPTIVE is first enabled."""
        if self._rl_controller is None:
            import sys

            repo_root = str(Path(__file__).resolve().parents[2])
            if repo_root not in sys.path:
                sys.path.insert(0, repo_root)
            try:
                from AI_Control_Traffic_Light.runtime.multi_agent_controller import (
                    get_multi_agent_controller,
                )
                self._rl_controller = get_multi_agent_controller()
            except ImportError as e:
                raise RuntimeError(
                    "DQN controller unavailable — install AI module deps "
                    "(pip install -r AI_Control_Traffic_Light/requirements.txt): "
                    f"{e}"
                ) from e
        return self._rl_controller

    def get_network_state(self) -> dict:
        return self.runtime.network_state()

    def get_intersection_state(self, node_id: str) -> dict:
        self._assert_node(node_id)
        nodes = self.runtime.network_state().get("nodes") or {}
        return nodes.get(node_id) or {"intersection_id": node_id}

    def get_stats(self, *, fresh: bool = False) -> dict:
        self._require_started()
        if not fresh and self._stats_cache:
            return dict(self._stats_cache)
        if not fresh and not self._stats_cache:
            # API-safe stub when cache not yet warm (no TraCI from other threads)
            return {
                "total_active_vehicles": 0,
                "total_exited_network": self._exited_total,
                "last_spawn_count": self.last_spawn_count,
                "simulation_time_sec": self.simulation_time_sec,
                "per_node_scenario": dict(self.per_node_scenario),
                "scenario": self.current_scenario,
                "publish_node": self.publish_node,
                "publish_nodes": list(self.publish_nodes),
                "tls_id": self.tls_id,
                "version": cfg.VERSION,
                "cache_warm": False,
            }
        return self._build_stats_now()

    def _build_stats_now(self) -> dict:
        traci = self._traci
        try:
            active = len(traci.vehicle.getIDList())
        except Exception:
            active = 0
        waiting = self.trips.snapshot_waiting_stats(traci)
        net = self.runtime.network_state()
        out = {
            "total_active_vehicles": active,
            "total_exited_network": self._exited_total,
            "last_spawn_count": self.last_spawn_count,
            "simulation_time_sec": self.simulation_time_sec,
            "per_node_scenario": dict(self.per_node_scenario),
            "scenario": self.current_scenario,
            "demand_profile_id": net.get("demand_profile_id"),
            "control_mode": net.get("control_mode") or self.control_mode,
            "overlays": net.get("overlays") or [],
            "insertion_stats": net.get("insertion_stats") or {},
            "source_stats": net.get("source_stats") or {},
            "publish_node": self.publish_node,
            "publish_nodes": list(self.publish_nodes),
            "tls_id": self.tls_id,
            "version": cfg.VERSION,
            "simulation_run_id": self.simulation_run_id,
            "schema_version": cfg.MODEL_SCHEMA_VERSION,
            "pcu_profile_id": cfg.PCU_PROFILE_ID,
            "config_hash": cfg.CONFIG_HASH,
            **waiting,
        }
        if self.v1_observations_enabled:
            result = self.last_v1_cycle
            out["v1_observation"] = {
                "catalog_ready": bool(self.v1_topology_context and self.v1_topology_context.archive_ready),
                "cycle_sequence": result.cycle_sequence if result else None,
                "success": result.success if result else None,
                "failure_code": result.failure_code if result else None,
                "failure_reason": result.failure_reason if result else None,
                "observation_count": len(result.observations) if result else 0,
                "successful_cycle_count": self.v1_successful_cycle_count,
                "failed_cycle_count": self.v1_failed_cycle_count,
                "run_generation": self.v1_run_generation,
                "run_status": (self.run_manifest or {}).get("runStatus"),
            }
        self._stats_cache = out
        return dict(out)

    def count_total_vehicles(self) -> int:
        if not self._started:
            return 0
        return len(self._traci.vehicle.getIDList())

    def count_exited_network(self) -> int:
        return self._exited_total

    @property
    def intersections(self) -> dict:
        backend = self

        class _PhaseProxy:
            def __init__(self, node: str):
                self._node = node

            def force_phase(self, phase: str) -> None:
                backend.force_phase(self._node, phase)

            def set_green_duration(self, seconds: int) -> None:
                backend.set_green_duration(self._node, seconds)

        class _Ix:
            def __init__(self, node: str):
                self.phase_controller = _PhaseProxy(node)

        return {n: _Ix(n) for n in self.publish_nodes}

    def _require_started(self) -> None:
        if not self._started or self._traci is None:
            raise RuntimeError("SumoBackend is not started. Call start() first.")

    def _assert_node(self, node_id: str) -> None:
        if node_id not in self.publish_nodes:
            raise KeyError(
                f"Node {node_id} not controlled; publish_nodes={self.publish_nodes}"
            )
