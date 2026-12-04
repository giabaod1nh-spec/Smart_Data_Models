"""V1-only durable boundary: successful Phase 2 cycles to frozen Outbox rows."""
from __future__ import annotations

import copy
import json
import os
import time
from dataclasses import dataclass, replace
from pathlib import Path

from contracts.topology.v1_digest import topology_digest
from contracts.traffic_observation import (
    TOPIC, canonical_json, observation_key, validate_observation, build_observation, is_analytics_only,
)
from integration.kafka.durable_publisher import DurableKafkaPublisher
from integration.kafka.outbox_schema import EVENT_KIND_OBSERVATION_V1
from integration.kafka.outbox_store import OutboxRow, V1AppendResult
from runtime.active_run_registry import ActiveRunRegistry
from runtime.run_manifest import read_verified_v1_manifest


class InvalidV1CycleError(ValueError):
    """A sampling result is incomplete or inconsistent before persistence."""


@dataclass(frozen=True)
class FrozenV1Cycle:
    run_id: str
    cycle_sequence: int
    rows: tuple[OutboxRow, ...]


class V1DurablePublisher(DurableKafkaPublisher):
    """Reuses the existing Outbox worker without any V2 event construction."""

    def __init__(self, *, db_path: Path, **kwargs) -> None:
        self.analytics_message_bytes = int(kwargs.pop("analytics_message_bytes",
            os.getenv("V1_ANALYTICS_MESSAGE_BYTES", "750000")))
        self.runtime_owner_id = kwargs.pop("runtime_owner_id", None)
        if not 2048 <= self.analytics_message_bytes <= 900000:
            raise ValueError("analytics message budget must be 2048..900000 bytes")
        if kwargs.pop("topic", TOPIC) != TOPIC:
            raise ValueError(f"V1 publisher requires topic {TOPIC}")
        super().__init__(db_path=db_path, topic=TOPIC, **kwargs)
        self._last_consumed_sequence = 0
        self.v1_inserted_total = 0
        self.v1_reused_total = 0

    def append_cycle(self, *args, **kwargs) -> int:
        raise RuntimeError("V2 entity publishing is unavailable in V1 mode")

    def append_observation_cycle(self, *args, **kwargs) -> int:
        raise RuntimeError("use freeze_cycle and persist_frozen for V1 observations")

    def freeze_cycle(self, result, *, manifest_path: Path, context, registry: ActiveRunRegistry) -> FrozenV1Cycle:
        """Validate run package and serialize each complete envelope exactly once."""
        if result is None or not result.success or result.snapshot is None:
            raise InvalidV1CycleError("V1 result is not a successful sampling cycle")
        snap = result.snapshot
        if result.cycle_sequence <= self._last_consumed_sequence:
            raise InvalidV1CycleError("V1 sampling sequence already consumed")
        if snap.cycle_sequence != result.cycle_sequence or snap.cycle_sequence < 1:
            raise InvalidV1CycleError("V1 cycle sequence mismatch")
        if context is None or not context.archive_ready or snap.simulation_run_id != context.simulation_run_id:
            raise InvalidV1CycleError("V1 run context is unavailable or inconsistent")
        try:
            archived = json.loads(context.archive_path.read_text(encoding="utf-8"))
            if topology_digest(archived) != context.topology_digest or archived != context.catalog:
                raise ValueError("archived V1 catalog changed after startup")
            manifest = read_verified_v1_manifest(
                manifest_path, run_id=snap.simulation_run_id,
                topology_digest=context.topology_digest,
                participants=tuple(item.intersection_id for item in snap.intersections),
                generation=int(json.loads(manifest_path.read_text(encoding="utf-8"))["runGeneration"]),
            )
            registry.assert_publishable(manifest, runtime_owner_id=self.runtime_owner_id)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise InvalidV1CycleError(f"V1 run package is not ready: {exc}") from exc
        participants = tuple(manifest["participatingIntersectionIds"])
        if not participants or len(set(participants)) != len(participants):
            raise InvalidV1CycleError("invalid V1 participant set")
        if snap.topology_digest != context.topology_digest:
            raise InvalidV1CycleError("snapshot topology digest mismatch")
        supplemental = bool(result.observations) and all(is_analytics_only(e) for e in result.observations)
        if not supplemental and len(result.observations) != len(participants):
            raise InvalidV1CycleError("incomplete V1 observation cycle")
        events = [copy.deepcopy(event) for event in result.observations]
        nodes = [event.get("intersectionId") for event in events]
        invalid_nodes = nodes != [min(participants)] if supplemental else set(nodes) != set(participants)
        if len(nodes) != len(set(nodes)) or invalid_nodes:
            raise InvalidV1CycleError("V1 observations do not cover participants exactly once")
        if tuple(item.intersection_id for item in snap.intersections) != participants:
            raise InvalidV1CycleError("snapshot participants differ from manifest")
        rows = []
        for index, event in enumerate(events):
            try:
                validate_observation(event)
                analytics = event["payload"].get("analytics")
                if analytics is not None and analytics["owner_intersection_id"] != min(participants):
                    raise ValueError("analytics owner differs from stable participant owner")
                if (
                    event["simulationRunId"] != snap.simulation_run_id
                    or event["cycleSequence"] != snap.cycle_sequence
                    or event["simulationStep"] != snap.simulation_step
                    or event["simulationTimeSeconds"] != snap.simulation_time_seconds
                    or event["capturedAt"] != snap.captured_at
                    or event["topologyDigest"] != snap.topology_digest
                ):
                    raise ValueError("event envelope differs from canonical cycle")
                tls = archived["node_to_tls"][event["intersectionId"]]
                expected_directions = set(archived["approach_edges"][tls])
                if set(event["payload"]["directions"]) != expected_directions:
                    raise ValueError("event approaches differ from archived catalog")
                serialized = canonical_json(event)
            except (ValueError, KeyError, TypeError) as exc:
                raise InvalidV1CycleError(f"invalid V1 observation: {exc}") from exc
            rows.append(OutboxRow(
                event_id=event["eventId"],
                simulation_run_id=snap.simulation_run_id,
                cycle_sequence=snap.cycle_sequence,
                entity_sequence=index,
                event_key=observation_key(event),
                topic=TOPIC,
                payload_json=serialized,
                payload_hash=event["payloadHash"],
                event_kind=EVENT_KIND_OBSERVATION_V1,
            ))
        if len({row.event_id for row in rows}) != len(rows):
            raise InvalidV1CycleError("duplicate event IDs within V1 cycle")
        self._last_consumed_sequence = result.cycle_sequence
        return FrozenV1Cycle(snap.simulation_run_id, snap.cycle_sequence, tuple(rows))

    def persist_frozen(self, cycle: FrozenV1Cycle) -> V1AppendResult:
        if self.is_faulted:
            from integration.kafka.outbox_store import OutboxAppendError

            raise OutboxAppendError("V1 publisher is faulted")
        result = self.store.append_v1_cycle(cycle.rows)
        self.cycles_outboxed += 1
        self.last_append_ms = result.duration_ms
        self.v1_inserted_total += result.inserted
        self.v1_reused_total += result.reused_pending + result.already_delivered
        return result

    def _commit(self, frozen):
        """Same frozen bytes across existing transient Outbox retries."""
        from integration.kafka.outbox_store import OutboxTransientError
        for attempt in range(3):
            try:
                return self.persist_frozen(frozen)
            except OutboxTransientError:
                if attempt == 2:
                    raise
                time.sleep(.1 * (attempt + 1))

    def persist_measurements(self, backend, result=None, *, terminal=False):
        """One simulation-thread buffer, existing cycle identities and Outbox TX.

        A supplemental observation reuses the last captured snapshot metadata;
        it does not claim a new physical capture or advance SUMO.
        """
        from observation.canonical_cycle import V1CycleResult
        analytics = backend.analytics
        if analytics is None or not analytics.outbox_mode:
            raise ValueError("transport requires the opt-in analytics Outbox buffer")
        base = result or getattr(backend, "_last_successful_v1_cycle", None) or backend.last_v1_cycle
        if base is None or not base.success:
            raise InvalidV1CycleError("no captured snapshot for analytics transport")
        accumulator = analytics.accumulator
        owner = min(backend._v1_participating_nodes)
        source = next(e for e in base.observations if e["intersectionId"] == owner)
        primary = result is not None
        marker_pending = terminal
        while primary or accumulator.count or marker_pending:
            if primary:
                sequence = base.cycle_sequence
            else:
                backend._observation_seq += 1
                sequence = backend._observation_seq
            families = {("trip_outcomes" if name == "trips" else name): [] for name in accumulator.records}
            block = dict(version=1, measurement_profile="tccs-source-v1", scope="NETWORK",
                         owner_intersection_id=owner, snapshot_role="PRIMARY" if primary else "DRAIN",
                         batch_sequence=accumulator.sequence + 1, **families)
            def build():
                return build_observation(source["payload"], cycle_sequence=sequence,
                    simulation_step=source["simulationStep"], captured_at=source["capturedAt"],
                    topology_digest=source["topologyDigest"], analytics=block)
            overhead = len(canonical_json(build()).encode("utf-8"))
            budget = self.analytics_message_bytes - overhead
            if budget < 0:
                raise ValueError("captured snapshot exceeds analytics message budget")
            prefixes = {name: [] for name in accumulator.records}
            used = 0
            for family, rows in accumulator.records.items():
                for record in rows:
                    size = len(canonical_json(record).encode("utf-8")) + 1
                    if used + size > budget:
                        break
                    prefixes[family].append(record)
                    families["trip_outcomes" if family == "trips" else family].append(record)
                    used += size
            selected = sum(map(len, prefixes.values()))
            if accumulator.count and selected == 0:
                raise ValueError("single analytics record exceeds message budget")
            # Terminal marker is a separate, empty DRAIN after all records commit.
            marker = not primary and not accumulator.count and marker_pending
            if marker:
                block["terminal"] = dict(run_id=backend.simulation_run_id, actual_cutoff=analytics.time,
                    last_batch_sequence=block["batch_sequence"],
                    expected_record_counts={"trip_outcomes" if k == "trips" else k: accumulator.totals[k]
                                            for k in accumulator.records},
                    source_capture_complete=analytics.source_complete and not accumulator.overflow,
                    collection_errors=list(analytics.collection_errors))
            event = build()
            if len(canonical_json(event).encode("utf-8")) > self.analytics_message_bytes:
                raise ValueError("serialized analytics observation exceeds message budget")
            events = tuple(event if e["intersectionId"] == owner else e for e in base.observations) if primary else (event,)
            snapshot = replace(base.snapshot, cycle_sequence=sequence)
            cycle = V1CycleResult(sequence, snapshot, events)
            frozen = self.freeze_cycle(cycle,
                manifest_path=backend.run_manifest_path,
                context=backend.v1_topology_context, registry=backend.v1_run_registry)
            self._commit(frozen)
            accumulator.acknowledge(prefixes)
            backend.v1_successful_cycle_count += 1
            primary = False
            if marker:
                marker_pending = False

    def health(self) -> dict:
        result = super().health()
        result.update({
            "v1_last_consumed_sequence": self._last_consumed_sequence,
            "v1_inserted_total": self.v1_inserted_total,
            "v1_reused_total": self.v1_reused_total,
        })
        return result

    def stop(self, flush_timeout_sec: float = 10.0) -> dict:
        # The last analytics/terminal row may still be OUTBOXED rather than in
        # librdkafka. Let the existing worker dispatch it before stopping that
        # worker; producer.flush() alone cannot flush rows still in SQLite.
        deadline = time.monotonic() + max(0, flush_timeout_sec)
        while self._worker is not None and time.monotonic() < deadline:
            health = self.health()
            if not health["outbox_pending_rows"] or self.is_faulted:
                break
            if not self._worker.health()["worker_alive"]:
                break
            time.sleep(min(.05, max(0, deadline-time.monotonic())))
        return super().stop(flush_timeout_sec=max(0, deadline-time.monotonic()))
