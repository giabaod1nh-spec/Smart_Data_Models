"""
control_api.py — FastAPI Control API for SumoBackend (ADR-005).

Mutating endpoints enqueue commands; TraCI thread drains via SumoBackend.step().
Scenario apply waits for TraCI drain (wait=True) so HTTP returns only after apply.

Live vehicle stream: GET /live/health, GET /live/network, WS /live/ws
(read-only; TraCI publishes frames via LiveStreamHub — never blocked by clients).
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Dict, List, Optional
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

import configuration.config as cfg
from control.auth import require_internal_token
from control.command_intake import CommandIntakeError, accept_command
from control.command_registry import CommandRegistry
from control.models import ControlCommandEnvelope, ControlCommandStatus
from runtime.command_queue import QueueFullError

# Wall-clock wait for TraCI thread to drain a command (slow realtime sims need headroom).
_TRACI_WAIT_TIMEOUT_SEC = float(os.getenv("CONTROL_TRACI_WAIT_TIMEOUT_SEC", "15"))

log = logging.getLogger(__name__)

app = FastAPI(title="Visualize SUMO Control API", version=cfg.VERSION)
command_registry = CommandRegistry()
# NOTE: Origins are intentionally restricted to local development frontends;
# configure allow_origins appropriately before production deployment.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost",
        "http://127.0.0.1",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

engine = None  # SumoBackend instance set by traci_runner
publish_stats_provider = None  # optional callable → dict (async publisher metrics)
kafka_stats_provider = None  # optional callable → dict (Kafka ACK / outbox)


class ScenarioRequest(BaseModel):
    scenario: str
    target_intersection: Optional[str] = None
    target_direction: Optional[str] = None
    node_overrides: Optional[Dict[str, str]] = None


class PhaseRequest(BaseModel):
    intersection_id: str
    phase: str


class GreenDurationRequest(BaseModel):
    intersection_id: str
    seconds: int = Field(..., ge=10, le=120)


class DemandProfileRequest(BaseModel):
    profile: str
    target_intersection: Optional[str] = None


class OverlayRequest(BaseModel):
    overlay_type: str
    intersection_id: str
    direction: Optional[str] = None
    segment_role: Optional[str] = None
    target_edge: Optional[str] = None
    target_lanes: Optional[List[str]] = None
    duration_s: Optional[float] = None
    overlay_id: Optional[str] = None


class ControlModeRequest(BaseModel):
    mode: str = Field(..., pattern="^(FIXED|PREEMPTION_ENABLED|MANUAL|ADAPTIVE)$")


class OrionPublishRequest(BaseModel):
    enabled: bool


def _require_engine():
    if engine is None:
        raise HTTPException(503, "engine not started")
    return engine


@app.post("/commands", status_code=202, dependencies=[Depends(require_internal_token)])
def post_command(envelope: ControlCommandEnvelope, response: Response) -> ControlCommandStatus:
    eng = _require_engine()
    try:
        status = accept_command(
            engine=eng,
            registry=command_registry,
            command_queue=eng.commands,
            envelope=envelope,
        )
    except CommandIntakeError as e:
        raise HTTPException(
            status_code=e.http_status,
            detail={"code": e.code, "message": e.message},
        ) from e
    response.headers["Location"] = f"/commands/{envelope.commandId}"
    return status


@app.get("/commands/{command_id}", dependencies=[Depends(require_internal_token)])
def get_command(command_id: UUID) -> ControlCommandStatus:
    status = command_registry.get(command_id)
    if status is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "COMMAND_NOT_FOUND", "message": "command not found"},
        )
    return status


@app.get("/health")
def health():
    eng = engine
    insertion_stats = None
    source_stats = None
    run_lifecycle = None
    if eng and hasattr(eng, "runtime") and eng.runtime is not None:
        insertion_stats = dict(getattr(eng.runtime.state, "insertion_stats", {}) or {})
        source_stats = dict(getattr(eng.runtime.state, "source_stats", {}) or {})
    if eng and getattr(eng, "v1_run_registry", None) is not None and getattr(eng, "simulation_run_id", None):
        try:
            from runtime.run_lifecycle_reconciler import classify_runtime_liveness

            row = eng.v1_run_registry.get_run(eng.simulation_run_id)
            if row is not None:
                liveness, _, _ = classify_runtime_liveness(row, heartbeat_timeout_sec=cfg.RUN_HEARTBEAT_TIMEOUT_SEC)
                run_lifecycle = {
                    "runId": row["run_id"],
                    "runGeneration": row["generation"],
                    "status": row["status"],
                    "runtimeLiveness": liveness,
                    "lastHeartbeatAt": row.get("heartbeat_at"),
                    "terminatedAt": row.get("terminated_at"),
                    "terminationReason": row.get("termination_reason"),
                }
        except Exception as exc:
            log.debug("run_lifecycle health read skipped: %s", exc)
    return {
        "status": "ok" if eng and eng._started else "starting",
        "scenario": eng.current_scenario if eng else None,
        "demand_profile_id": (
            eng.runtime.state.demand_profile_id if eng and hasattr(eng, "runtime") else None
        ),
        "control_mode": eng.control_mode if eng else None,
        "version": cfg.VERSION,
        "publish_nodes": eng.publish_nodes if eng else cfg.PUBLISH_NODES,
        "simulation_run_id": getattr(eng, "simulation_run_id", None) if eng else None,
        "architecture_profile": str(os.getenv("ARCHITECTURE_PROFILE", "none")),
        "insertion_stats": insertion_stats,
        "source_stats": source_stats,
        "run_lifecycle": run_lifecycle,
    }


@app.get("/publish-stats")
def publish_stats():
    """Read-only async publisher metrics snapshot (empty when sync or unavailable)."""
    from integration.orion.publish_gate import is_orion_publish_enabled

    base = {
        "orion_publish_enabled": is_orion_publish_enabled(),
    }
    if publish_stats_provider is None:
        out = {"async_publish": False, "available": False, **base}
    else:
        try:
            out = {**publish_stats_provider(), **base}
        except Exception as e:
            raise HTTPException(500, f"publish stats unavailable: {e}") from e
    if kafka_stats_provider is not None:
        try:
            out["kafka"] = kafka_stats_provider()
        except Exception as e:
            out["kafka"] = {"available": False, "error": str(e)}
    return out


@app.get("/control/orion-publish")
def get_orion_publish():
    """Current runtime direct-Orion publish gate (K-4.5 rehearsal)."""
    from integration.orion.publish_gate import is_orion_publish_enabled

    return {"enabled": is_orion_publish_enabled()}


@app.post("/control/orion-publish")
def set_orion_publish(req: OrionPublishRequest):
    """Toggle direct Orion publish without restarting SUMO/TraCI."""
    profile = str(os.getenv("ARCHITECTURE_PROFILE", "none") or "none").strip().lower()
    if profile == "k5-cutover":
        raise HTTPException(
            status_code=403,
            detail="profile=k5-cutover: ORION_PUBLISH_ENABLED must be false",
        )
    from integration.orion.publish_gate import set_orion_publish_enabled

    enabled = set_orion_publish_enabled(req.enabled)
    return {"enabled": enabled, "queued": False}


@app.get("/scenario")
def get_scenario():
    eng = _require_engine()
    available = [{"id": s, "description": s} for s in cfg.DASHBOARD_SCENARIOS]
    net = eng.get_network_state() if eng._started else {}
    return {
        "current": eng.current_scenario,
        "demand_profile_id": net.get("demand_profile_id"),
        "control_mode": net.get("control_mode"),
        "overlays": net.get("overlays") or [],
        "available": available,
        "demand_targets": sorted(eng.runtime.demand.demand_targets()),
        "intersections": list(cfg.NODE_TO_TLS.keys()),
        "directions": cfg.DIRECTIONS,
        "per_node": eng.per_node_scenario,
    }


def _enqueue_wait(eng, name: str, **kwargs: Any) -> Any:
    """Enqueue a command and block until the TraCI thread has executed it."""
    try:
        return eng.commands.enqueue(
            name,
            wait=True,
            timeout=_TRACI_WAIT_TIMEOUT_SEC,
            **kwargs,
        )
    except QueueFullError as e:
        raise HTTPException(503, str(e)) from e
    except TimeoutError as e:
        raise HTTPException(
            504,
            f"Timed out waiting for TraCI to apply '{name}' "
            f"(>{_TRACI_WAIT_TIMEOUT_SEC:.0f}s). Is the simulation still stepping?",
        ) from e


@app.post("/scenario")
def set_scenario(req: ScenarioRequest):
    eng = _require_engine()
    if not cfg.is_known_scenario_id(req.scenario):
        raise HTTPException(400, f"Unknown scenario '{req.scenario}'")
    if not req.target_intersection:
        raise HTTPException(400, "target_intersection is required")
    scenario = cfg.normalize_scenario_id(req.scenario)
    if scenario not in cfg.CANONICAL_SCENARIO_IDS:
        raise HTTPException(400, f"Unknown scenario '{req.scenario}'")
    if req.target_intersection not in eng.publish_nodes:
        raise HTTPException(400, f"Unknown intersection '{req.target_intersection}'")
    try:
        result = _enqueue_wait(
            eng,
            "set_scenario",
            scenario=req.scenario,
            target_intersection=req.target_intersection,
            target_direction=req.target_direction,
        )
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except RuntimeError as e:
        raise HTTPException(502, str(e)) from e
    if req.node_overrides:
        for node_id, sc in req.node_overrides.items():
            if node_id not in eng.publish_nodes:
                raise HTTPException(400, f"Unknown intersection '{node_id}'")
            if not cfg.is_known_scenario_id(sc):
                raise HTTPException(400, f"Unknown scenario '{sc}'")
            _enqueue_wait(
                eng,
                "set_scenario",
                scenario=sc,
                target_intersection=node_id,
                target_direction=None,
            )
    return {
        "queued": False,
        "applied": True,
        "current": cfg.reported_scenario_id(req.scenario),
        "result": result if isinstance(result, dict) else {"scenarioId": cfg.reported_scenario_id(req.scenario)},
    }


@app.post("/demand-profile")
def set_demand_profile(req: DemandProfileRequest):
    eng = _require_engine()
    profile = cfg.normalize_demand_profile_id(req.profile)
    try:
        from configuration.model_params import get_registry

        get_registry().demand_profile(profile)
    except Exception as e:
        raise HTTPException(400, str(e)) from e
    target = req.target_intersection
    if target and target not in eng.publish_nodes:
        raise HTTPException(400, f"Unknown intersection '{target}'")
    eng.commands.enqueue(
        "set_demand_profile",
        profile=req.profile,
        target_intersection=target,
    )
    return {
        "queued": True,
        "profile": profile,
        "target_intersection": target,
        "scope": target or "network",
    }


@app.post("/overlays")
def add_overlay(req: OverlayRequest):
    eng = _require_engine()
    if req.intersection_id not in eng.publish_nodes:
        raise HTTPException(400, f"Unknown intersection '{req.intersection_id}'")
    eng.commands.enqueue(
        "add_overlay",
        overlay_type=req.overlay_type,
        intersection_id=req.intersection_id,
        direction=req.direction,
        segment_role=req.segment_role,
        target_edge=req.target_edge,
        target_lanes=req.target_lanes,
        duration_s=req.duration_s,
        overlay_id=req.overlay_id,
    )
    return {"queued": True, "overlay_type": req.overlay_type}


@app.delete("/overlays/{overlay_id}")
def delete_overlay(overlay_id: str):
    eng = _require_engine()
    eng.commands.enqueue("remove_overlay", overlay_id=overlay_id)
    return {"queued": True, "overlay_id": overlay_id}


@app.get("/overlays")
def list_overlays():
    eng = _require_engine()
    return {"overlays": eng.get_network_state().get("overlays") or []}


@app.get("/network-state")
def network_state():
    eng = _require_engine()
    return eng.get_network_state()


@app.get("/intersections/{intersection_id}/state")
def intersection_state(intersection_id: str):
    eng = _require_engine()
    if intersection_id not in eng.publish_nodes:
        raise HTTPException(404, f"Unknown intersection '{intersection_id}'")
    return eng.get_intersection_state(intersection_id)


@app.get("/links/{link_id}/state")
def link_state(link_id: str):
    eng = _require_engine()
    net = eng.get_network_state()
    causes = []
    for node in (net.get("nodes") or {}).values():
        for c in node.get("probable_causes") or []:
            if c.get("link") == link_id:
                causes.append(c)
    return {"link_id": link_id, "probable_causes": causes}


@app.post("/control-mode")
def set_control_mode(req: ControlModeRequest):
    eng = _require_engine()
    try:
        _enqueue_wait(eng, "set_control_mode", mode=req.mode)
    except FileNotFoundError as e:
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except RuntimeError as e:
        # e.g. ADAPTIVE requested but DQN controller deps missing
        raise HTTPException(502, str(e)) from e
    return {"queued": False, "applied": True, "mode": req.mode}


def _standby_agents_from_engine(eng) -> tuple[list[dict], dict]:
    """Read current FIXED-mode snapshots for standby display without loading RL."""
    if eng is None or not getattr(eng, "_started", False):
        return [], {}
    display_map = {"A": "Node1", "B": "Node6", "C": "Node7", "D": "Node4", "M": "Node3"}
    agents: list[dict] = []
    for nid in getattr(eng, "publish_nodes", []):
        snap = eng.get_snapshot(nid) if hasattr(eng, "get_snapshot") else None
        if not snap:
            continue
        dirs = snap.get("directions") or {}
        total_q = sum(float((dd or {}).get("queue_length_vehicles") or 0) for dd in dirs.values())
        total_w = sum(float((dd or {}).get("waiting_vehicle_count") or 0) for dd in dirs.values())
        total_pcu = sum(float((dd or {}).get("stopped_pcu", (dd or {}).get("queue_length_vehicles", 0)) or 0) for dd in dirs.values())
        speeds = [float((dd or {}).get("average_speed_kmh") or 0) for dd in dirs.values() if float((dd or {}).get("vehicle_count") or 0) > 0]
        densities = [float((dd or {}).get("estimated_density_veh_per_km") or 0) for dd in dirs.values()]
        avg_speed = round(sum(speeds) / len(speeds), 1) if speeds else 50.0
        avg_density = round(sum(densities) / len(densities), 1) if densities else 0.0
        phase_duration = float(snap.get("phase_duration") or 42.0)
        phase_remaining = float(snap.get("phase_remaining") or 0.0)
        phase_elapsed = round(max(0.0, phase_duration - phase_remaining), 1)
        agents.append({
            "id": nid,
            "display_id": display_map.get(nid, nid),
            "node_label": f"{display_map.get(nid, nid)} ({nid})",
            "phase": snap.get("phase"),
            "phase_elapsed": phase_elapsed,
            "min_green_sec": 10.0,
            "max_green_sec": max(phase_duration, 60.0),
            "action": None,
            "queue": round(total_q, 1),
            "stopped_pcu": round(total_pcu, 1),
            "waiting": round(total_w, 1),
            "average_speed_kmh": avg_speed,
            "density_pcu_per_km": avg_density,
            "spillback_detected": bool(snap.get("spillback_detected")),
            "decision_reason": "Đang chạy lịch đèn cố định (FIXED). Bật chế độ thích ứng để FedDQN điều khiển.",
            "decision_forced": True,
            "directions": {
                d: {
                    "stopped_pcu": round(float((dd or {}).get("stopped_pcu", (dd or {}).get("queue_length_vehicles", 0)) or 0), 1),
                    "waiting": int(float((dd or {}).get("waiting_vehicle_count") or 0)),
                    "density_pcu_per_km": round(float((dd or {}).get("estimated_density_veh_per_km") or 0), 1),
                    "speed_kmh": round(float((dd or {}).get("average_speed_kmh") or 0), 1),
                }
                for d, dd in dirs.items()
            },
        })
    if not agents:
        return [], {}
    count = len(agents)
    metrics = {
        "averageQueue": round(sum(a["queue"] for a in agents) / count, 2),
        "averageStoppedPcu": round(sum(a["stopped_pcu"] for a in agents) / count, 2),
        "averageWaitingVehicles": round(sum(a["waiting"] for a in agents) / count, 2),
        "averageSpeedKmh": round(sum(a["average_speed_kmh"] for a in agents) / count, 1),
        "averageDensityPcuPerKm": round(sum(a["density_pcu_per_km"] for a in agents) / count, 1),
    }
    return agents, metrics


@app.get("/rl/status")
def rl_status():
    """FedDQN agent status (ADAPTIVE mode) and standby snapshots when FIXED."""
    eng = engine
    mode = eng.control_mode if eng else None
    ctrl = getattr(eng, "_rl_controller", None) if eng else None
    if ctrl is None or not ctrl.enabled:
        standby_agents, standby_metrics = _standby_agents_from_engine(eng)
        history = ctrl.get_decision_history() if ctrl is not None and hasattr(ctrl, "get_decision_history") else []
        return {
            "enabled": False,
            "mode": mode,
            "agents": standby_agents,
            "globalMetrics": standby_metrics,
            "history": history,
        }
    return {
        "enabled": ctrl.enabled,
        "mode": mode,
        "agents": ctrl.get_agent_status(),
        "globalMetrics": ctrl.get_global_metrics(),
        "history": ctrl.get_decision_history() if hasattr(ctrl, "get_decision_history") else [],
    }


@app.post("/phase")
def set_phase(req: PhaseRequest):
    eng = _require_engine()
    if req.phase not in cfg.PHASE_SEQUENCE:
        raise HTTPException(400, f"Unknown phase '{req.phase}'")
    if req.intersection_id not in eng.publish_nodes:
        raise HTTPException(400, f"Unknown intersection '{req.intersection_id}'")
    eng.commands.enqueue("force_phase", node_id=req.intersection_id, phase=req.phase)
    return {"queued": True, "intersection_id": req.intersection_id, "phase": req.phase}


@app.post("/green-duration")
def set_green_duration(req: GreenDurationRequest):
    eng = _require_engine()
    if req.intersection_id not in eng.publish_nodes:
        raise HTTPException(400, f"Unknown intersection '{req.intersection_id}'")
    eng.commands.enqueue(
        "set_green_duration", node_id=req.intersection_id, seconds=req.seconds
    )
    return {
        "queued": True,
        "intersection_id": req.intersection_id,
        "green_duration_seconds": req.seconds,
    }


@app.get("/snapshot/{intersection_id}")
def get_snapshot(intersection_id: str):
    eng = _require_engine()
    if intersection_id not in eng.publish_nodes:
        raise HTTPException(404, f"Unknown intersection '{intersection_id}'")
    try:
        return eng.get_snapshot(intersection_id)
    except Exception as e:
        raise HTTPException(500, str(e)) from e


@app.get("/trip-records")
def get_trip_records(limit: int = 50):
    eng = _require_engine()
    return {"records": eng.trip_records[-limit:]}


@app.get("/stats")
def get_stats():
    eng = _require_engine()
    return eng.get_stats()


# ── Live vehicle WebSocket stream ─────────────────────────────────────────────

@app.get("/live/health")
def live_health():
    """Health for live TraCI vehicle stream (does not require engine for disabled state)."""
    from streaming.live_vehicle_stream import get_live_stream_hub

    hub = get_live_stream_hub()
    body = hub.health()
    body["engineRunning"] = engine is not None and getattr(engine, "_started", False)
    body["hz"] = cfg.LIVE_STREAM_HZ
    return body


@app.get("/live/network")
def live_network():
    """Static SUMO network geometry for canvas mapping (cartesian bounds, no fake lat/lon)."""
    from streaming.live_vehicle_stream import get_live_stream_hub

    hub = get_live_stream_hub()
    geom = hub.get_network_geometry()
    if geom is None:
        raise HTTPException(503, "Network geometry not loaded (start TraCI first)")
    return geom


@app.websocket("/live/ws")
async def ws_live(websocket: WebSocket):
    """
    Push latest vehicle frames to the browser.

    TraCI publishes into LiveStreamHub on its own thread; this handler only polls
    the latest frame. Disconnects are swallowed so SUMO keeps running.
    """
    from streaming.live_vehicle_stream import get_live_stream_hub

    hub = get_live_stream_hub()
    if not hub.enabled and not cfg.LIVE_STREAM_ENABLED:
        await websocket.close(code=1013)
        return

    await websocket.accept()
    hub.client_connected()
    last_seq = -1
    # Poll slightly faster than stream Hz so clients see frames promptly
    poll_s = max(0.03, 0.5 / max(1.0, cfg.LIVE_STREAM_HZ))
    try:
        # Send geometry once so FE can draw roads without a separate race
        geom = hub.get_network_geometry()
        if geom is not None:
            try:
                await websocket.send_json({"type": "network", "network": geom})
            except Exception:
                pass

        while True:
            frame = hub.get_latest()
            if frame is not None:
                seq = int(frame.get("seq") or 0)
                if seq != last_seq:
                    last_seq = seq
                    payload = dict(frame)
                    payload["type"] = "frame"
                    try:
                        await websocket.send_json(payload)
                    except Exception:
                        break
            try:
                await asyncio.wait_for(websocket.receive_text(), timeout=poll_s)
            except asyncio.TimeoutError:
                continue
            except WebSocketDisconnect:
                break
            except Exception:
                # Client sent binary/close/etc. — keep streaming until socket dies
                continue
    except WebSocketDisconnect:
        pass
    except Exception as e:
        log.debug("live/ws ended: %s", e)
    finally:
        try:
            hub.client_disconnected()
        except Exception:
            pass
        try:
            await websocket.close()
        except Exception:
            pass


# Back-compat alias for earlier plan path
@app.websocket("/ws/live")
async def ws_live_alias(websocket: WebSocket):
    await ws_live(websocket)
