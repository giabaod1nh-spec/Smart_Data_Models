"""Regression tests for the local V1 Compose stack and Gold migration."""
import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from de.scripts.provision_gold_accounts import account_statements


SETTINGS = SimpleNamespace(clickhouse_database="smart_traffic", clickhouse_user="default")


def test_pipeline_waits_for_each_upstream_service():
    path = Path(__file__).resolve().parents[1] / "docker-compose.yml"
    services = yaml.safe_load(path.read_text())["services"]
    for downstream, upstream in (
        ("de-bronze-v1", "de-kafka-raw-v1"),
        ("de-silver-processor", "de-bronze-v1"),
        ("de-gold-runtime", "de-silver-processor"),
    ):
        service = services[downstream]
        assert service["depends_on"][upstream]["condition"] == "service_healthy"
        assert set(service["profiles"]) <= set(services[upstream]["profiles"])
    assert "start_period" in services["de-bronze-v1"]["healthcheck"]
    assert "--provision-gold-accounts" in services["de-migrate-v1-gold"]["command"]


@pytest.fixture
def gold_env(monkeypatch):
    for prefix in ("GOLD_SOURCE_CLICKHOUSE", "GOLD_ANALYTICS_WRITER", "GOLD_SERVING_CLICKHOUSE"):
        for suffix in ("_USER", "_PASSWORD"):
            monkeypatch.delenv(prefix + suffix, raising=False)
    return monkeypatch


def test_gold_grants_are_scoped_and_repeatable(gold_env):
    sql = account_statements(SETTINGS)
    assert sum(s.startswith("CREATE USER IF NOT EXISTS") for s in sql) == 3
    assert all(s.startswith(("CREATE USER IF NOT EXISTS", "GRANT SELECT", "GRANT INSERT"))
               and "*" not in s for s in sql)
    assert {s for s in sql if s.startswith("GRANT INSERT")} == {
        "GRANT INSERT ON smart_traffic.gold_analytics_rows_v1 TO `gold_analytics_writer`",
        "GRANT INSERT ON smart_traffic.gold_analytics_publications_v1 TO `gold_analytics_writer`",
    }
    for table in ("bronze_observations_v1", "bronze_delivery_dispositions_v1",
                  "silver_intersection_state_fact_v1", "silver_traffic_observation_fact_v1",
                  "silver_signal_state_fact_v1", "silver_lane_sample_v1"):
        assert f"GRANT SELECT ON smart_traffic.{table} TO `gold_core_reader`" in sql
    assert "GRANT SELECT ON smart_traffic.gold_run_catalog TO `gold_dashboard_reader`" in sql


def test_custom_password_is_hashed_before_sending_sql(gold_env):
    gold_env.setenv("GOLD_SERVING_CLICKHOUSE_USER", "dashboard-local")
    password = "test'pass"
    gold_env.setenv("GOLD_SERVING_CLICKHOUSE_PASSWORD", password)
    sql = account_statements(SETTINGS)
    assert all(password not in s for s in sql)
    digest = hashlib.sha256(password.encode()).hexdigest()
    assert f"CREATE USER IF NOT EXISTS `dashboard-local` IDENTIFIED WITH sha256_hash BY '{digest}'" in sql


@pytest.mark.parametrize("user", ["default", "gold_core_reader", "invalid`name"])
def test_reject_colliding_or_invalid_writer(gold_env, user):
    gold_env.setenv("GOLD_ANALYTICS_WRITER_USER", user)
    with pytest.raises(ValueError, match="GOLD_ANALYTICS_WRITER_USER"):
        account_statements(SETTINGS)
