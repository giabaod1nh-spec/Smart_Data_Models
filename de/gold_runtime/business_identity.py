"""Canonical immutable Business identity; legacy v1 encoding is preserved."""

from de.silver.incremental_contract import canonical_hash
import re

COMPUTATION_VERSION = "clickhouse_gold_v1"
PRESSURE_MODES = frozenset(("sql_decimal_v1", "python_decimal_v1", "disabled_v1"))


def validate_mode(mode, pressure_enabled):
    if type(pressure_enabled) is not bool or mode not in PRESSURE_MODES or (mode == "disabled_v1") == pressure_enabled:
        raise ValueError("Pressure mode differs from the sealed definition")
    return mode


def obligation_identity(namespace, row):
    version = row["identity_version"] if "identity_version" in row.keys() else 1
    parts = [namespace, row["binding_id"], row["window_id"], row["generation"],
             row["work_id"], row["input_hash"], row["definition_set"],
             row["source_semantics"], row["coverage_policy"], row["population_digest"], row["metadata_digest"]]
    if version == 1:
        return canonical_hash(["stage-a-obligation-v1", *parts, 1])
    if version != 2 or row["computation_version"] != COMPUTATION_VERSION:
        raise ValueError("Unsupported Business computation identity")
    if row["pressure_compute_mode"] not in PRESSURE_MODES:
        raise ValueError("Invalid pinned Pressure mode")
    seal = row["sealed_input_hash"]
    if not isinstance(seal, str) or not re.fullmatch(r'[0-9a-f]{64}',seal):
        raise ValueError("Invalid sealed input hash")
    return canonical_hash(["stage-a-obligation-v2", *parts, row["computation_version"], seal, 1])


def verified_input_identity(obligation_id, sealed_input_hash):
    return canonical_hash(["gold-verified-input-v1", obligation_id, COMPUTATION_VERSION, sealed_input_hash])
