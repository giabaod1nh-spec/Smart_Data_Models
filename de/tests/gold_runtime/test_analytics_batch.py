from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from de.gold_runtime.repositories import GoldClickHouseRepository, IdentityConflictError


ROW = dict(grain="lane", scope_id="a", window_start=0, window_end=60, purpose="DIAGNOSTIC")


def test_batch_retry_only_writes_missing_rows():
    client = Mock()
    client.query.return_value.result_rows = []
    gold = GoldClickHouseRepository(SimpleNamespace(clickhouse_database="smart_traffic"), client)
    gold.write_analytics_row("run", "result", ROW)
    persisted = client.insert.call_args.args[1][0][2:]
    client.query.return_value.result_rows = [tuple(s.encode() for s in persisted)]
    client.reset_mock()
    other = dict(ROW, scope_id="b")
    gold.write_analytics_rows("run", "result", [ROW, other, other])
    client.query.assert_called_once()
    client.insert.assert_called_once()
    inserted = client.insert.call_args.args[1]
    assert len(inserted) == 1 and inserted[0][2] != persisted[0]
    client.reset_mock()
    gold.write_analytics_rows("run", "result", [ROW])
    client.insert.assert_not_called()


def test_conflicts_reject_whole_batch_before_insert():
    client = Mock()
    client.query.return_value.result_rows = []
    gold = GoldClickHouseRepository(SimpleNamespace(clickhouse_database="smart_traffic"), client)
    divergent = dict(ROW, metrics={"speed": 2})
    with pytest.raises(IdentityConflictError):
        gold.write_analytics_rows("run", "result", [ROW, divergent])
    client.query.assert_not_called()
    gold.write_analytics_row("run", "result", ROW)
    client.query.return_value.result_rows = [client.insert.call_args.args[1][0][2:]]
    client.reset_mock()
    with pytest.raises(IdentityConflictError):
        gold.write_analytics_rows("run", "result", [dict(ROW, scope_id="b"), divergent])
    client.insert.assert_not_called()
