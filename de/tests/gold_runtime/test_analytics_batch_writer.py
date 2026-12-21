"""Batch persistence must retain immutable-row retry behavior."""
from types import SimpleNamespace
import unittest

from de.gold_runtime.repositories import GoldClickHouseRepository, IdentityConflictError


class Client:
    def __init__(self):
        self.rows = []
        self.insert_sizes = []

    def query(self, sql, parameters):
        return SimpleNamespace(result_rows=[tuple(row[2:]) for row in self.rows
            if row[0] == parameters['run'] and row[1] == parameters['result']
            and row[2] in parameters['ids']])

    def insert(self, table, rows, **kwargs):
        self.rows.extend(rows)
        self.insert_sizes.append(len(rows))


class BatchWriterTests(unittest.TestCase):
    def setUp(self):
        self.client = Client()
        self.repo = GoldClickHouseRepository(SimpleNamespace(clickhouse_database='smart_traffic'), client=self.client)
        self.row = dict(grain='network', scope_id='network', window_start=120,
                        window_end=180, purpose='OPERATIONAL_60', metrics={'speed': 20})

    def test_retry_and_single_row_entrypoint_do_not_duplicate(self):
        self.repo.write_analytics_rows('run', 'result', [self.row, self.row])
        self.repo.write_analytics_row('run', 'result', self.row)
        self.assertEqual(len(self.client.rows), 1)

    def test_rejects_existing_and_in_batch_conflicts(self):
        changed = dict(self.row, metrics={'speed': 30})
        with self.assertRaises(IdentityConflictError):
            self.repo.write_analytics_rows('run', 'result', [self.row, changed])
        self.assertEqual(self.client.rows, [])
        self.repo.write_analytics_row('run', 'result', self.row)
        with self.assertRaises(IdentityConflictError):
            self.repo.write_analytics_row('run', 'result', changed)
        self.assertEqual(len(self.client.rows), 1)

    def test_batches_are_bounded_and_results_are_isolated(self):
        rows = [dict(self.row, scope_id=str(i)) for i in range(260)]
        self.repo.write_analytics_rows('run', 'first', rows)
        self.assertEqual(self.client.insert_sizes, [128, 128, 4])
        self.repo.write_analytics_rows('run', 'second', rows[:1])
        self.assertEqual(len(self.client.rows), 261)


if __name__ == '__main__':
    unittest.main()
