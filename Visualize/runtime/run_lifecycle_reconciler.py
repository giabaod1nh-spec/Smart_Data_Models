"""Out-of-process lifecycle reconciler for orphaned V1 simulation runs."""
from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Optional

_VIS_ROOT = Path(__file__).resolve().parents[1]
if str(_VIS_ROOT) not in sys.path:
    sys.path.insert(0, str(_VIS_ROOT))

from runtime.active_run_registry import (
    ActiveRunRegistry,
    InvalidLifecycleTransitionError,
    RuntimeOwnershipError,
    parse_iso_utc,
)
from runtime.run_manifest import sync_manifest_status

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ProcessProbeResult:
    liveness: str  # ALIVE | TERMINATED | UNCERTAIN
    reason: str
    observed_pid: Optional[int] = None
    observed_create_time: Optional[str] = None


@dataclass(frozen=True)
class ReconcileOutcome:
    run_id: str
    generation: int
    action: str
    status: str
    runtime_liveness: str
    manifest_repaired: bool = False
    reason: Optional[str] = None


def _utc_iso(ts: Optional[float] = None) -> str:
    if ts is None:
        return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    return datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _any_live_traci_runner() -> tuple[bool, Optional[str]]:
    """Conservatively check if any app.traci_runner process is currently alive."""
    try:
        import psutil

        for proc in psutil.process_iter(["pid", "cmdline"]):
            try:
                cmd = " ".join(proc.info.get("cmdline") or [])
                if "traci_runner" in cmd:
                    return True, None
            except (psutil.NoSuchProcess, psutil.ZombieProcess):
                continue
            except psutil.AccessDenied:
                return True, "PROCESS_ENUM_ACCESS_DENIED"
        return False, None
    except Exception as exc:
        return True, f"PROCESS_ENUM_FAILED:{exc}"


def probe_owner_process(
    pid: Optional[int],
    expected_started_at: Optional[str],
    *,
    is_legacy_unowned: bool = False,
    legacy_superseded: bool = False,
    legacy_age_sec: Optional[float] = None,
    heartbeat_timeout_sec: float = 30.0,
) -> ProcessProbeResult:
    """Classify local process ownership, guarding against PID reuse."""
    if is_legacy_unowned or pid is None or not expected_started_at:
        if legacy_superseded:
            return ProcessProbeResult("TERMINATED", "LEGACY_SUPERSEDED")
        live_runner, enum_err = _any_live_traci_runner()
        if enum_err is not None:
            return ProcessProbeResult("UNCERTAIN", enum_err)
        if not live_runner and (legacy_age_sec is None or legacy_age_sec > heartbeat_timeout_sec):
            return ProcessProbeResult("TERMINATED", "LEGACY_RUNTIME_LOST")
        return ProcessProbeResult("UNCERTAIN", "LEGACY_OWNERSHIP_UNVERIFIED")

    try:
        import psutil
    except ImportError as exc:
        return ProcessProbeResult("UNCERTAIN", f"PSUTIL_UNAVAILABLE:{exc}", observed_pid=int(pid))

    expected_dt = parse_iso_utc(expected_started_at)
    if expected_dt is None:
        return ProcessProbeResult("UNCERTAIN", "INVALID_RUNTIME_STARTED_AT", observed_pid=int(pid))

    try:
        proc = psutil.Process(int(pid))
        status = proc.status()
        if status == psutil.STATUS_ZOMBIE:
            return ProcessProbeResult("TERMINATED", "PROCESS_ZOMBIE", observed_pid=int(pid))
        if not proc.is_running():
            return ProcessProbeResult("TERMINATED", "PROCESS_NOT_RUNNING", observed_pid=int(pid))
        actual_create_ts = float(proc.create_time())
        actual_iso = _utc_iso(actual_create_ts)
        if abs(actual_create_ts - expected_dt.timestamp()) > 2.0:
            return ProcessProbeResult(
                "TERMINATED",
                "PID_REUSED",
                observed_pid=int(pid),
                observed_create_time=actual_iso,
            )
        return ProcessProbeResult(
            "ALIVE",
            "OWNER_PROCESS_ALIVE",
            observed_pid=int(pid),
            observed_create_time=actual_iso,
        )
    except psutil.NoSuchProcess:
        return ProcessProbeResult("TERMINATED", "PROCESS_NOT_FOUND", observed_pid=int(pid))
    except psutil.ZombieProcess:
        return ProcessProbeResult("TERMINATED", "PROCESS_ZOMBIE", observed_pid=int(pid))
    except psutil.AccessDenied:
        return ProcessProbeResult("UNCERTAIN", "PROCESS_ACCESS_DENIED", observed_pid=int(pid))
    except Exception as exc:
        return ProcessProbeResult("UNCERTAIN", f"PROCESS_PROBE_ERROR:{exc}", observed_pid=int(pid))


def classify_runtime_liveness(
    row: dict[str, Any],
    *,
    now: Optional[datetime] = None,
    heartbeat_timeout_sec: float = 30.0,
) -> tuple[str, Optional[float], bool]:
    """Classify runtime liveness from heartbeat metadata without probing OS."""
    status = row.get("status")
    if status == "COMPLETE":
        return "COMPLETED", None, False
    if status == "STOPPED":
        return "STOPPED", None, False
    if status == "INCOMPLETE":
        return "TERMINATED", None, False
    ref_dt = parse_iso_utc(row.get("heartbeat_at")) or parse_iso_utc(row.get("activated_at"))
    if ref_dt is None:
        return "UNCERTAIN", None, True
    now_dt = now or datetime.now(timezone.utc)
    age = max(0.0, (now_dt - ref_dt).total_seconds())
    if age > heartbeat_timeout_sec:
        return "UNCERTAIN", age, True
    return "ALIVE", age, False


def _repair_manifest_for_row(runs_dir: Path, row: dict[str, Any]) -> bool:
    manifest_path = Path(runs_dir) / str(row["run_id"]) / "run_manifest.json"
    if not manifest_path.is_file():
        return False
    try:
        repaired = sync_manifest_status(
            manifest_path,
            expected_run_id=str(row["run_id"]),
            expected_generation=int(row["generation"]),
            expected_identity=str(row["manifest_identity"]),
            status=str(row["status"]),
            terminated_at=row.get("terminated_at"),
            termination_reason=row.get("termination_reason"),
        )
        if repaired:
            log.info(
                "Registry/manifest mismatch repaired run=%s generation=%s status=%s",
                row["run_id"],
                row["generation"],
                row["status"],
            )
        return repaired
    except Exception as exc:
        log.warning(
            "Manifest status repair failed run=%s generation=%s: %s",
            row["run_id"],
            row["generation"],
            exc,
        )
        return False


def reconcile_once(
    registry: ActiveRunRegistry,
    runs_dir: Path,
    *,
    heartbeat_timeout_sec: float = 30.0,
    now: Optional[datetime] = None,
    verified_synced_cache: Optional[set[tuple[str, str]]] = None,
    probe_fn=probe_owner_process,
) -> list[ReconcileOutcome]:
    """Inspect active/terminal runs, reconcile confirmed orphans, and repair manifests."""
    runs_dir = Path(runs_dir)
    now_dt = now or datetime.now(timezone.utc)
    selected = registry.selected()
    selected_gen = int(selected["generation"]) if selected else None
    all_runs = registry.list_runs(limit=200)
    outcomes: list[ReconcileOutcome] = []

    for row in reversed(all_runs):  # oldest to newest
        run_id = str(row["run_id"])
        gen = int(row["generation"])
        status = str(row["status"])

        if status != "RUNNING":
            cache_key = (run_id, status)
            if verified_synced_cache is not None and cache_key in verified_synced_cache:
                continue
            repaired = _repair_manifest_for_row(runs_dir, row)
            if verified_synced_cache is not None:
                manifest_path = runs_dir / run_id / "run_manifest.json"
                if manifest_path.is_file():
                    verified_synced_cache.add(cache_key)
            if repaired:
                liveness, _, _ = classify_runtime_liveness(row, now=now_dt, heartbeat_timeout_sec=heartbeat_timeout_sec)
                outcomes.append(ReconcileOutcome(run_id, gen, "MANIFEST_REPAIRED", status, liveness, manifest_repaired=True))
            continue

        hb_ref = parse_iso_utc(row.get("heartbeat_at")) or parse_iso_utc(row.get("activated_at"))
        hb_age = max(0.0, (now_dt - hb_ref).total_seconds()) if hb_ref else None
        hb_expired = hb_age is None or hb_age > heartbeat_timeout_sec
        is_legacy = row.get("runtime_owner_id") is None or row.get("runtime_pid") is None or not row.get("runtime_started_at")
        legacy_superseded = is_legacy and selected_gen is not None and gen < selected_gen

        probe = probe_fn(
            row.get("runtime_pid"),
            row.get("runtime_started_at"),
            is_legacy_unowned=is_legacy,
            legacy_superseded=legacy_superseded,
            legacy_age_sec=hb_age,
            heartbeat_timeout_sec=heartbeat_timeout_sec,
        )

        if probe.liveness == "ALIVE":
            if hb_expired:
                log.warning(
                    "Heartbeat expiration detected while owner remains alive run=%s generation=%s pid=%s age=%.1fs timeout=%.1fs",
                    run_id,
                    gen,
                    row.get("runtime_pid"),
                    hb_age or -1.0,
                    heartbeat_timeout_sec,
                )
                outcomes.append(ReconcileOutcome(run_id, gen, "REPORT_DEGRADED", "RUNNING", "DEGRADED", reason=probe.reason))
            else:
                outcomes.append(ReconcileOutcome(run_id, gen, "PRESERVE_RUNNING", "RUNNING", "ALIVE", reason=probe.reason))
            continue

        if probe.liveness == "UNCERTAIN":
            if hb_expired:
                log.warning(
                    "Heartbeat expired and ownership uncertain run=%s generation=%s pid=%s reason=%s",
                    run_id,
                    gen,
                    row.get("runtime_pid"),
                    probe.reason,
                )
            outcomes.append(ReconcileOutcome(run_id, gen, "REPORT_UNCERTAIN", "RUNNING", "UNCERTAIN", reason=probe.reason))
            continue

        # probe.liveness == "TERMINATED" -> confirmed orphan!
        log.warning(
            "Owner termination confirmed run=%s generation=%s pid=%s owner=%s probe_reason=%s",
            run_id,
            gen,
            row.get("runtime_pid"),
            row.get("runtime_owner_id"),
            probe.reason,
        )
        now_iso = _utc_iso(now_dt.timestamp())
        evidence = {
            "kind": "ORPHAN_RECONCILIATION",
            "reconciled_at": now_iso,
            "runtime_owner_id": row.get("runtime_owner_id"),
            "runtime_pid": row.get("runtime_pid"),
            "runtime_started_at": row.get("runtime_started_at"),
            "last_heartbeat_at": row.get("heartbeat_at"),
            "heartbeat_age_sec": round(hb_age, 3) if hb_age is not None else None,
            "heartbeat_timeout_sec": heartbeat_timeout_sec,
            "probe_reason": probe.reason,
            "observed_create_time": probe.observed_create_time,
        }
        try:
            res = registry.transition_status(
                run_id,
                "INCOMPLETE",
                generation=gen,
                reason="RUNTIME_LOST",
                evidence=evidence,
                allow_reconciler_override=True,
            )
        except InvalidLifecycleTransitionError as exc:
            log.info("Lifecycle transition rejected (already terminal) run=%s generation=%s: %s", run_id, gen, exc)
            latest_row = registry.get_run(run_id)
            if latest_row:
                repaired = _repair_manifest_for_row(runs_dir, latest_row)
                outcomes.append(ReconcileOutcome(run_id, gen, "ALREADY_TERMINAL", latest_row["status"], "TERMINATED", manifest_repaired=repaired))
            continue

        updated_row = registry.get_run(run_id) or dict(row, status="INCOMPLETE", terminated_at=res.terminated_at, termination_reason=res.termination_reason)
        repaired = _repair_manifest_for_row(runs_dir, updated_row)
        if res.changed:
            log.info(
                "Orphaned run reconciled run=%s generation=%s status=INCOMPLETE reason=%s manifest_repaired=%s",
                run_id,
                gen,
                res.termination_reason,
                repaired,
            )
        outcomes.append(
            ReconcileOutcome(
                run_id,
                gen,
                "RECONCILED_ORPHAN" if res.changed else "ALREADY_INCOMPLETE",
                "INCOMPLETE",
                "TERMINATED",
                manifest_repaired=repaired,
                reason=probe.reason,
            )
        )

    return outcomes


def reconcile_before_activation(
    registry: ActiveRunRegistry,
    runs_dir: Path,
    *,
    new_run_id: str,
    heartbeat_timeout_sec: float = 30.0,
    probe_fn=probe_owner_process,
) -> list[ReconcileOutcome]:
    """Reconcile orphaned RUNNING rows and block conflicting live ownership before activation."""
    runs_dir = Path(runs_dir)
    now_dt = datetime.now(timezone.utc)
    running = registry.list_running()
    outcomes: list[ReconcileOutcome] = []

    for row in running:
        run_id = str(row["run_id"])
        gen = int(row["generation"])
        if run_id == new_run_id:
            continue
        hb_ref = parse_iso_utc(row.get("heartbeat_at")) or parse_iso_utc(row.get("activated_at"))
        hb_age = max(0.0, (now_dt - hb_ref).total_seconds()) if hb_ref else None
        is_legacy = row.get("runtime_owner_id") is None or row.get("runtime_pid") is None or not row.get("runtime_started_at")
        probe = probe_fn(
            row.get("runtime_pid"),
            row.get("runtime_started_at"),
            is_legacy_unowned=is_legacy,
            legacy_superseded=is_legacy,
            legacy_age_sec=hb_age,
            heartbeat_timeout_sec=heartbeat_timeout_sec,
        )
        if probe.liveness == "ALIVE":
            raise RuntimeOwnershipError(
                f"conflicting live simulation run {run_id} (generation={gen}, pid={row.get('runtime_pid')}) is still RUNNING"
            )
        if probe.liveness == "UNCERTAIN":
            raise RuntimeOwnershipError(
                f"cannot verify termination of prior RUNNING run {run_id} (generation={gen}): {probe.reason}"
            )
        now_iso = _utc_iso(now_dt.timestamp())
        evidence = {
            "kind": "STARTUP_PRE_ACTIVATION_RECONCILIATION",
            "reconciled_at": now_iso,
            "superseded_by_run_id": new_run_id,
            "runtime_owner_id": row.get("runtime_owner_id"),
            "runtime_pid": row.get("runtime_pid"),
            "runtime_started_at": row.get("runtime_started_at"),
            "last_heartbeat_at": row.get("heartbeat_at"),
            "probe_reason": probe.reason,
        }
        try:
            res = registry.transition_status(
                run_id,
                "INCOMPLETE",
                generation=gen,
                reason="RUNTIME_LOST",
                evidence=evidence,
                allow_reconciler_override=True,
            )
        except InvalidLifecycleTransitionError:
            latest_row = registry.get_run(run_id)
            if latest_row:
                repaired = _repair_manifest_for_row(runs_dir, latest_row)
                outcomes.append(ReconcileOutcome(run_id, gen, "ALREADY_TERMINAL", latest_row["status"], "TERMINATED", manifest_repaired=repaired))
            continue
        updated_row = registry.get_run(run_id) or dict(row, status="INCOMPLETE", terminated_at=res.terminated_at, termination_reason=res.termination_reason)
        repaired = _repair_manifest_for_row(runs_dir, updated_row)
        log.info(
            "Reconciled prior orphaned run before activation run=%s generation=%s -> INCOMPLETE manifest_repaired=%s",
            run_id,
            gen,
            repaired,
        )
        outcomes.append(ReconcileOutcome(run_id, gen, "RECONCILED_BEFORE_ACTIVATION", "INCOMPLETE", "TERMINATED", manifest_repaired=repaired, reason=probe.reason))

    return outcomes


class ReconcilerFileLock:
    """Kernel-released single-instance lock for the host reconciler daemon."""

    def __init__(self, lock_path: Path) -> None:
        self.path = Path(lock_path)
        self.handle = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a+b")
        try:
            if sys.platform == "win32":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        try:
            handle.seek(0)
            handle.truncate()
            handle.write(f"{os.getpid()}\n".encode("ascii"))
            handle.flush()
        except OSError:
            pass
        self.handle = handle
        return True

    def release(self) -> None:
        if self.handle is not None:
            try:
                if sys.platform == "win32":
                    import msvcrt

                    self.handle.seek(0)
                    msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            try:
                self.handle.close()
            finally:
                self.handle = None


def is_reconciler_running(runs_dir: Path) -> bool:
    lock = ReconcilerFileLock(Path(runs_dir) / "reconciler.lock")
    if lock.acquire():
        lock.release()
        return False
    return True


def ensure_reconciler_started(
    runs_dir: Path,
    *,
    interval_sec: float = 10.0,
    heartbeat_timeout_sec: float = 30.0,
) -> bool:
    """Ensure a detached singleton reconciler process is running outside this process."""
    runs_dir = Path(runs_dir)
    if is_reconciler_running(runs_dir):
        return False
    runs_dir.mkdir(parents=True, exist_ok=True)
    log_path = runs_dir / "reconciler.log"
    cmd = [
        sys.executable,
        "-m",
        "runtime.run_lifecycle_reconciler",
        "--watch",
        "--runs-dir",
        str(runs_dir),
        "--interval",
        str(interval_sec),
        "--heartbeat-timeout",
        str(heartbeat_timeout_sec),
    ]
    kwargs: dict[str, Any] = {
        "cwd": str(_VIS_ROOT),
        "stdin": subprocess.DEVNULL,
        "close_fds": True,
    }
    if sys.platform == "win32":
        DETACHED_PROCESS = 0x00000008
        CREATE_NEW_PROCESS_GROUP = 0x00000200
        kwargs["creationflags"] = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    with log_path.open("a", encoding="utf-8") as out:
        kwargs["stdout"] = out
        kwargs["stderr"] = out
        proc = subprocess.Popen(cmd, **kwargs)
    log.info("Detached run lifecycle reconciler started pid=%s runs_dir=%s", proc.pid, runs_dir)
    return True


def watch_loop(
    runs_dir: Path,
    *,
    interval_sec: float = 10.0,
    heartbeat_timeout_sec: float = 30.0,
    stop_event: Optional[threading.Event] = None,
) -> int:
    runs_dir = Path(runs_dir)
    lock = ReconcilerFileLock(runs_dir / "reconciler.lock")
    if not lock.acquire():
        log.info("Another run lifecycle reconciler instance already holds %s; exiting.", lock.path)
        return 0
    stop = stop_event or threading.Event()
    verified_cache: set[tuple[str, str]] = set()
    db_path = runs_dir / "active_run.sqlite3"
    try:
        log.info(
            "Run lifecycle reconciler watching runs_dir=%s interval=%.2fs timeout=%.2fs",
            runs_dir,
            interval_sec,
            heartbeat_timeout_sec,
        )
        while not stop.is_set():
            try:
                if db_path.is_file():
                    registry = ActiveRunRegistry(db_path)
                    reconcile_once(
                        registry,
                        runs_dir,
                        heartbeat_timeout_sec=heartbeat_timeout_sec,
                        verified_synced_cache=verified_cache,
                    )
            except Exception as exc:
                log.warning("Lifecycle reconciliation pass error: %s", exc)
            if stop.wait(interval_sec):
                break
    finally:
        lock.release()
        log.info("Run lifecycle reconciler stopped.")
    return 0


def _configure_logging(runs_dir: Path, watch: bool) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if watch:
        runs_dir.mkdir(parents=True, exist_ok=True)
        handlers = [
            RotatingFileHandler(
                runs_dir / "reconciler.log",
                maxBytes=2 * 1024 * 1024,
                backupCount=3,
                encoding="utf-8",
            )
        ]
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
    )


def main() -> int:
    import configuration.config as cfg

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs-dir", type=Path, default=cfg.ARTIFACTS_DIR / "runs")
    parser.add_argument("--interval", type=float, default=cfg.RUN_RECONCILE_INTERVAL_SEC)
    parser.add_argument("--heartbeat-timeout", type=float, default=cfg.RUN_HEARTBEAT_TIMEOUT_SEC)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="Run a single reconciliation pass and exit")
    mode.add_argument("--watch", action="store_true", help="Continuously watch and reconcile orphaned runs")
    args = parser.parse_args()

    _configure_logging(args.runs_dir, args.watch)
    db_path = args.runs_dir / "active_run.sqlite3"
    if not args.watch:
        if not db_path.is_file():
            print(json.dumps({"status": "NO_REGISTRY", "outcomes": []}))
            return 0
        registry = ActiveRunRegistry(db_path)
        outcomes = reconcile_once(
            registry,
            args.runs_dir,
            heartbeat_timeout_sec=args.heartbeat_timeout,
        )
        print(json.dumps({"status": "OK", "outcomes": [o.__dict__ for o in outcomes]}, indent=2))
        return 0

    stop = threading.Event()

    def _on_sig(_signum, _frame):
        stop.set()

    signal.signal(signal.SIGINT, _on_sig)
    signal.signal(signal.SIGTERM, _on_sig)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, _on_sig)
    return watch_loop(
        args.runs_dir,
        interval_sec=args.interval,
        heartbeat_timeout_sec=args.heartbeat_timeout,
        stop_event=stop,
    )


if __name__ == "__main__":
    raise SystemExit(main())
