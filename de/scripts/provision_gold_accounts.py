"""Provision the local V1 Gold accounts after migrations 008–010."""
from __future__ import annotations

import hashlib
import os
import re

from de.silver.analytics import FACT_TABLES, SOURCE_TABLE


# ClickHouse views may execute with the caller's privileges.
SOURCE_DEPS = {
    SOURCE_TABLE, "silver_event_validity_v1", "silver_invalidation_v1",
    "silver_analytics_valid_sources_v1",
}
# The canonical Silver reader verifies each bundle against its Bronze delivery.
SOURCE_READS = SOURCE_DEPS | FACT_TABLES | {
    "bronze_observations_v1", "bronze_delivery_dispositions_v1",
    "silver_intersection_state_fact_v1", "silver_traffic_observation_fact_v1",
    "silver_signal_state_fact_v1",
} | {
    name.replace("_fact_v1", "_v1") for name in FACT_TABLES
}
OUTPUTS = {"gold_analytics_rows_v1", "gold_analytics_publications_v1"}
RESULT_READS = SOURCE_DEPS | OUTPUTS | {
    "gold_analytics_logical_rows_v1", "gold_analytics_current_publication_v1",
    "gold_analytics_source_signatures_v1", "gold_analytics_result_signatures_v1",
    "gold_analytics_publication_status_v1", "gold_analytics_published_v1",
    "gold_lane_metrics", "gold_movement_metrics", "gold_direction_metrics",
    "gold_intersection_metrics", "gold_network_metrics", "gold_run_metrics",
    "gold_run_catalog",
}


def account_statements(settings):
    database = settings.clickhouse_database
    if database != "smart_traffic":
        raise ValueError("Gold migrations target smart_traffic")
    used = {"default", settings.clickhouse_user}
    statements = []
    for prefix, default, reads, writes in (
        ("GOLD_SOURCE_CLICKHOUSE", "gold_core_reader", SOURCE_READS, ()),
        ("GOLD_ANALYTICS_WRITER", "gold_analytics_writer", RESULT_READS, OUTPUTS),
        ("GOLD_SERVING_CLICKHOUSE", "gold_dashboard_reader", RESULT_READS, ()),
    ):
        user = os.getenv(prefix + "_USER") or default
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", user) or user in used:
            raise ValueError(f"{prefix}_USER must be a distinct, valid runtime account")
        used.add(user)
        password = os.getenv(prefix + "_PASSWORD", "")
        auth = "no_password"
        if password:
            digest = hashlib.sha256(password.encode()).hexdigest()
            auth = f"sha256_hash BY '{digest}'"
        statements.append(f"CREATE USER IF NOT EXISTS `{user}` IDENTIFIED WITH {auth}")
        for permission, tables in (("SELECT", reads), ("INSERT", writes)):
            for table in sorted(tables):
                statements.append(f"GRANT {permission} ON {database}.{table} TO `{user}`")
    return statements


def provision(settings):
    from de.kafka_raw.clickhouse_repository import ClickHouseRawRepository

    statements = account_statements(settings)
    repository = ClickHouseRawRepository(settings)
    repository.connect()
    try:
        for statement in statements:
            repository.client.command(statement)
    finally:
        repository.close()
