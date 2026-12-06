"""Runtime lifecycle regressions promoted from Visualize/tests/test_run_lifecycle_recovery.py.

The separate Gold/Silver end-to-end acceptance test remains outside this suite.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

VIS = Path(__file__).resolve().parents[1] / "Visualize"
REPO = VIS.parent
for p in (str(VIS), str(REPO)):
    if p not in sys.path:
        sys.path.insert(0, p)

from de.silver.archive_resolver import manifest_identity as silver_manifest_identity
from runtime.active_run_registry import (
    ActiveRunRegistry,
    InvalidLifecycleTransitionError,
    RuntimeOwner,
    RuntimeOwnershipError,
    manifest_identity,
)
from runtime.run_manifest import atomic_write_json, sync_manifest_status


def _make_manifest(run_id: str, generation: int, status: str = "READY") -> dict:
    return {
        "simulationRunId": run_id,
        "topologyDigest": "v1:sha256:" + "a" * 64,
        "participatingIntersectionIds": ["A", "B", "C", "D", "M"],
        "runGeneration": generation,
        "runStatus": status,
        "failedCycleCount": 0,
    }


def test_additive_sqlite_migration_preserves_historical_runs(tmp_path):
    db_path = tmp_path / "active_run.sqlite3"
    m1 = _make_manifest("legacy-run-1", 1, "COMPLETE")
    id1 = manifest_identity(m1)
    with sqlite3.connect(db_path) as db:
        db.executescript("""
            CREATE TABLE runs (
                generation INTEGER PRIMARY KEY,
                run_id TEXT NOT NULL UNIQUE,
                manifest_identity TEXT NOT NULL,
                status TEXT NOT NULL,
                activated_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE live_selection (
                singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                generation INTEGER NOT NULL REFERENCES runs(generation)
            );
        """)
        db.execute(
            "INSERT INTO runs VALUES (1, 'legacy-run-1', ?, 'COMPLETE', '2026-01-01T00:00:00Z', '2026-01-01T01:00:00Z')",
            (id1,),
        )
        db.execute("INSERT INTO live_selection VALUES (1, 1)")

    # Idempotent migration on open + reopen
    reg = ActiveRunRegistry(db_path)
    reg2 = ActiveRunRegistry(db_path)
    row = reg2.get_run("legacy-run-1")
    assert row is not None
    assert row["status"] == "COMPLETE"
    assert row["manifest_identity"] == id1
    assert row["runtime_owner_id"] is None
    assert row["heartbeat_at"] is None
    assert reg2.next_generation() == 2


def test_immutable_manifest_identity_ignores_lifecycle_fields():
    base = _make_manifest("run-1", 1, "READY")
    base_id = manifest_identity(base)
    mutated = dict(
        base,
        runStatus="INCOMPLETE",
        failedCycleCount=3,
    )
    assert manifest_identity(mutated) == base_id
    assert silver_manifest_identity(mutated) == base_id


def test_lifecycle_transitions_and_idempotency(tmp_path):
    reg = ActiveRunRegistry(tmp_path / "active_run.sqlite3")
    owner = RuntimeOwner(owner_id="owner-1", pid=12345, started_at="2026-12-02T10:00:00Z")
    m1 = _make_manifest("run-1", 1, "RUNNING")
    reg.activate(m1, owner=owner)

    # Normal transition RUNNING -> COMPLETE
    res1 = reg.transition_status("run-1", "COMPLETE", runtime_owner_id="owner-1", generation=1)
    assert res1.changed is True
    assert res1.status == "COMPLETE"
    assert res1.termination_reason == "NATURAL_COMPLETION"
    assert res1.terminated_at is not None

    # Idempotent repeat of same terminal state preserves original timestamp/reason
    res2 = reg.transition_status("run-1", "COMPLETE", runtime_owner_id="owner-1", generation=1, reason="OTHER")
    assert res2.changed is False
    assert res2.terminated_at == res1.terminated_at
    assert res2.termination_reason == "NATURAL_COMPLETION"

    # Overwriting terminal state with a different state is rejected
    for other in ("STOPPED", "INCOMPLETE"):
        with pytest.raises(InvalidLifecycleTransitionError):
            reg.transition_status("run-1", other, runtime_owner_id="owner-1")

    # Test STOPPED and INCOMPLETE cannot be overwritten either
    reg.activate(_make_manifest("run-2", 2, "RUNNING"), owner=owner)
    reg.transition_status("run-2", "STOPPED", runtime_owner_id="owner-1")
    with pytest.raises(InvalidLifecycleTransitionError):
        reg.transition_status("run-2", "COMPLETE", runtime_owner_id="owner-1")

    reg.activate(_make_manifest("run-3", 3, "RUNNING"), owner=owner)
    reg.transition_status("run-3", "INCOMPLETE", runtime_owner_id="owner-1", reason="RUNTIME_FAILURE")
    with pytest.raises(InvalidLifecycleTransitionError):
        reg.transition_status("run-3", "COMPLETE", runtime_owner_id="owner-1")
    with pytest.raises(InvalidLifecycleTransitionError):
        reg.transition_status("run-3", "STOPPED", runtime_owner_id="owner-1")


def test_runtime_ownership_and_heartbeat_fencing(tmp_path):
    reg = ActiveRunRegistry(tmp_path / "active_run.sqlite3")
    owner1 = RuntimeOwner(owner_id="owner-1", pid=1111, started_at="2026-12-02T10:00:00Z")
    m1 = _make_manifest("run-1", 1, "RUNNING")
    reg.activate(m1, owner=owner1)

    # Valid owner heartbeat succeeds
    assert reg.heartbeat("run-1", runtime_owner_id="owner-1", generation=1, heartbeat_at="2026-12-02T10:00:05Z") is True
    assert reg.get_run("run-1")["heartbeat_at"] == "2026-12-02T10:00:05Z"

    # Stale/wrong owner heartbeat rejected
    assert reg.heartbeat("run-1", runtime_owner_id="owner-stale", generation=1) is False
    assert reg.heartbeat("run-1", runtime_owner_id="owner-1", generation=99) is False

    # Stale owner cannot publish or transition status
    with pytest.raises(RuntimeOwnershipError):
        reg.assert_publishable(m1, runtime_owner_id="owner-stale")
    with pytest.raises(RuntimeOwnershipError):
        reg.transition_status("run-1", "COMPLETE", runtime_owner_id="owner-stale")

    # After terminal transition, heartbeat is rejected and cannot resurrect/overwrite
    reg.transition_status("run-1", "STOPPED", runtime_owner_id="owner-1")
    assert reg.heartbeat("run-1", runtime_owner_id="owner-1", generation=1, heartbeat_at="2026-12-02T10:00:10Z") is False
    assert reg.get_run("run-1")["heartbeat_at"] == "2026-12-02T10:00:05Z"
    with pytest.raises(ValueError, match="STOPPED"):
        reg.assert_publishable(m1, runtime_owner_id="owner-1")


def test_admin_repair_is_explicit_and_auditable(tmp_path):
    reg = ActiveRunRegistry(tmp_path / "active_run.sqlite3")
    owner = RuntimeOwner(owner_id="owner-1", pid=1111, started_at="2026-12-02T10:00:00Z")
    reg.activate(_make_manifest("run-1", 1, "RUNNING"), owner=owner)
    reg.transition_status("run-1", "STOPPED", runtime_owner_id="owner-1")

    with pytest.raises(ValueError, match="REPAIR-LIFECYCLE"):
        reg.admin_repair_status("run-1", "INCOMPLETE", confirm="wrong", reason="fix")

    res = reg.admin_repair_status("run-1", "INCOMPLETE", confirm="REPAIR-LIFECYCLE", reason="manual recovery", actor="ops")
    assert res.changed is True
    row = reg.get_run("run-1")
    assert row["status"] == "INCOMPLETE"
    evidence = json.loads(row["termination_evidence_json"])
    assert evidence["kind"] == "ADMIN_REPAIR"
    assert evidence["previous_status"] == "STOPPED"
    assert evidence["actor"] == "ops"


def test_sync_manifest_status_preserves_identity(tmp_path):
    m = _make_manifest("run-1", 1, "RUNNING")
    expected_id = manifest_identity(m)
    mpath = tmp_path / "run_manifest.json"
    atomic_write_json(mpath, m)
    changed = sync_manifest_status(
        mpath,
        expected_run_id="run-1",
        expected_generation=1,
        expected_identity=expected_id,
        status="INCOMPLETE",
        terminated_at="2026-12-02T10:05:00Z",
        termination_reason="RUNTIME_LOST",
    )
    assert changed is True
    reloaded = json.loads(mpath.read_text(encoding="utf-8"))
    assert reloaded["runStatus"] == "INCOMPLETE"
    assert "terminationReason" not in reloaded
    assert "terminatedAt" not in reloaded
    assert manifest_identity(reloaded) == expected_id
    # Idempotent second call returns False
    assert sync_manifest_status(
        mpath,
        expected_run_id="run-1",
        expected_generation=1,
        expected_identity=expected_id,
        status="INCOMPLETE",
        terminated_at="2026-12-02T10:05:00Z",
        termination_reason="RUNTIME_LOST",
    ) is False


def test_heartbeat_worker_updates_and_stops_on_terminal_transition(tmp_path):
    import time
    from runtime.run_heartbeat import RunHeartbeatWorker

    reg = ActiveRunRegistry(tmp_path / "active_run.sqlite3")
    owner = RuntimeOwner(owner_id="owner-hb", pid=2222, started_at="2026-12-02T10:00:00Z")
    reg.activate(_make_manifest("run-hb", 1, "RUNNING"), owner=owner, heartbeat_at="2026-12-02T10:00:00Z")

    worker = RunHeartbeatWorker(reg, "run-hb", runtime_owner_id="owner-hb", generation=1, interval_sec=0.05)
    worker.start()
    try:
        deadline = time.monotonic() + 2.0
        while worker.beat_count < 2 and time.monotonic() < deadline:
            time.sleep(0.03)
        assert worker.beat_count >= 2
        row = reg.get_run("run-hb")
        assert row["heartbeat_at"] != "2026-12-02T10:00:00Z"

        # Transition run to STOPPED; worker must stop updating and exit cleanly
        reg.transition_status("run-hb", "STOPPED", runtime_owner_id="owner-hb", generation=1)
        hb_after_stop = reg.get_run("run-hb")["heartbeat_at"]
        deadline = time.monotonic() + 1.0
        while worker.alive and time.monotonic() < deadline:
            time.sleep(0.03)
        assert not worker.alive
        assert worker.ownership_lost is True
        assert reg.get_run("run-hb")["heartbeat_at"] == hb_after_stop
    finally:
        worker.stop()


def test_reconciler_classification_and_pid_reuse_protection(tmp_path):
    from datetime import datetime, timezone
    from runtime.run_lifecycle_reconciler import (
        ProcessProbeResult,
        probe_owner_process,
        reconcile_before_activation,
        reconcile_once,
    )

    runs_dir = tmp_path / "runs"
    reg = ActiveRunRegistry(runs_dir / "active_run.sqlite3")

    def _setup_run(run_id: str, gen: int, owner: RuntimeOwner | None, hb: str | None) -> Path:
        m = _make_manifest(run_id, gen, "RUNNING")
        mpath = runs_dir / run_id / "run_manifest.json"
        atomic_write_json(mpath, m)
        reg.activate(m, owner=owner, heartbeat_at=hb)
        return mpath

    # 1. Alive owner with expired heartbeat -> REPORT_DEGRADED, preserve RUNNING
    _setup_run(
        "run-degraded",
        1,
        RuntimeOwner("o1", 1001, "2026-12-02T10:00:00Z"),
        "2026-12-02T10:00:00Z",
    )
    now = datetime(2026, 12, 2, 10, 5, 0, tzinfo=timezone.utc)
    outcomes = reconcile_once(
        reg,
        runs_dir,
        heartbeat_timeout_sec=30.0,
        now=now,
        probe_fn=lambda *a, **kw: ProcessProbeResult("ALIVE", "OWNER_PROCESS_ALIVE"),
    )
    assert any(o.run_id == "run-degraded" and o.action == "REPORT_DEGRADED" and o.status == "RUNNING" for o in outcomes)
    assert reg.get_run("run-degraded")["status"] == "RUNNING"

    # 2. Uncertain owner -> REPORT_UNCERTAIN, preserve RUNNING
    outcomes = reconcile_once(
        reg,
        runs_dir,
        heartbeat_timeout_sec=30.0,
        now=now,
        probe_fn=lambda *a, **kw: ProcessProbeResult("UNCERTAIN", "PROCESS_ACCESS_DENIED"),
    )
    assert any(o.run_id == "run-degraded" and o.action == "REPORT_UNCERTAIN" and o.status == "RUNNING" for o in outcomes)
    assert reg.get_run("run-degraded")["status"] == "RUNNING"

    # 3. Confirmed terminated owner -> INCOMPLETE (RUNTIME_LOST) + manifest synced
    outcomes = reconcile_once(
        reg,
        runs_dir,
        heartbeat_timeout_sec=30.0,
        now=now,
        probe_fn=lambda *a, **kw: ProcessProbeResult("TERMINATED", "PROCESS_NOT_FOUND"),
    )
    assert any(o.run_id == "run-degraded" and o.action == "RECONCILED_ORPHAN" and o.manifest_repaired for o in outcomes)
    row = reg.get_run("run-degraded")
    assert row["status"] == "INCOMPLETE"
    assert row["termination_reason"] == "RUNTIME_LOST"
    assert json.loads(row["termination_evidence_json"])["probe_reason"] == "PROCESS_NOT_FOUND"
    repaired_manifest = json.loads((runs_dir / "run-degraded" / "run_manifest.json").read_text(encoding="utf-8"))
    assert repaired_manifest["runStatus"] == "INCOMPLETE"
    assert "terminationReason" not in repaired_manifest

    # 4. Idempotent second reconciliation pass -> no duplicate transition
    outcomes2 = reconcile_once(
        reg,
        runs_dir,
        heartbeat_timeout_sec=30.0,
        now=now,
        probe_fn=lambda *a, **kw: ProcessProbeResult("TERMINATED", "PROCESS_NOT_FOUND"),
    )
    assert not any(o.run_id == "run-degraded" for o in outcomes2)

    # 5. PID reuse protection: real current PID with a different started_at -> TERMINATED (PID_REUSED)
    import os
    reused = probe_owner_process(os.getpid(), "2020-01-01T00:00:00Z")
    assert reused.liveness == "TERMINATED"
    assert reused.reason == "PID_REUSED"

    # 6. Current PID with actual create_time -> ALIVE
    from runtime.active_run_registry import current_runtime_owner
    real_owner = current_runtime_owner()
    alive_probe = probe_owner_process(real_owner.pid, real_owner.started_at)
    assert alive_probe.liveness == "ALIVE"

    # 7. reconcile_before_activation blocks conflicting live owner
    _setup_run("run-live", 2, real_owner, "2026-12-02T10:04:55Z")
    with pytest.raises(RuntimeOwnershipError, match="conflicting live"):
        reconcile_before_activation(reg, runs_dir, new_run_id="run-next")


def test_reconciler_repairs_registry_manifest_mismatch_after_crash(tmp_path):
    from runtime.run_lifecycle_reconciler import reconcile_once

    runs_dir = tmp_path / "runs"
    reg = ActiveRunRegistry(runs_dir / "active_run.sqlite3")
    owner = RuntimeOwner("o1", 999999, "2026-12-02T10:00:00Z")
    m = _make_manifest("run-crash-mid-write", 1, "RUNNING")
    mpath = runs_dir / "run-crash-mid-write" / "run_manifest.json"
    atomic_write_json(mpath, m)
    reg.activate(m, owner=owner)

    # Simulate crash right after SQLite transition to STOPPED, before run_manifest.json update
    reg.transition_status("run-crash-mid-write", "STOPPED", runtime_owner_id="o1", generation=1)
    assert json.loads(mpath.read_text(encoding="utf-8"))["runStatus"] == "RUNNING"

    outcomes = reconcile_once(reg, runs_dir)
    assert any(o.run_id == "run-crash-mid-write" and o.action == "MANIFEST_REPAIRED" for o in outcomes)
    repaired = json.loads(mpath.read_text(encoding="utf-8"))
    assert repaired["runStatus"] == "STOPPED"
    assert manifest_identity(repaired) == reg.get_run("run-crash-mid-write")["manifest_identity"]


def test_concurrent_finalization_never_overwrites_terminal_state(tmp_path):
    import threading

    reg = ActiveRunRegistry(tmp_path / "active_run.sqlite3")
    owner = RuntimeOwner("o1", 1001, "2026-12-02T10:00:00Z")
    reg.activate(_make_manifest("run-race", 1, "RUNNING"), owner=owner)

    results = []
    errors = []

    def try_complete():
        try:
            results.append(reg.transition_status("run-race", "COMPLETE", runtime_owner_id="o1", generation=1))
        except Exception as exc:
            errors.append(exc)

    def try_reconcile():
        try:
            results.append(
                reg.transition_status(
                    "run-race", "INCOMPLETE", generation=1, reason="RUNTIME_LOST", allow_reconciler_override=True
                )
            )
        except Exception as exc:
            errors.append(exc)

    t1 = threading.Thread(target=try_complete)
    t2 = threading.Thread(target=try_reconcile)
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert len(results) == 1
    assert len(errors) == 1
    assert isinstance(errors[0], InvalidLifecycleTransitionError)
    assert reg.get_run("run-race")["status"] in {"COMPLETE", "INCOMPLETE"}




def test_projector_exposes_lifecycle_diagnostics(tmp_path):
    from contracts.topology.v1_digest import topology_digest
    from integration.projector.v1_runtime import V1Projector
    from integration.projector.v1_store import V1Store
    from runtime.run_lifecycle_reconciler import ProcessProbeResult, reconcile_once

    catalog = json.loads((VIS / "generated/network_topology_catalog.json").read_text(encoding="utf-8"))
    runs_dir = tmp_path / "runs"
    run_id = "diag-run"
    run_dir = runs_dir / run_id
    run_dir.mkdir(parents=True)
    (run_dir / "network_topology_catalog.json").write_text(json.dumps(catalog), encoding="utf-8")
    manifest = {
        "simulationRunId": run_id,
        "topologyDigest": topology_digest(catalog),
        "participatingIntersectionIds": ["A", "B", "C", "D", "M"],
        "runGeneration": 1,
        "runStatus": "RUNNING",
        "failedCycleCount": 0,
    }
    atomic_write_json(run_dir / "run_manifest.json", manifest)
    reg = ActiveRunRegistry(runs_dir / "active_run.sqlite3")
    reg.activate(manifest, owner=RuntimeOwner("o-diag", 999997, "2026-12-02T10:00:00Z"))

    class DummyOrion:
        pass

    projector = V1Projector(store=V1Store(tmp_path / "proj.sqlite3"), orion=DummyOrion(), runs_dir=runs_dir)
    cur_live = projector.current_run()
    assert cur_live["status"] == "RUNNING"
    assert cur_live["runtimeLiveness"] == "ALIVE"
    assert cur_live["lastHeartbeatAt"] is not None

    reconcile_once(reg, runs_dir, probe_fn=lambda *a, **kw: ProcessProbeResult("TERMINATED", "PROCESS_NOT_FOUND"))
    cur_dead = projector.current_run()
    assert cur_dead["status"] == "INCOMPLETE"
    assert cur_dead["runtimeLiveness"] == "TERMINATED"
    assert cur_dead["terminationReason"] == "RUNTIME_LOST"
    assert cur_dead["terminatedAt"] is not None

    health = projector.health()
    assert health["selectedStatus"] == "INCOMPLETE"
    assert health["selectedRuntimeLiveness"] == "TERMINATED"
    assert health["selectedTerminationReason"] == "RUNTIME_LOST"
