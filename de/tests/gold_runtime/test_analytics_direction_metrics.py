import unittest

from de.gold.research import LaneStats


class DirectionMeasurementTest(unittest.TestCase):
    def test_length_and_vehicle_time_weights(self):
        stats = LaneStats()
        stats.hold(dict(zone_length_m=100, vehicle_count=2,
                        speed_sum_all_kmh=0, valid_speed_count=2), 5)
        stats.hold(dict(zone_length_m=200, vehicle_count=1,
                        speed_sum_all_kmh=30, valid_speed_count=1), 10)
        metrics = stats.metrics(15)
        self.assertAlmostEqual(metrics["average_density_veh_km_lane"]["value"], 8)
        self.assertEqual(metrics["time_weighted_speed_kmh"]["value"], 15)
        self.assertEqual(metrics["valid_density_coverage_pct"]["value"], 100)

    def test_empty_road_has_density_but_no_speed(self):
        stats = LaneStats()
        stats.hold(dict(zone_length_m=100, vehicle_count=0,
                        speed_sum_all_kmh=0, valid_speed_count=0), 10)
        metrics = stats.metrics(10)
        self.assertEqual(metrics["average_density_veh_km_lane"]["value"], 0)
        self.assertIsNone(metrics["time_weighted_speed_kmh"]["value"])

    def test_missing_geometry_does_not_count_as_an_empty_lane(self):
        stats = LaneStats()
        stats.hold(dict(zone_length_m=0, vehicle_count=5), 5)
        stats.hold(dict(zone_length_m=100, vehicle_count=2), 5)
        metrics = stats.metrics(10)
        self.assertEqual(metrics["average_density_veh_km_lane"]["value"], 20)
        self.assertEqual(metrics["average_density_veh_km_lane"]["status"], "PARTIAL")
        self.assertEqual(metrics["valid_density_coverage_pct"]["value"], 50)
