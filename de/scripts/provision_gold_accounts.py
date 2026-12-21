"""Provision local Gold service accounts after the analytical migrations."""
from __future__ import annotations

import os
import re

import clickhouse_connect


def _identifier(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
        raise ValueError("Invalid ClickHouse account or database identifier")
    return f"`{value}`"


def provision(settings) -> None:
    database = _identifier(settings.clickhouse_database)
    accounts = (
        ("GOLD_SOURCE_CLICKHOUSE", "gold_core_reader", "source"),
        ("GOLD_ANALYTICS_WRITER", "gold_analytics_writer", "writer"),
        ("GOLD_SERVING_CLICKHOUSE", "gold_dashboard_reader", "serving"),
    )
    client = clickhouse_connect.get_client(
        host=settings.clickhouse_host, port=settings.clickhouse_port,
        username=settings.clickhouse_user, password=settings.clickhouse_password,
        secure=settings.clickhouse_secure,
    )
    try:
        tables = [row[0] for row in client.query(f"SHOW TABLES FROM {database}").result_rows]
        for prefix, default_user, role in accounts:
            user = _identifier(os.environ.get(prefix + "_USER", default_user))
            password = os.environ.get(prefix + "_PASSWORD", "")
            # IF NOT EXISTS preserves credentials on subsequent migrations.
            client.command(
                f"CREATE USER IF NOT EXISTS {user} IDENTIFIED WITH sha256_password BY {{password:String}}",
                parameters={"password": password},
            )
            for table in tables:
                silver = table.startswith("silver_")
                gold = table.startswith("gold_")
                # The canonical Silver feed verifies original Bronze evidence.
                bronze_evidence = table in (
                    'bronze_observations_v1', 'bronze_delivery_dispositions_v1',
                    'bronze_invalidations_v1', 'bronze_conflict_evidence_v1',
                )
                if (role == "source" and (silver or bronze_evidence)) or (role == "serving" and (silver or gold)) or (
                    role == "writer" and (gold or silver)
                ):
                    privileges = "SELECT, INSERT" if role == "writer" and table in (
                        'gold_analytics_rows_v1', 'gold_analytics_publications_v1'
                    ) else "SELECT"
                    if role == "writer" and table == "gold_los23_studies_v1":
                        privileges = "SELECT, INSERT(study_id, payload)"
                    client.command(f"GRANT {privileges} ON {database}.{_identifier(table)} TO {user}")
    finally:
        client.close()
