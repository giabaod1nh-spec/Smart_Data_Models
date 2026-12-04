"""Persistent live-run selector for the V1 observation stream.

Only a successful launcher activation changes the selected live run. Kafka
observations and historical replay never update this registry.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MUTABLE_MANIFEST_FIELDS = frozenset({
    "runStatus",
    "failedCycleCount",
})

TERMINAL_STATUSES = frozenset({"COMPLETE", "STOPPED", "INCOMPLETE"})
VALID_STATUSES = frozenset({"RUNNING"}) | TERMINAL_STATUSES

_RUNS_ADDITIVE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("runtime_owner_id", "TEXT"),
    ("runtime_pid", "INTEGER"),
    ("runtime_started_at", "TEXT"),
    ("heartbeat_at", "TEXT"),
    ("terminated_at", "TEXT"),
    ("termination_reason", "TEXT"),
    ("termination_evidence_json", "TEXT"),
)

_DEFAULT_TERMINATION_REASON = {
    "COMPLETE": "NATURAL_COMPLETION",
    "STOPPED": "GRACEFUL_SHUTDOWN",
    "INCOMPLETE": "RUNTIME_FAILURE",
}


class InvalidLifecycleTransitionError(ValueError):
    """Raised when attempting an invalid lifecycle state transition."""


class RuntimeOwnershipError(ValueError):
    """Raised when a stale or unauthorized runtime attempts a lifecycle mutation."""


@dataclass(frozen=True)
class RuntimeOwner:
    owner_id: str
    pid: int
    started_at: str


@dataclass(frozen=True)
class TransitionResult:
    run_id: str
    generation: int
    previous_status: str
    status: str
    changed: bool
    terminated_at: str | None
    termination_reason: str | None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _ts_to_iso(ts: float) -> str:
    return datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat().replace("+00:00", "Z")


def parse_iso_utc(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def process_create_time_iso(pid: int) -> str | None:
    """Return the OS process creation timestamp as UTC ISO-8601, or None."""
    try:
        import psutil

        return _ts_to_iso(psutil.Process(int(pid)).create_time())
    except Exception:
        return None


def current_runtime_owner(owner_id: str | None = None) -> RuntimeOwner:
    """Build ownership identity for the current OS process."""
    pid = os.getpid()
    started_at = process_create_time_iso(pid) or _now()
    return RuntimeOwner(owner_id=owner_id or str(uuid.uuid4()), pid=pid, started_at=started_at)


def manifest_identity(manifest: dict[str, Any]) -> str:
    """Hash immutable run identity, excluding mutable lifecycle fields."""
    for required in ("simulationRunId", "topologyDigest", "participatingIntersectionIds", "runGeneration"):
        if required not in manifest:
            raise ValueError(f"run manifest lacks {required}")
    identity = {
        name: value for name, value in manifest.items()
        if name not in MUTABLE_MANIFEST_FIELDS
    }
    encoded = json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class ActiveRunRegistry:
    """SQLite selector with atomic, monotonically increasing generations."""

    _RUN_COLUMNS = (
        "generation, run_id, manifest_identity, status, activated_at, updated_at, "
        "runtime_owner_id, runtime_pid, runtime_started_at, heartbeat_at, "
        "terminated_at, termination_reason, termination_evidence_json"
    )

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS runs (
                    generation INTEGER PRIMARY KEY,
                    run_id TEXT NOT NULL UNIQUE,
                    manifest_identity TEXT NOT NULL,
                    status TEXT NOT NULL,
                    activated_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS live_selection (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    generation INTEGER NOT NULL REFERENCES runs(generation)
                );
            """)
            self._migrate(db)

    @staticmethod
    def _migrate(db: sqlite3.Connection) -> None:
        existing = {str(row[1]) for row in db.execute("PRAGMA table_info(runs)").fetchall()}
        missing = [(col, col_type) for col, col_type in _RUNS_ADDITIVE_COLUMNS if col not in existing]
        if missing:
            db.execute("BEGIN IMMEDIATE")
            try:
                existing = {str(row[1]) for row in db.execute("PRAGMA table_info(runs)").fetchall()}
                for col, col_type in _RUNS_ADDITIVE_COLUMNS:
                    if col not in existing:
                        db.execute(f"ALTER TABLE runs ADD COLUMN {col} {col_type}")
                db.execute("COMMIT")
            except Exception:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
        db.execute("CREATE INDEX IF NOT EXISTS idx_runs_status_generation ON runs(status, generation)")

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(str(self.path), timeout=10.0, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=10000")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def next_generation(self) -> int:
        with closing(self._connect()) as db:
            return int(db.execute("SELECT COALESCE(MAX(generation), 0) + 1 FROM runs").fetchone()[0])

    def activate(
        self,
        manifest: dict[str, Any],
        *,
        runtime_owner_id: str | None = None,
        runtime_pid: int | None = None,
        runtime_started_at: str | None = None,
        heartbeat_at: str | None = None,
        owner: RuntimeOwner | None = None,
    ) -> dict[str, Any]:
        if owner is not None:
            runtime_owner_id = owner.owner_id
            runtime_pid = owner.pid
            runtime_started_at = owner.started_at
        generation = int(manifest["runGeneration"])
        identity = manifest_identity(manifest)
        now = _now()
        hb = heartbeat_at if heartbeat_at is not None else (now if runtime_owner_id is not None else None)
        with closing(self._connect()) as db:
            try:
                db.execute("BEGIN IMMEDIATE")
                expected = int(db.execute("SELECT COALESCE(MAX(generation), 0) + 1 FROM runs").fetchone()[0])
                if generation != expected:
                    raise ValueError(f"run generation {generation} is stale; next is {expected}")
                if manifest.get("measurement", {}).get("transport") == "OBSERVATION_V1_OUTBOX":
                    # A superseded source cannot recover its unpersisted SUMO RAM.
                    # Already-committed Outbox rows remain independently deliverable.
                    db.execute(
                        "UPDATE runs SET status='INCOMPLETE', updated_at=?, "
                        "terminated_at=COALESCE(terminated_at, ?), "
                        "termination_reason=COALESCE(termination_reason, 'SUPERSEDED_BY_NEW_RUN') "
                        "WHERE generation=(SELECT generation FROM live_selection WHERE singleton=1) "
                        "AND status='RUNNING'",
                        (now, now),
                    )
                db.execute(
                    """
                    INSERT INTO runs (
                        generation, run_id, manifest_identity, status, activated_at, updated_at,
                        runtime_owner_id, runtime_pid, runtime_started_at, heartbeat_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        generation,
                        manifest["simulationRunId"],
                        identity,
                        "RUNNING",
                        now,
                        now,
                        runtime_owner_id,
                        runtime_pid,
                        runtime_started_at,
                        hb,
                    ),
                )
                db.execute(
                    "INSERT INTO live_selection(singleton, generation) VALUES (1, ?) "
                    "ON CONFLICT(singleton) DO UPDATE SET generation=excluded.generation",
                    (generation,),
                )
                db.execute("COMMIT")
            except Exception:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
        return self.selected()

    def selected(self) -> dict[str, Any] | None:
        with closing(self._connect()) as db:
            row = db.execute(
                f"""
                SELECT r.{self._RUN_COLUMNS.replace(', ', ', r.')}
                FROM live_selection s JOIN runs r ON r.generation = s.generation
                WHERE s.singleton = 1
                """
            ).fetchone()
        return dict(row) if row else None

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as db:
            row = db.execute(
                f"SELECT {self._RUN_COLUMNS} FROM runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
        return dict(row) if row else None

    def list_running(self) -> list[dict[str, Any]]:
        with closing(self._connect()) as db:
            rows = db.execute(
                f"SELECT {self._RUN_COLUMNS} FROM runs WHERE status = 'RUNNING' ORDER BY generation ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    def list_runs(self, *, limit: int = 100) -> list[dict[str, Any]]:
        with closing(self._connect()) as db:
            rows = db.execute(
                f"SELECT {self._RUN_COLUMNS} FROM runs ORDER BY generation DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [dict(r) for r in rows]

    def assert_selected(self, manifest: dict[str, Any]) -> None:
        selected = self.selected()
        if selected is None or selected["run_id"] != manifest["simulationRunId"]:
            raise ValueError("V1 run is not the selected live run")
        if selected["generation"] != manifest["runGeneration"]:
            raise ValueError("V1 run generation is stale")
        if selected["manifest_identity"] != manifest_identity(manifest):
            raise ValueError("selected run manifest identity differs")

    def assert_publishable(
        self,
        manifest: dict[str, Any],
        *,
        runtime_owner_id: str | None = None,
    ) -> None:
        self.assert_selected(manifest)
        selected = self.selected()
        if selected["status"] != "RUNNING":
            raise ValueError(f"selected V1 run is {selected['status']}")
        if runtime_owner_id is not None:
            owner_in_db = selected.get("runtime_owner_id")
            if owner_in_db is not None and owner_in_db != runtime_owner_id:
                raise RuntimeOwnershipError(
                    f"V1 run {selected['run_id']} ownership mismatch: expected {owner_in_db}, got {runtime_owner_id}"
                )

    def heartbeat(
        self,
        run_id: str,
        *,
        runtime_owner_id: str,
        generation: int | None = None,
        heartbeat_at: str | None = None,
    ) -> bool:
        """Update liveness timestamp iff run is RUNNING and owned by runtime_owner_id."""
        if not runtime_owner_id:
            raise ValueError("runtime_owner_id is required for heartbeat")
        now = heartbeat_at or _now()
        with closing(self._connect()) as db:
            try:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute(
                    "SELECT generation, status, runtime_owner_id FROM runs WHERE run_id = ?",
                    (run_id,),
                ).fetchone()
                if row is None or row["status"] != "RUNNING":
                    db.execute("COMMIT")
                    return False
                if generation is not None and int(row["generation"]) != int(generation):
                    db.execute("COMMIT")
                    return False
                if row["runtime_owner_id"] != runtime_owner_id:
                    db.execute("COMMIT")
                    return False
                cur = db.execute(
                    "UPDATE runs SET heartbeat_at = ?, updated_at = ? "
                    "WHERE run_id = ? AND status = 'RUNNING' AND runtime_owner_id = ?",
                    (now, now, run_id, runtime_owner_id),
                )
                db.execute("COMMIT")
                return cur.rowcount == 1
            except Exception:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise

    def transition_status(
        self,
        run_id: str,
        status: str,
        *,
        runtime_owner_id: str | None = None,
        generation: int | None = None,
        reason: str | None = None,
        evidence: dict[str, Any] | None = None,
        allow_reconciler_override: bool = False,
    ) -> TransitionResult:
        """Atomically transition RUNNING -> terminal state with CAS and ownership checks."""
        if status not in TERMINAL_STATUSES:
            raise ValueError(f"invalid run status {status}")
        now = _now()
        effective_reason = reason or _DEFAULT_TERMINATION_REASON[status]
        evidence_json = (
            json.dumps(evidence, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            if evidence is not None
            else None
        )
        with closing(self._connect()) as db:
            try:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute(
                    "SELECT generation, status, runtime_owner_id, terminated_at, termination_reason "
                    "FROM runs WHERE run_id = ?",
                    (run_id,),
                ).fetchone()
                if row is None:
                    raise ValueError(f"unknown run {run_id}")
                cur_gen = int(row["generation"])
                cur_status = str(row["status"])
                if generation is not None and cur_gen != int(generation):
                    raise RuntimeOwnershipError(
                        f"run {run_id} generation mismatch: expected {cur_gen}, got {generation}"
                    )
                if cur_status == status:
                    db.execute("COMMIT")
                    return TransitionResult(
                        run_id=run_id,
                        generation=cur_gen,
                        previous_status=cur_status,
                        status=cur_status,
                        changed=False,
                        terminated_at=row["terminated_at"],
                        termination_reason=row["termination_reason"],
                    )
                if cur_status != "RUNNING":
                    raise InvalidLifecycleTransitionError(
                        f"cannot transition terminal run {run_id} from {cur_status} to {status}"
                    )
                owner_in_db = row["runtime_owner_id"]
                if not allow_reconciler_override and runtime_owner_id is not None:
                    if owner_in_db is None:
                        raise RuntimeOwnershipError(
                            f"run {run_id} has no runtime_owner_id; cannot verify caller ownership"
                        )
                    if owner_in_db != runtime_owner_id:
                        raise RuntimeOwnershipError(
                            f"run {run_id} owned by {owner_in_db}, not {runtime_owner_id}"
                        )
                if allow_reconciler_override and status != "INCOMPLETE":
                    raise InvalidLifecycleTransitionError(
                        f"reconciler may only transition orphaned RUNNING runs to INCOMPLETE, got {status}"
                    )
                cur = db.execute(
                    "UPDATE runs SET status = ?, updated_at = ?, terminated_at = ?, "
                    "termination_reason = ?, termination_evidence_json = COALESCE(?, termination_evidence_json) "
                    "WHERE run_id = ? AND status = 'RUNNING'",
                    (status, now, now, effective_reason, evidence_json, run_id),
                )
                if cur.rowcount != 1:
                    raise InvalidLifecycleTransitionError(
                        f"concurrent lifecycle transition prevented update for {run_id}"
                    )
                db.execute("COMMIT")
                return TransitionResult(
                    run_id=run_id,
                    generation=cur_gen,
                    previous_status=cur_status,
                    status=status,
                    changed=True,
                    terminated_at=now,
                    termination_reason=effective_reason,
                )
            except Exception:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise

    def set_status(
        self,
        run_id: str,
        status: str,
        *,
        runtime_owner_id: str | None = None,
        generation: int | None = None,
        reason: str | None = None,
        evidence: dict[str, Any] | None = None,
    ) -> TransitionResult:
        return self.transition_status(
            run_id,
            status,
            runtime_owner_id=runtime_owner_id,
            generation=generation,
            reason=reason,
            evidence=evidence,
        )

    def admin_repair_status(
        self,
        run_id: str,
        status: str,
        *,
        confirm: str,
        reason: str,
        actor: str = "admin",
    ) -> TransitionResult:
        """Explicit, auditable administrative lifecycle repair."""
        if confirm != "REPAIR-LIFECYCLE":
            raise ValueError("admin_repair_status requires confirm='REPAIR-LIFECYCLE'")
        if status not in TERMINAL_STATUSES:
            raise ValueError(f"invalid terminal status {status}")
        if not reason or not reason.strip():
            raise ValueError("explicit reason is required for administrative repair")
        now = _now()
        with closing(self._connect()) as db:
            try:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute(
                    "SELECT generation, status, terminated_at, termination_reason, termination_evidence_json "
                    "FROM runs WHERE run_id = ?",
                    (run_id,),
                ).fetchone()
                if row is None:
                    raise ValueError(f"unknown run {run_id}")
                cur_gen = int(row["generation"])
                cur_status = str(row["status"])
                prior_evidence = None
                if row["termination_evidence_json"]:
                    try:
                        prior_evidence = json.loads(row["termination_evidence_json"])
                    except ValueError:
                        prior_evidence = row["termination_evidence_json"]
                audit_record = {
                    "kind": "ADMIN_REPAIR",
                    "actor": actor,
                    "repaired_at": now,
                    "previous_status": cur_status,
                    "new_status": status,
                    "reason": reason.strip(),
                    "previous_terminated_at": row["terminated_at"],
                    "previous_termination_reason": row["termination_reason"],
                    "previous_evidence": prior_evidence,
                }
                db.execute(
                    "UPDATE runs SET status = ?, updated_at = ?, terminated_at = ?, "
                    "termination_reason = ?, termination_evidence_json = ? WHERE run_id = ?",
                    (
                        status,
                        now,
                        now,
                        f"ADMIN_REPAIR:{reason.strip()}",
                        json.dumps(audit_record, sort_keys=True, separators=(",", ":"), ensure_ascii=False),
                        run_id,
                    ),
                )
                db.execute("COMMIT")
                return TransitionResult(
                    run_id=run_id,
                    generation=cur_gen,
                    previous_status=cur_status,
                    status=status,
                    changed=(cur_status != status),
                    terminated_at=now,
                    termination_reason=f"ADMIN_REPAIR:{reason.strip()}",
                )
            except Exception:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise

    def select_replay(self, run_id: str) -> dict[str, Any]:
        """Explicit replay lookup; deliberately leaves live_selection untouched."""
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT generation, run_id, manifest_identity, status FROM runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
        if row is None:
            raise ValueError(f"unknown replay run {run_id}")
        return dict(row)
