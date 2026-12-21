"""Silver Plan 3 — SilverClickHouseRepository: static dispatch, reads, inserts, reconciliation.

Implements Plan 3 §12 (Repository API Contract). Table names are never interpolated from
caller-supplied strings; every target is dispatched through a frozen allowlist/mapping and
``InvalidTargetTableError`` is raised before any SQL is built for an unknown target.
"""
from __future__ import annotations

from dataclasses import dataclass, fields
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import clickhouse_connect

from de.silver.config import DestinationMode, FactReconcileResult, SilverSettings, SourceStream
from de.silver.contracts import MAIN_DIM_TABLES, MAIN_FACT_TABLES, TABLE_COLUMNS
from de.silver.dimension_builders import DimensionCandidate
from de.silver.models import (
    FACT_MODEL_BY_TABLE,
    SilverDimApproach,
    SilverDimIntersection,
    SilverDimRun,
    SilverDimScenario,
    SilverLedgerEntry,
    SilverQuarantineEntry,
)
from de.silver.analytics import ANALYTICS_TABLES, FACT_TABLES, SOURCE_TABLE

# ── Exception taxonomy (Plan 3 §12.3) ───────────────────────────────────────


class SilverRepositoryError(Exception):
    """Base class for all Silver repository failures."""


class RetryableRepositoryError(SilverRepositoryError):
    """Connection reset, timeout, temporary server/network unavailability."""


class UncertainWriteError(SilverRepositoryError):
    """Client cannot determine whether a synchronous insert committed."""


class SchemaMismatchError(SilverRepositoryError):
    """Missing table/column/type; permanent."""


class SourceOffsetConflictError(SilverRepositoryError):
    """Conflicting Bronze rows for one source key (different canonical hash); permanent."""


class FactBusinessKeyConflictError(SilverRepositoryError):
    """One Plan 1 fact business key is owned by a different source ID/hash; permanent."""


class LedgerConflictError(SilverRepositoryError):
    """Same (namespace, source_id) has incompatible payload/disposition/target; permanent."""


class InvalidTargetTableError(SilverRepositoryError):
    """Target outside the static allowlist; permanent. Raised before SQL execution."""


class ReplayModeGuardError(SilverRepositoryError):
    """A main-table write was attempted while destination_mode='replay', or vice versa."""


# ── Static allowlists / replay mappings (Plan 3 §12.2) ──────────────────────

QUARANTINE_TABLE = "silver_quarantine"
V1_TABLES = frozenset({
    "silver_traffic_observation_fact_v1", "silver_signal_state_fact_v1",
    "silver_intersection_state_fact_v1", "silver_run_dimension_v1",
    "silver_topology_dimension_v1", "silver_run_topology_binding_v1",
    "silver_run_lifecycle_v1", "silver_event_validity_v1",
    "silver_invalidation_v1", "silver_quarantine_v1",
}) | ANALYTICS_TABLES
V1_REPLAY_TABLES = frozenset(name.replace("_v1", "_replay_v1") for name in V1_TABLES)
V1_KEY_COLUMNS = {
    "silver_traffic_observation_fact_v1": ("simulation_run_id", "topology_digest", "event_id", "intersection_id", "source_direction", "bronze_semantic_revision"),
    "silver_signal_state_fact_v1": ("simulation_run_id", "topology_digest", "event_id", "intersection_id", "source_direction", "bronze_semantic_revision"),
    "silver_intersection_state_fact_v1": ("simulation_run_id", "topology_digest", "event_id", "intersection_id", "bronze_semantic_revision"),
    "silver_run_dimension_v1": ("simulation_run_id", "run_generation"),
    "silver_topology_dimension_v1": ("topology_digest",),
    "silver_run_topology_binding_v1": ("simulation_run_id", "run_generation", "topology_digest"),
    "silver_run_lifecycle_v1": ("simulation_run_id", "run_generation", "observed_at"),
    "silver_event_validity_v1": ("namespace", "event_id", "semantic_revision", "created_at"),
    "silver_invalidation_v1": ("namespace", "invalidation_sequence", "event_id", "invalidation_id"),
    "silver_quarantine_v1": ("namespace", "failure_stage", "error_code", "created_at", "quarantine_id"),
}
V1_KEY_COLUMNS.update({name: (("namespace", "event_id", "bronze_semantic_revision") if name == SOURCE_TABLE else
    ("namespace", "simulation_run_id", "family", "record_id", "event_id", "bronze_semantic_revision"))
    for name in ANALYTICS_TABLES})
V1_DIRECTION_TABLES = frozenset({
    "silver_traffic_observation_fact_v1",
    "silver_signal_state_fact_v1",
})

# Processing audit time is not observation identity. Retrying an unchanged
# Bronze fact after checkpoint reconstruction must retain the first stored time.
# Never apply this exception to validity/lifecycle/invalidation ordering fields.
V1_OBSERVATION_FACT_TABLES = V1_DIRECTION_TABLES | frozenset({
    'silver_intersection_state_fact_v1',
})
V1_DIRECTION_BATCH_LIMIT = 16
QUARANTINE_REPLAY_TABLE = "silver_quarantine_replay"
LEDGER_TABLE = "silver_processing_ledger"

FACT_REPLAY_MAP: Dict[str, str] = {
    "silver_fact_traffic_observation": "silver_fact_traffic_observation_replay",
    "silver_fact_signal_state": "silver_fact_signal_state_replay",
    "silver_fact_intersection_state": "silver_fact_intersection_state_replay",
    "silver_fact_camera_observation": "silver_fact_camera_observation_replay",
    "silver_fact_run_event": "silver_fact_run_event_replay",
}

# Approach/Scenario have no replay mirror in DDL 004 (Plan 3 §17.3 / §32.10).
DIM_REPLAY_MAP: Dict[str, Optional[str]] = {
    "silver_dim_run": "silver_dim_run_replay",
    "silver_dim_intersection": "silver_dim_intersection_replay",
    "silver_dim_approach": None,
    "silver_dim_scenario": None,
}

DIM_MODEL_BY_TABLE: Dict[str, type] = {
    "silver_dim_run": SilverDimRun,
    "silver_dim_intersection": SilverDimIntersection,
    "silver_dim_approach": SilverDimApproach,
    "silver_dim_scenario": SilverDimScenario,
}

# Plan 1 business key per fact table (ORDER BY columns double as the business key).
FACT_BUSINESS_KEY_COLUMNS: Dict[str, Tuple[str, ...]] = {
    "silver_fact_traffic_observation": (
        "simulation_run_id", "intersection_id", "direction", "source_entity_id",
        "simulation_time_sec",
    ),
    "silver_fact_signal_state": (
        "simulation_run_id", "intersection_id", "direction", "source_entity_id",
        "simulation_time_sec",
    ),
    "silver_fact_intersection_state": (
        "simulation_run_id", "intersection_id", "source_entity_id", "simulation_time_sec",
    ),
    "silver_fact_camera_observation": (
        "simulation_run_id", "intersection_id", "source_entity_id", "simulation_time_sec",
    ),
    "silver_fact_run_event": ("simulation_run_id", "event_simulation_time"),
}

DIM_BUSINESS_KEY_COLUMNS: Dict[str, Tuple[str, ...]] = {
    "silver_dim_run": ("simulation_run_id",),
    "silver_dim_intersection": ("intersection_id",),
    "silver_dim_approach": ("intersection_id", "direction"),
    "silver_dim_scenario": ("scenario_id",),
}


# ── Result / receipt dataclasses ────────────────────────────────────────────


@dataclass(frozen=True)
class FactIdentity:
    source_bronze_event_id: str
    source_payload_hash: str
    business_key: Tuple[Any, ...]
    source_topic: str
    source_partition: int
    source_offset: int


@dataclass(frozen=True)
class FactReconciliation:
    result: FactReconcileResult
    source_bronze_event_id: str


@dataclass(frozen=True)
class LedgerEntryState:
    checkpoint_namespace: str
    source_bronze_event_id: str
    raw_ingestion_id: str
    payload_hash: str
    disposition: str
    target_table: str


@dataclass(frozen=True)
class WriteReceipt:
    attempted: Tuple[str, ...]
    confirmed: Tuple[str, ...]
    uncertain: Tuple[str, ...]


# ── Small pure helpers ───────────────────────────────────────────────────────


def _normalize_v1_cell(name: str, value: Any) -> Any:
    from datetime import datetime, timezone

    if isinstance(value, bytes):
        value = value.decode("utf-8").rstrip("\x00")
    if name in {"created_at", "observed_at", "captured_at", "registry_updated_at"} and value is not None:
        if isinstance(value, str):
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if isinstance(value, datetime):
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            if name == "captured_at":
                value = value.replace(microsecond=(value.microsecond // 1000) * 1000)
            return value.astimezone(timezone.utc).isoformat(timespec="microseconds")
    return value


def verify_v1_content(table: str, actual: dict, expected: dict) -> None:
    """Check full source/measurement content, retaining first processing metadata.

    created_at on observation facts is ingestion audit time, never SUMO time or
    capture time. A previously inserted identical fact keeps its original audit
    timestamp. Field sets, provenance hashes, payloads and captured_at stay strict.
    """
    differing = sorted(set(actual) ^ set(expected))
    differing.extend(name for name in expected if name in actual and
        not ((table in {"silver_run_dimension_v1", "silver_topology_dimension_v1",
                        "silver_run_topology_binding_v1"} or table in V1_OBSERVATION_FACT_TABLES)
             and name == "created_at") and
        not (table == "silver_topology_dimension_v1" and name == "catalog_path") and
        _normalize_v1_cell(name, actual[name]) != _normalize_v1_cell(name, expected[name]))
    if differing:
        raise FactBusinessKeyConflictError("V1 same-key content differs in: " + ", ".join(differing))


def _cell(value: Any) -> Any:
    """Normalize ClickHouse cell values (FixedString often arrives as bytes)."""
    if isinstance(value, memoryview):
        value = value.tobytes()
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("utf-8", errors="replace").rstrip("\x00")
    return value


def _text(value: Any) -> str:
    value = _cell(value)
    if value is None:
        return ""
    return str(value)


def _rows_to_dicts(result: Any, columns: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
    cols = list(columns) if columns is not None else list(result.column_names)
    return [{c: _cell(v) for c, v in zip(cols, row)} for row in result.result_rows]


def _scalar_str(value: Any) -> str:
    value = _cell(value)
    if isinstance(value, float):
        return repr(value)
    return str(value)


def _key_str(key: Sequence[Any]) -> str:
    return "\x1f".join(_scalar_str(v) for v in key)


def _business_key_expr(columns: Sequence[str]) -> str:
    if len(columns) == 1:
        return f"toString({columns[0]})"
    pieces: List[str] = []
    for i, col in enumerate(columns):
        if i > 0:
            pieces.append("'\\x1f'")
        pieces.append(f"toString({col})")
    return "concat(" + ", ".join(pieces) + ")"


def _row_key(row: Dict[str, Any], key_cols: Sequence[str]) -> Tuple[Any, ...]:
    return tuple(row[c] for c in key_cols)


def classify_fact_identity(
    identity: FactIdentity,
    existing_rows: Sequence[Dict[str, Any]],
    key_cols: Sequence[str],
) -> FactReconciliation:
    """Pure classification (Plan 3 §12.1/§32.4) — testable without a live client."""
    id_matches = [
        r for r in existing_rows
        if _text(r.get("source_bronze_event_id")) == identity.source_bronze_event_id
    ]
    key_matches = [
        r for r in existing_rows
        if tuple(_cell(v) for v in _row_key(r, key_cols)) == tuple(identity.business_key)
    ]

    def _is_exact(row: Dict[str, Any]) -> bool:
        return (
            _text(row.get("source_payload_hash")) == identity.source_payload_hash
            and tuple(_cell(v) for v in _row_key(row, key_cols)) == tuple(identity.business_key)
        )

    if len(id_matches) > 1:
        if all(_is_exact(r) for r in id_matches):
            return FactReconciliation(
                FactReconcileResult.PHYSICAL_DUPLICATE_EXACT, identity.source_bronze_event_id
            )
        return FactReconciliation(
            FactReconcileResult.SOURCE_MATCH_PAYLOAD_CONFLICT, identity.source_bronze_event_id
        )
    if len(id_matches) == 1:
        if _is_exact(id_matches[0]):
            return FactReconciliation(FactReconcileResult.EXACT_MATCH, identity.source_bronze_event_id)
        return FactReconciliation(
            FactReconcileResult.SOURCE_MATCH_PAYLOAD_CONFLICT, identity.source_bronze_event_id
        )
    if key_matches:
        return FactReconciliation(
            FactReconcileResult.BUSINESS_KEY_OWNED_BY_OTHER_SOURCE, identity.source_bronze_event_id
        )
    return FactReconciliation(FactReconcileResult.MISSING, identity.source_bronze_event_id)


def _row_values(row: Any, cols: Sequence[str]) -> List[Any]:
    return [getattr(row, c) for c in cols]


def _looks_uncertain(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(token in text for token in ("timeout", "reset", "broken pipe", "connection aborted"))


# ── Repository ───────────────────────────────────────────────────────────────


class SilverClickHouseRepository:
    """Static target dispatch, reads, inserts, and reconciliation (Plan 3 §12)."""

    def __init__(self, settings: SilverSettings, client: Any = None) -> None:
        self.settings = settings
        self.database = settings.clickhouse_database
        self._client = client

    # -- lifecycle -----------------------------------------------------------

    def connect(self) -> None:
        if self._client is not None:
            return
        self._client = clickhouse_connect.get_client(
            host=self.settings.clickhouse_host,
            port=self.settings.clickhouse_port,
            username=self.settings.clickhouse_user,
            password=self.settings.clickhouse_password,
            database=self.database,
            secure=self.settings.clickhouse_secure,
            connect_timeout=self.settings.clickhouse_connect_timeout,
            send_receive_timeout=self.settings.clickhouse_query_timeout,
            settings={"async_insert": 0, "wait_end_of_query": 1},
        )

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    @property
    def client(self) -> Any:
        if self._client is None:
            raise RuntimeError("Silver repository not connected")
        return self._client

    def ping(self) -> bool:
        try:
            self.client.command("SELECT 1")
            return True
        except Exception:
            return False

    # -- guards ---------------------------------------------------------------

    def _guard_mode(self, *, replay: bool) -> None:
        mode = self.settings.destination_mode
        if replay and mode != DestinationMode.REPLAY.value:
            raise ReplayModeGuardError(
                "Cannot write a replay target while destination_mode='main'"
            )
        if not replay and mode != DestinationMode.MAIN.value:
            raise ReplayModeGuardError(
                "Cannot write a main target while destination_mode='replay'"
            )

    def _resolve_fact_table(self, target: str, replay_run_id: Optional[str]) -> str:
        if replay_run_id:
            replay = FACT_REPLAY_MAP.get(target)
            if not replay:
                raise InvalidTargetTableError(f"No replay target for {target!r}")
            return replay
        return target

    def _resolve_dim_table(self, target: str, replay_run_id: Optional[str]) -> Optional[str]:
        if replay_run_id:
            return DIM_REPLAY_MAP.get(target)
        return target

    def _write(self, physical_table: str, data: List[List[Any]], cols: List[str]) -> None:
        try:
            self.client.insert(f"{self.database}.{physical_table}", data, column_names=cols)
        except Exception as exc:  # noqa: BLE001 — reclassified into the exception taxonomy
            if _looks_uncertain(exc):
                raise UncertainWriteError(str(exc)) from exc
            raise RetryableRepositoryError(str(exc)) from exc

    # -- schema verification ---------------------------------------------------

    def verify_schema(self, mode: str) -> Dict[str, bool]:
        if mode == DestinationMode.MAIN.value:
            tables: Tuple[str, ...] = (
                MAIN_FACT_TABLES + MAIN_DIM_TABLES + (QUARANTINE_TABLE, LEDGER_TABLE)
            )
        elif mode == DestinationMode.REPLAY.value:
            tables = (
                tuple(FACT_REPLAY_MAP.values())
                + tuple(v for v in DIM_REPLAY_MAP.values() if v)
                + (QUARANTINE_REPLAY_TABLE, LEDGER_TABLE)
            )
        else:
            raise ValueError(f"Unknown schema verification mode: {mode!r}")
        report: Dict[str, bool] = {}
        for table in tables:
            r = self.client.query(
                "SELECT count() FROM system.tables WHERE database={db:String} AND name={n:String}",
                parameters={"db": self.database, "n": table},
            )
            ok = bool(r.result_rows) and int(r.result_rows[0][0]) >= 1
            report[table] = ok
            if not ok:
                raise SchemaMismatchError(f"Missing Silver table: {table}")
        return report

    # -- ledger -----------------------------------------------------------------

    def find_ledger_entries(
        self, namespace: str, source_ids: Sequence[str]
    ) -> Dict[str, LedgerEntryState]:
        if len(source_ids) > 500:
            raise ValueError("find_ledger_entries accepts at most 500 IDs")
        if not source_ids:
            return {}
        sql = f"""
            SELECT source_bronze_event_id, raw_ingestion_id, payload_hash, disposition, target_table
            FROM {self.database}.{LEDGER_TABLE}
            WHERE checkpoint_namespace = {{ns:String}}
              AND source_bronze_event_id IN {{ids:Array(String)}}
        """
        r = self.client.query(sql, parameters={"ns": namespace, "ids": list(source_ids)})
        out: Dict[str, LedgerEntryState] = {}
        for row in _rows_to_dicts(r):
            out[str(row["source_bronze_event_id"])] = LedgerEntryState(
                checkpoint_namespace=namespace,
                source_bronze_event_id=str(row["source_bronze_event_id"]),
                raw_ingestion_id=str(row["raw_ingestion_id"]),
                payload_hash=str(row["payload_hash"]),
                disposition=str(row["disposition"]),
                target_table=str(row["target_table"]),
            )
        return out

    def insert_ledger_batch(
        self, namespace: str, rows: Sequence[SilverLedgerEntry]
    ) -> WriteReceipt:
        if not rows:
            return WriteReceipt((), (), ())
        for row in rows:
            if row.checkpoint_namespace != namespace:
                raise ValueError(
                    f"Ledger row namespace {row.checkpoint_namespace!r} != {namespace!r}"
                )
        cols = [f.name for f in fields(SilverLedgerEntry)]
        data = [_row_values(r, cols) for r in rows]
        attempted = tuple(r.source_bronze_event_id for r in rows)
        self._write(LEDGER_TABLE, data, cols)
        return WriteReceipt(attempted, attempted, ())

    # -- facts --------------------------------------------------------------

    def find_fact_states(
        self,
        target: str,
        identities: Sequence[FactIdentity],
        *,
        replay_run_id: Optional[str] = None,
    ) -> Dict[str, FactReconciliation]:
        if target not in MAIN_FACT_TABLES:
            raise InvalidTargetTableError(f"Invalid fact target: {target!r}")
        if not identities:
            return {}
        physical = self._resolve_fact_table(target, replay_run_id)
        key_cols = FACT_BUSINESS_KEY_COLUMNS[target]
        ids = [i.source_bronze_event_id for i in identities]
        keys = [_key_str(i.business_key) for i in identities]
        sql = f"""
            SELECT source_bronze_event_id, source_payload_hash, {", ".join(key_cols)}
            FROM {self.database}.{physical}
            WHERE source_bronze_event_id IN {{ids:Array(String)}}
               OR {_business_key_expr(key_cols)} IN {{keys:Array(String)}}
        """
        r = self.client.query(sql, parameters={"ids": ids, "keys": keys})
        rows = _rows_to_dicts(r)
        return {
            identity.source_bronze_event_id: classify_fact_identity(identity, rows, key_cols)
            for identity in identities
        }

    def insert_fact_batch(
        self, target: str, rows: Sequence[Any], *, replay_run_id: Optional[str] = None
    ) -> WriteReceipt:
        if target not in MAIN_FACT_TABLES:
            raise InvalidTargetTableError(f"Invalid fact target: {target!r}")
        if not rows:
            return WriteReceipt((), (), ())
        self._guard_mode(replay=bool(replay_run_id))
        physical = self._resolve_fact_table(target, replay_run_id)
        model_cls = FACT_MODEL_BY_TABLE[target]
        cols = [f.name for f in fields(model_cls)]
        data = [_row_values(r, cols) for r in rows]
        if replay_run_id:
            cols = cols + ["replay_run_id"]
            data = [row + [replay_run_id] for row in data]
        attempted = tuple(getattr(r, "source_bronze_event_id") for r in rows)
        self._write(physical, data, cols)
        return WriteReceipt(attempted, attempted, ())

    # -- dimensions -----------------------------------------------------------

    def fetch_current_dimension_states(
        self, candidates: Sequence[DimensionCandidate], *, replay_run_id: Optional[str] = None
    ) -> Dict[Tuple[str, Tuple[str, ...]], Optional[Dict[str, Any]]]:
        out: Dict[Tuple[str, Tuple[str, ...]], Optional[Dict[str, Any]]] = {}
        by_target: Dict[str, List[DimensionCandidate]] = {}
        for c in candidates:
            by_target.setdefault(c.target_table, []).append(c)
        for target, group in by_target.items():
            if target not in MAIN_DIM_TABLES:
                raise InvalidTargetTableError(f"Invalid dimension target: {target!r}")
            physical = self._resolve_dim_table(target, replay_run_id)
            if physical is None:
                for c in group:
                    out[(target, c.business_key)] = None
                continue
            key_cols = DIM_BUSINESS_KEY_COLUMNS[target]
            cols = sorted(TABLE_COLUMNS[target])
            keys = [_key_str(c.business_key) for c in group]
            sql = f"""
                SELECT {", ".join(cols)}
                FROM {self.database}.{physical} FINAL
                WHERE {_business_key_expr(key_cols)} IN {{keys:Array(String)}}
            """
            r = self.client.query(sql, parameters={"keys": keys})
            rows = _rows_to_dicts(r, cols)
            by_key = {tuple(str(row[c]) for c in key_cols): row for row in rows}
            for c in group:
                key_norm = tuple(str(v) for v in c.business_key)
                out[(target, c.business_key)] = by_key.get(key_norm)
        return out

    def find_exact_dimension_versions(
        self, candidates: Sequence[DimensionCandidate], *, replay_run_id: Optional[str] = None
    ) -> Dict[Tuple[str, Tuple[str, ...], str], bool]:
        out: Dict[Tuple[str, Tuple[str, ...], str], bool] = {}
        by_target: Dict[str, List[DimensionCandidate]] = {}
        for c in candidates:
            by_target.setdefault(c.target_table, []).append(c)
        for target, group in by_target.items():
            if target not in MAIN_DIM_TABLES:
                raise InvalidTargetTableError(f"Invalid dimension target: {target!r}")
            physical = self._resolve_dim_table(target, replay_run_id)
            if physical is None:
                for c in group:
                    out[(target, c.business_key, c.source_hash)] = False
                continue
            key_cols = DIM_BUSINESS_KEY_COLUMNS[target]
            keys = [_key_str(c.business_key) for c in group]
            sql = f"""
                SELECT {", ".join(key_cols)}
                FROM {self.database}.{physical}
                WHERE {_business_key_expr(key_cols)} IN {{keys:Array(String)}}
            """
            r = self.client.query(sql, parameters={"keys": keys})
            rows = _rows_to_dicts(r, key_cols)
            existing_keys = {tuple(str(row[c]) for c in key_cols) for row in rows}
            for c in group:
                key_norm = tuple(str(v) for v in c.business_key)
                out[(target, c.business_key, c.source_hash)] = key_norm in existing_keys
        return out

    def insert_dimension_batch(
        self, target: str, rows: Sequence[Any], *, replay_run_id: Optional[str] = None
    ) -> WriteReceipt:
        if target not in MAIN_DIM_TABLES:
            raise InvalidTargetTableError(f"Invalid dimension target: {target!r}")
        if not rows:
            return WriteReceipt((), (), ())
        self._guard_mode(replay=bool(replay_run_id))
        physical = self._resolve_dim_table(target, replay_run_id)
        if physical is None:
            raise InvalidTargetTableError(
                f"No replay table for {target!r}; candidate must be suppressed, not inserted"
            )
        model_cls = DIM_MODEL_BY_TABLE[target]
        cols = [f.name for f in fields(model_cls)]
        data = [_row_values(r, cols) for r in rows]
        if replay_run_id:
            cols = cols + ["replay_run_id"]
            data = [row + [replay_run_id] for row in data]
        key_cols = DIM_BUSINESS_KEY_COLUMNS[target]
        attempted = tuple(_key_str(tuple(getattr(r, c) for c in key_cols)) for r in rows)
        self._write(physical, data, cols)
        return WriteReceipt(attempted, attempted, ())

    # -- quarantine -------------------------------------------------------------

    def find_quarantine_ids(
        self, source_ids: Sequence[str], *, replay_run_id: Optional[str] = None
    ) -> Set[str]:
        if not source_ids:
            return set()
        physical = QUARANTINE_REPLAY_TABLE if replay_run_id else QUARANTINE_TABLE
        sql = f"""
            SELECT silver_quarantine_id FROM {self.database}.{physical}
            WHERE source_bronze_event_id IN {{ids:Array(String)}}
        """
        r = self.client.query(sql, parameters={"ids": list(source_ids)})
        return {str(row[0]) for row in r.result_rows}

    def insert_quarantine_batch(
        self, rows: Sequence[SilverQuarantineEntry], *, replay_run_id: Optional[str] = None
    ) -> WriteReceipt:
        if not rows:
            return WriteReceipt((), (), ())
        self._guard_mode(replay=bool(replay_run_id))
        physical = QUARANTINE_REPLAY_TABLE if replay_run_id else QUARANTINE_TABLE
        cols = [f.name for f in fields(SilverQuarantineEntry)]
        data = [_row_values(r, cols) for r in rows]
        if replay_run_id:
            cols = cols + ["replay_run_id"]
            data = [row + [replay_run_id] for row in data]
        attempted = tuple(r.silver_quarantine_id for r in rows)
        self._write(physical, data, cols)
        return WriteReceipt(attempted, attempted, ())

    # -- offsets ------------------------------------------------------------

    def source_max_offset(self, stream: SourceStream) -> Optional[int]:
        sql = f"""
            SELECT max(offset) FROM {self.database}.{stream.source_table}
            WHERE topic={{topic:String}} AND partition={{part:Int32}}
        """
        r = self.client.query(
            sql, parameters={"topic": stream.topic, "part": int(stream.partition)}
        )
        if not r.result_rows or r.result_rows[0][0] is None:
            return None
        return int(r.result_rows[0][0])

    def verify_v1_schema(self, *, replay: bool = False) -> None:
        """Check the complete V1 table family before declaring worker readiness."""
        required = V1_TABLES | V1_REPLAY_TABLES
        result = self.client.query(
            "SELECT name FROM system.tables WHERE database={db:String} AND name IN {names:Array(String)}",
            parameters={"db": self.database, "names": sorted(required)},
        )
        found = {str(row[0]) for row in result.result_rows}
        missing = required - found
        if missing:
            raise SchemaMismatchError(f"Silver V1 tables missing: {sorted(missing)}")
        ddl = (Path(__file__).resolve().parents[1] / "migrations" /
               "008_create_silver_v1.sql").read_text(encoding="utf-8")
        ddl += (Path(__file__).resolve().parents[1] / "migrations" /
                "009_create_silver_analytics_v1.sql").read_text(encoding="utf-8")
        expected = {}
        for match in re.finditer(
                r"CREATE TABLE IF NOT EXISTS smart_traffic\.(\w+)\s*\(\s*(.*?)\s*\)\s*ENGINE",
                ddl, re.S):
            table, body = match.groups()
            expected[table] = {}
            for line in body.splitlines():
                column, column_type = line.strip().rstrip(",").split(None, 1)
                expected[table][column] = re.sub(r"\s+", "", column_type)
        if set(expected) != required:
            raise SchemaMismatchError("migration 008 table inventory differs from V1 runtime")
        result = self.client.query(
            "SELECT table,name,type FROM system.columns WHERE database={db:String} "
            "AND table IN {names:Array(String)}",
            parameters={"db": self.database, "names": sorted(required)},
        )
        actual = {table: {} for table in required}
        for table, column, column_type in result.result_rows:
            actual[str(table)][str(column)] = re.sub(r"\s+", "", str(column_type))
        if actual != expected:
            difference = sorted(table for table in required if actual[table] != expected[table])
            raise SchemaMismatchError(f"Silver V1 column/type mismatch: {difference}")

    def insert_v1_rows(self, table: str, rows: Sequence[Dict[str, Any]],
                       *, replay_run_id: Optional[str] = None) -> None:
        """Write frozen V1 rows through a static table allowlist."""
        from datetime import datetime, timezone
        if table not in V1_TABLES:
            raise InvalidTargetTableError(table)
        replay = replay_run_id is not None
        self._guard_mode(replay=replay)
        if not rows:
            return
        physical = table.replace("_v1", "_replay_v1") if replay else table
        columns = tuple(rows[0])
        if any(tuple(row) != columns for row in rows):
            raise ValueError("V1 batch columns differ")
        if replay and not replay_run_id:
            raise ValueError("replay run ID required")
        if replay:
            columns = ("replay_run_id",) + columns
        def cell(name: str, value: Any) -> Any:
            if name in {"created_at", "observed_at", "captured_at", "registry_updated_at"}:
                if isinstance(value, str):
                    value = datetime.fromisoformat(value.replace("Z", "+00:00"))
                # V1 physical timestamps are UTC. A driver can return a naive
                # UTC datetime, which would otherwise reinsert as local time.
                if isinstance(value, datetime) and value.tzinfo is None:
                    value = value.replace(tzinfo=timezone.utc)
            return value

        data = [([replay_run_id] if replay else []) +
                [cell(name, value) for name, value in row.items()] for row in rows]
        self.client.insert(f"{self.database}.{physical}", data, column_names=list(columns))

    def reconcile_v1_row(self, table: str, expected: Dict[str, Any],
                         *, replay_run_id: Optional[str] = None) -> bool:
        """Return false for missing; reject any conflicting same-key source content."""
        from datetime import datetime

        if table in FACT_TABLES:
            return self.reconcile_analytics_rows(table, [expected], replay_run_id=replay_run_id)[0]

        if table not in V1_TABLES:
            raise InvalidTargetTableError(table)
        replay = replay_run_id is not None
        self._guard_mode(replay=replay)
        physical = table.replace("_v1", "_replay_v1") if replay else table
        keys = (("replay_run_id",) if replay else ()) + V1_KEY_COLUMNS[table]
        expected_row = ({"replay_run_id": replay_run_id, **expected} if replay else expected)
        if not set(keys) <= set(expected_row):
            raise ValueError("V1 reconciliation key is incomplete")
        params: Dict[str, Any] = {}
        predicates = []
        for index, name in enumerate(keys):
            kind = ("DateTime64(6)" if name in {"created_at", "observed_at"}
                    else "UInt64" if name in {"run_generation", "bronze_semantic_revision",
                                           "semantic_revision", "invalidation_sequence"}
                    else "String")
            predicates.append(f"{name}={{k{index}:{kind}}}")
            value = expected_row[name]
            if kind == "DateTime64(6)" and isinstance(value, str):
                value = datetime.fromisoformat(value.replace("Z", "+00:00"))
            params[f"k{index}"] = value
        from de.feed_read_budget import evidence_query
        result = evidence_query(self.client,
            f"SELECT * FROM {self.database}.{physical} WHERE " + " AND ".join(predicates) +
            " LIMIT 1001", parameters=params)
        if len(result.result_rows) > 1000:
            raise FactBusinessKeyConflictError("excess physical V1 duplicates")

        for values in result.result_rows:
            self._verify_v1_reconciliation_content(table, dict(zip(result.column_names, values)), expected_row)
        return bool(result.result_rows)

    def _verify_v1_reconciliation_content(self, table, actual, expected):
        try:
            verify_v1_content(table, actual, expected)
        except FactBusinessKeyConflictError as exc:
            if (table not in {"silver_topology_dimension_v1", "silver_run_topology_binding_v1"}
                    or str(exc) != "V1 same-key content differs in: catalog_hash"):
                raise
            from de.silver.archive_resolver import ArchiveResolver

            proof = tuple(_normalize_v1_cell(name, row[name]) for row, name in (
                (actual, "catalog_hash"), (expected, "catalog_hash"), (expected, "topology_digest")))
            proofs = getattr(self, "_catalog_serialization_proofs", set())
            if proof not in proofs:
                resolver = ArchiveResolver(Path(self.settings.v1_archive_root))
                if not resolver.equivalent_catalog_serializations(*proof):
                    raise
                proofs.add(proof)
                self._catalog_serialization_proofs = proofs
            verify_v1_content(table, dict(actual, catalog_hash=expected["catalog_hash"]), expected)

    def reconcile_v1_rows_batch(self, requests, *, replay_run_id=None):
        """One bounded HTTP round trip; retain full-row, same-key verification.

        Analytics has additional logical-grain checks and keeps its own reader.
        The JSON transport includes every physical column and does not deduplicate
        physical rows, so conflicting retries and extra/missing columns still fail.
        """
        import json
        from datetime import datetime
        from de.feed_read_budget import evidence_query

        if not 1 <= len(requests) <= 64:
            raise ValueError('bounded V1 reconciliation batch required')
        self._guard_mode(replay=replay_run_id is not None)
        grouped, params = {}, {}
        for index, (table, expected) in enumerate(requests):
            if table not in V1_TABLES or table in ANALYTICS_TABLES:
                raise InvalidTargetTableError(table)
            row = ({'replay_run_id': replay_run_id, **expected} if replay_run_id is not None else expected)
            keys = (('replay_run_id',) if replay_run_id is not None else ()) + V1_KEY_COLUMNS[table]
            if not set(keys) <= set(row):
                raise ValueError('V1 reconciliation key is incomplete')
            terms = []
            for key in keys:
                kind = ('DateTime64(6)' if key in {'created_at', 'observed_at'} else
                        'UInt64' if key in {'run_generation', 'bronze_semantic_revision',
                                          'semantic_revision', 'invalidation_sequence'} else 'String')
                name = f'p{index}_{key}'
                value = row[key]
                if kind == 'DateTime64(6)' and isinstance(value, str):
                    value = datetime.fromisoformat(value.replace('Z', '+00:00'))
                params[name] = value
                terms.append(f'{key}={{{name}:{kind}}}')
            grouped.setdefault(table, []).append((index, row, keys, '(' + ' AND '.join(terms) + ')'))
        statements = []
        for table, entries in grouped.items():
            physical = table.replace('_v1', '_replay_v1') if replay_run_id is not None else table
            statements.append(f"(SELECT '{table}' AS target_table, "
                "formatRowNoNewline('JSONEachRow', *) AS row_json "
                f"FROM {self.database}.{physical} WHERE " + ' OR '.join(e[3] for e in entries) + ' LIMIT 1001)')
        result = evidence_query(self.client, ' UNION ALL '.join(statements), parameters=params,
                                settings={'output_format_json_quote_64bit_integers': 0,
                                          'output_format_json_quote_denormals': 1})
        found, counts = [False] * len(requests), {}
        for table, encoded in result.result_rows:
            table = _normalize_v1_cell('target_table', table)
            if table not in grouped:
                raise FactBusinessKeyConflictError('unexpected V1 table in reconciliation evidence')
            counts[table] = counts.get(table, 0) + 1
            if counts[table] > 1000:
                raise FactBusinessKeyConflictError('excess physical V1 duplicates in table batch')
            actual = json.loads(encoded)
            matches = [entry for entry in grouped[table] if all(
                _normalize_v1_cell(k, actual.get(k)) == _normalize_v1_cell(k, entry[1][k])
                for k in entry[2])]
            if not matches:
                raise FactBusinessKeyConflictError('unexpected V1 key in reconciliation evidence')
            for index, expected, _keys, _predicate in matches:
                self._verify_v1_reconciliation_content(table, actual, expected)
                found[index] = True
        return found

    def reconcile_analytics_rows(self, table, rows, *, replay_run_id=None):
        """Bounded batch lookup also detects record-ID and logical-grain conflicts."""
        if table not in FACT_TABLES or not 1 <= len(rows) <= 100:
            raise ValueError("invalid analytics reconciliation batch")
        self._guard_mode(replay=replay_run_id is not None)
        shared = {k: rows[0][k] for k in ("namespace", "simulation_run_id")}
        if any(row[k] != v for row in rows for k, v in shared.items()):
            raise ValueError("analytics batch spans runs")
        for i, row in enumerate(rows):
            for previous in rows[:i]:
                if previous["family"] == row["family"] and (previous["record_id"] == row["record_id"] or
                    previous["logical_key"] == row["logical_key"]) and previous["record_hash"] != row["record_hash"]:
                    raise FactBusinessKeyConflictError("analytics batch contains conflicting logical measurements")
        physical = table.replace("_v1", "_replay_v1") if replay_run_id is not None else table
        predicate = "namespace={namespace:String} AND simulation_run_id={simulation_run_id:String} "
        params = dict(shared, ids=[r["record_id"] for r in rows], keys=[r["logical_key"] for r in rows])
        if replay_run_id is not None:
            predicate += "AND replay_run_id={replay:String} "
            params["replay"] = replay_run_id
        result = self.client.query(f"SELECT * FROM {self.database}.{physical} WHERE " + predicate +
            "AND (record_id IN {ids:Array(String)} OR logical_key IN {keys:Array(String)})", parameters=params)
        actual = [{name: _normalize_v1_cell(name, value) for name, value in zip(result.column_names, values)}
                  for values in result.result_rows]
        found = []
        for row in rows:
            matching = [r for r in actual if r["family"] == row["family"] and
                        (r["record_id"] == row["record_id"] or r["logical_key"] == row["logical_key"])]
            if any(r["record_hash"] != row["record_hash"] or r["record_id"] != row["record_id"] or
                   r["record_json"] != row["record_json"] for r in matching):
                raise FactBusinessKeyConflictError("conflicting analytics record identity or logical grain")
            owned = [r for r in matching if r["event_id"] == row["event_id"] and
                     r["bronze_semantic_revision"] == row["bronze_semantic_revision"]]
            for actual_row in owned:
                verify_v1_content(table, actual_row, row)
            found.append(bool(owned))
        return found

    def _analytics_parents(self, run_id):
        """Use existing Bronze authority and Silver obligations, both SELECT-only."""
        import sqlite3
        from contextlib import closing
        from de.bronze.checkpoint_store import V1SemanticReader
        valid = []
        with closing(V1SemanticReader(Path(self.settings.v1_bronze_path))) as bronze, closing(sqlite3.connect(
                Path(self.settings.checkpoint_path).resolve().as_uri() + "?mode=ro", uri=True,
                isolation_level=None)) as silver:
            silver.execute("PRAGMA query_only=ON")
            after = ("", 0)
            while True:
                sources = self.client.query(f"SELECT event_id,bronze_semantic_revision,analytics_batch_sequence,terminal_json,bronze_change_sequence "
                    f",carrier_simulation_time FROM {self.database}.silver_analytics_valid_sources_v1 WHERE namespace={{ns:String}} "
                    "AND simulation_run_id={run:String} AND (toString(event_id),bronze_semantic_revision)>({eid:String},{rev:UInt64}) "
                    "ORDER BY event_id,bronze_semantic_revision LIMIT 1000",
                    parameters=dict(ns=self.settings.v1_source_namespace, run=run_id, eid=after[0], rev=after[1]))
                for eid, revision, seq, terminal, change_sequence, carrier_time in sources.result_rows:
                    eid = _normalize_v1_cell("event_id", eid)
                    current = bronze.current(self.settings.v1_source_namespace, eid)
                    confirmed = silver.execute("SELECT 1 FROM silver_v1_obligation parent WHERE namespace=? AND source_kind='changes' "
                        "AND source_sequence=? AND target_table=? AND event_id=? AND status='RECONCILED' "
                        "AND NOT EXISTS (SELECT 1 FROM silver_v1_obligation child WHERE child.namespace=parent.namespace "
                        "AND child.source_kind=parent.source_kind AND child.source_sequence=parent.source_sequence "
                        "AND child.status!='RECONCILED' AND child.target_table IN (" +
                        ','.join('?' for _ in ANALYTICS_TABLES) + ')) LIMIT 1',
                        (self.settings.namespace, change_sequence, SOURCE_TABLE, eid, *sorted(ANALYTICS_TABLES))).fetchone()
                    if current is not None and current["state"] == "ACCEPTED" and current["revision"] == revision and confirmed:
                        valid.append(dict(event_id=eid, revision=revision, sequence=seq,
                                          terminal=terminal, carrier_time=float(carrier_time)))
                    after = (eid, revision)
                if len(sources.result_rows) < 1000:
                    break
        return valid

    def analytics_progress(self, run_id, *, parents=None):
        """A nonterminal source boundary; never pretends terminal capture is complete.

        Only acknowledged, Bronze-valid batches in an unbroken sequence are used.
        Carrier time identifies the source boundary; delayed signal closures and
        other measurement gaps retain the existing metric coverage/PARTIAL rules.
        """
        from de.silver.analytics import contiguous_parents
        import json
        import math
        prefix = contiguous_parents(self._analytics_parents(run_id) if parents is None else parents)
        if not prefix:
            return dict(status='WAITING_FOR_SILVER', parents=[], safe_time=0., through_batch=0)
        times = [p.get('carrier_time') for p in prefix]
        if any(not isinstance(t, (float, int)) or not math.isfinite(t) or t < 0 for t in times):
            raise ValueError('INVALID_ANALYTICS_CARRIER_TIME')
        if any(a > b for a, b in zip(times, times[1:])):
            raise ValueError('REGRESSING_ANALYTICS_CARRIER_TIME')
        # Several messages can drain one capture. Seeing a later capture proves
        # the previous capture's whole message group is present. The final empty
        # terminal marker is the equivalent proof for the last capture group.
        terminal = json.loads(prefix[-1]['terminal']) if prefix[-1].get('terminal') not in (None, 'null') else None
        if terminal:
            safe_time = terminal['actual_cutoff']
        else:
            prefix = [p for p in prefix if p['carrier_time'] < times[-1]]
            safe_time = prefix[-1]['carrier_time'] if prefix else 0.
        return dict(status='PREFIX_ACKNOWLEDGED' if prefix else 'WAITING_FOR_SILVER',
                    parents=prefix, safe_time=safe_time,
                    through_batch=prefix[-1]['sequence'] if prefix else 0, terminal_complete=False)

    def read_analytics(self, run_id, family, *, start=None, end=None, limit=1000,
                       after=None, parents=None, overlap=False):
        """Canonical measurement rows for Gold; no KPI or snapshot bundle built."""
        from de.silver.analytics import FAMILY_TABLES
        if family not in FAMILY_TABLES or not 1 <= limit <= 10000:
            raise ValueError("bounded analytics family read required")
        parents = self._analytics_parents(run_id) if parents is None else parents
        ids = [p["event_id"] for p in parents]
        view = FAMILY_TABLES[family].replace("_fact_v1", "_v1")
        params = dict(ns=self.settings.v1_source_namespace, run=run_id, family=family, ids=ids, limit=limit)
        predicate = "namespace={ns:String} AND simulation_run_id={run:String} AND family={family:String} "
        predicate += "AND hasAny(supporting_event_ids,{ids:Array(String)})"
        if start is not None:
            predicate += (" AND end_time>{start:Float64}" if overlap and family == "signal_intervals"
                          else " AND measurement_time>={start:Float64}")
            params["start"] = start
        if end is not None:
            predicate += (" AND start_time<{end:Float64}" if overlap and family == "signal_intervals"
                          else " AND measurement_time<{end:Float64}")
            params["end"] = end
        if after is not None:
            predicate += " AND (measurement_time,toString(record_id))>({after_time:Float64},{after_id:String})"
            params.update(after_time=after[0], after_id=after[1])
        result = self.client.query(f"SELECT * FROM {self.database}.{view} WHERE " + predicate +
                                  " ORDER BY measurement_time,record_id LIMIT {limit:UInt64}", parameters=params)
        rows = [{name: ([_normalize_v1_cell("event_id", eid) for eid in value]
                        if name == "supporting_event_ids" else _normalize_v1_cell(name, value))
                 for name, value in zip(result.column_names, row)} for row in result.result_rows]
        for row in rows:
            support = sorted(set(row["supporting_event_ids"]) & set(ids))
            if row["event_id"] not in support:
                # An authority invalidation may precede its CH mirror. Keep a
                # record supported by another parent, and return valid lineage.
                actual = self.client.query(f"SELECT * FROM {self.database}.{FAMILY_TABLES[family]} "
                    "WHERE namespace={ns:String} AND simulation_run_id={run:String} AND family={family:String} "
                    "AND record_id={id:String} AND event_id IN {support:Array(String)} ORDER BY event_id LIMIT 1",
                    parameters=dict(ns=self.settings.v1_source_namespace, run=run_id, family=family,
                                    id=row["record_id"], support=support))
                if not actual.result_rows:
                    raise RetryableRepositoryError("analytics parent support changed during read")
                replacement = {k: _normalize_v1_cell(k, v) for k, v in zip(actual.column_names, actual.result_rows[0])}
                if replacement["record_hash"] != row["record_hash"]:
                    raise FactBusinessKeyConflictError("analytics supporting parent content differs")
                row.update(replacement)
            row["supporting_event_ids"] = support
        return rows

    def iter_analytics(self, run_id, family, *, start=None, end=None, batch_size=1000,
                       parents=None, overlap=False):
        """Stable keyset: exhaust every timestamp, keeping one bounded page in RAM.

        A caller materializing a run captures parents once and revalidates them
        before publication. Metadata is retained; full-run measurements are not.
        """
        parents = self._analytics_parents(run_id) if parents is None else parents
        after = None
        while True:
            rows = self.read_analytics(run_id, family, start=start, end=end, limit=batch_size,
                                       after=after, parents=parents, overlap=overlap)
            if not rows:
                return
            for row in rows:
                yield row
            after = (rows[-1]["measurement_time"], rows[-1]["record_id"])
            if len(rows) < batch_size:
                return

    def analytics_completeness(self, run_id, *, parents=None):
        """Compare distinct valid measurements with the existing terminal marker."""
        import json
        from de.silver.analytics import FAMILY_TABLES
        parents = self._analytics_parents(run_id) if parents is None else parents
        ids = [p["event_id"] for p in parents]
        counts = {}
        for family, table in FAMILY_TABLES.items():
            if family == "terminal":
                continue
            result = self.client.query(f"SELECT count() FROM {self.database}.{table.replace('_fact_v1', '_v1')} "
                "WHERE namespace={ns:String} AND simulation_run_id={run:String} AND family={family:String} "
                "AND hasAny(supporting_event_ids,{ids:Array(String)})",
                parameters=dict(ns=self.settings.v1_source_namespace, run=run_id, family=family, ids=ids))
            counts[family] = int(result.result_rows[0][0])
        markers = {p["terminal"] for p in parents if p["terminal"] != "null"}
        marker = json.loads(next(iter(markers))) if len(markers) == 1 else None
        expected = marker["expected_record_counts"] if marker else None
        sequences = {p["sequence"] for p in parents}
        prefix = bool(marker and sequences == set(range(1, marker["last_batch_sequence"] + 1)))
        complete = bool(marker and prefix and counts == expected and marker["source_capture_complete"]
                        and not marker["collection_errors"])
        return dict(run_id=run_id, status="COMPLETE" if complete else "INCOMPLETE", marker_exists=bool(marker),
            actual_counts=counts, expected_counts=expected, batch_prefix_complete=prefix,
            actual_cutoff=marker["actual_cutoff"] if marker else None,
            source_capture_complete=marker["source_capture_complete"] if marker else None,
            collection_errors=marker["collection_errors"] if marker else None,
            quality_event_count=counts["quality_events"],
            measurement_quality="HAS_QUALITY_EVENTS" if counts["quality_events"] else "NO_REPORTED_QUALITY_EVENTS")

    def reconcile_v1_directions(self, table: str, rows: Sequence[Dict[str, Any]],
                                *, replay_run_id: Optional[str] = None) -> list[bool]:
        """Reconcile a bounded set of direction keys with one exact event identity."""
        if table not in V1_DIRECTION_TABLES or not 1 <= len(rows) <= V1_DIRECTION_BATCH_LIMIT:
            raise ValueError("invalid V1 directional reconciliation batch")
        replay = replay_run_id is not None
        self._guard_mode(replay=replay)
        keys = tuple(key for key in V1_KEY_COLUMNS[table] if key != "source_direction")
        shared = {key: rows[0][key] for key in keys}
        if any(row[key] != value for row in rows for key, value in shared.items()):
            raise ValueError("directional batch spans different event identities")
        expected = {row["source_direction"]: row for row in rows}
        if len(expected) != len(rows):
            raise ValueError("duplicate direction key in frozen batch")
        predicates = [
            key + "={" + key + (":UInt64}" if key == "bronze_semantic_revision" else ":String}")
            for key in keys
        ]
        params = dict(shared, directions=list(expected))
        predicates.append("source_direction IN {directions:Array(String)}")
        physical = table
        if replay:
            physical = table.replace("_v1", "_replay_v1")
            predicates.append("replay_run_id={replay_run_id:String}")
            params["replay_run_id"] = replay_run_id
        from de.feed_read_budget import evidence_query
        result = evidence_query(self.client, f"SELECT * FROM {self.database}.{physical} WHERE "
                                + " AND ".join(predicates) + " LIMIT 1001", parameters=params)
        if len(result.result_rows) > 1000:
            raise FactBusinessKeyConflictError("excess physical V1 duplicates in directional batch")
        found = set()
        for values in result.result_rows:
            actual = dict(zip(result.column_names, values))
            direction = _normalize_v1_cell("source_direction", actual.get("source_direction"))
            if direction not in expected:
                raise FactBusinessKeyConflictError("unexpected V1 direction in reconciliation evidence")
            row = expected[direction]
            verify_v1_content(table, actual, {"replay_run_id": replay_run_id, **row} if replay else row)
            found.add(direction)
        return [row["source_direction"] in found for row in rows]

    def fetch_v1_event_rows(self, table: str, run_id: str, digest: str,
                            event_id: str) -> List[Dict[str, Any]]:
        """Bounded physical fact read; callers deduplicate by logical identity."""
        if table not in {
            "silver_traffic_observation_fact_v1", "silver_signal_state_fact_v1",
            "silver_intersection_state_fact_v1",
        }:
            raise InvalidTargetTableError(table)
        from de.feed_read_budget import evidence_query
        result = evidence_query(self.client,
            f"SELECT * FROM {self.database}.{table} WHERE "
            "simulation_run_id={run:String} AND topology_digest={digest:String} "
            "AND event_id={event:String} LIMIT 1001",
            parameters={"run": run_id, "digest": digest, "event": event_id})
        if len(result.result_rows) > 1000:
            raise FactBusinessKeyConflictError("V1 physical event row bound exceeded")
        return [{name: (value.decode("utf-8").rstrip("\x00") if isinstance(value, bytes) else value)
                 for name, value in zip(result.column_names, values)}
                for values in result.result_rows]
