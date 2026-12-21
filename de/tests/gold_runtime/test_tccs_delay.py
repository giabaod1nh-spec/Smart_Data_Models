"""Reference cases for TCCS 24:2018 F.5–F.6 and Table 4."""
import unittest
from types import SimpleNamespace

from de.gold.delay import aligned_cycles, delay_components, evaluate_lane, f6_queue, motor_los, roll_up
from de.gold.research import tccs_unavailable
from de.gold.tccs import apply_engineering


class DelayTests(unittest.TestCase):
    def test_period_queue_table_and_interpolation(self):
        def queue(g):
            return f6_queue(g, 16, 6, 5)["value"]
        self.assertEqual(queue(.65), 0)
        self.assertAlmostEqual(queue(.9), 1/.30)
        at_one = .3476 * 4 * 5**.565
        self.assertAlmostEqual(queue(1), at_one)
        self.assertAlmostEqual(queue(1.2), 8.5)
        self.assertAlmostEqual(queue(1.3), 12)
        self.assertAlmostEqual(queue(.775), .5/.30)
        self.assertAlmostEqual(queue(.95), (1/.30 + at_one)/2)
        self.assertAlmostEqual(queue(1.1), (at_one + 8.5)/2)
        for n in (0, None, 1.5, True):
            self.assertIsNone(f6_queue(1, 16, 6, n)["value"])

    def test_cycle_table_is_separate_from_the_period_mean(self):
        def queue(g):
            return f6_queue(g, 16, 6, 5, at_cycle=True)["value"]
        self.assertAlmostEqual(queue(.9), 1/.30)
        self.assertAlmostEqual(queue(1), .545 * 4 * 5**.565)
        self.assertAlmostEqual(queue(1.2), 17)
        self.assertAlmostEqual(queue(1.3), 24)

    def test_queued_vehicles_affect_demand_before_crossing(self):
        # 10 discharged + 5 additional on the lane in 60 seconds = 900 PCU/h.
        body = dict(lane_inventory={"initial":{"car":2}, "final":{"car":7}},
                    served_balance_by_class={"car":10},
                    metrics={"saturation_flow_pcu_h":{"value":1800}})
        profile = dict(equivalence_factors={"V":{"passenger":1}}, vehicle_category={"car":"passenger"},
                       design_speed={"approval":"APPROVED"})
        cycles = [dict(cycle_sec=60, green_sec=29, green_end=149)]
        lane = dict(design_speed_category="V")
        result = evaluate_lane(body,cycles,profile,lane)
        self.assertEqual(result["demand_pcu_h"], 900)
        self.assertEqual(result["m_max_pcu"], 14.5)
        self.assertEqual(result["m_tb_pcu"], 15)
        self.assertEqual(result["base_sec"], 15)
        self.assertAlmostEqual(result["congestion_sec"], 4 * .3476 * 14.5**.5)
        self.assertEqual(motor_los(result["value"])["value"], "B")
        body["green_end_samples"] = [{"censored":True, "total":100}]
        self.assertEqual(evaluate_lane(body,cycles,profile,lane), result)
        body["lane_inventory"].pop("final")
        self.assertIsNone(evaluate_lane(body,cycles,profile,lane)["value"])

    def test_demand_above_capacity_is_not_clamped(self):
        result = delay_components(60, 29, 1800, 1350, cycles=5)
        self.assertEqual(result["degree"], 1.5)
        self.assertEqual(result["residual_pcu"], 18.125)
        self.assertEqual(result["last_cycle_residual_pcu"], 36.25)
        self.assertEqual(result["value"], 102.5)
        self.assertEqual(motor_los(result["value"])["value"], "F")

    def test_signal_coverage_and_period(self):
        rows = [dict(start_time=a,end_time=b,signal_state=s) for a,b,s in (
            (60,90,"r"), (90,115,"G"), (115,120,"y"), (120,150,"r"),
            (150,175,"G"), (175,180,"y"))]
        cycles = aligned_cycles(rows,60,120,180,.01)
        self.assertEqual(cycles[0]["green_sec"],25)
        self.assertEqual(cycles[0]["green_end"],175)
        self.assertFalse(aligned_cycles(rows,90,120,180,.01))
        self.assertFalse(aligned_cycles(rows,60,120,135.05,.01))
        rows[3]["end_time"] = 149
        self.assertFalse(aligned_cycles(rows,60,120,180,.01))

    def test_fixed_peak_publishes_direction_from_model_despite_small_sumo_loss(self):
        profile = dict(profile_id="test", equivalence_factors={"V":{"passenger":1}},
                       vehicle_category={"car":"passenger"}, design_speed={"approval":"APPROVED"})
        lane = dict(intersection_id="A", approach_id="South", lane_id="road_1",
                    design_speed_category="V", shared_lane=False)
        movement = dict(**lane, movement_id="straight", model_saturation_flow_pcu_h=1800,
                        f_b=1, f_r=1, f_d=1, saturation_headway_sec=2, parameter_source={},
                        movement_service_class="PROTECTED", fixed_program_cycle_sec=[90])
        inventory = dict(profile=profile, parameter_profile_identity="test",
                         movements=[movement], lanes=[lane])
        ctx = SimpleNamespace(manifest=dict(control_mode="FIXED", measurement=dict(
            fixed_cycle_sec=60, simulation_step_length=.01, traffic_condition="PEAK")))
        signals = [dict(movement_id="straight", start_time=a, end_time=b, signal_state=s)
                   for a,b,s in ((60,90,"r"), (90,119,"G"), (119,120,"y"),
                                 (120,150,"r"), (150,179,"G"), (179,180,"y"))]
        for mode in ("FIXED", "ADAPTIVE"):
            ctx.manifest["control_mode"] = mode
            arm = dict(metrics=dict(tccs_unavailable(), critical_lane_loss_sec={"value":1}))
            source = dict(metrics=tccs_unavailable(), served_balance_by_class={"car":10},
                          lane_inventory={"initial":{}, "final":{"car":5}})
            rows = {("lane","road_1"):source, ("direction","A/South"):arm}
            apply_engineering(rows, inventory, compatible=True, context=ctx, signal_intervals=signals,
                              start=120, end=180)
            result = arm["metrics"]["model_delay_sec"]
            self.assertEqual(result["method"], "TCCS_F5_F6_PERIOD")
            if mode == "FIXED":
                self.assertEqual(arm["metrics"]["los"]["value"], "B")
                self.assertEqual(result["lane_inputs"]["road_1"]["demand_pcu"], 15)
            else:
                self.assertIsNone(result["value"])
                self.assertIn("NONPERIODIC_ADAPTIVE_SERVICE_NO_APPLICABLE_FIXED_CYCLE", result["reasons"])

    def test_table_four_and_invalid_values(self):
        self.assertEqual([motor_los(d)["value"] for d in (20,35,50,70,100,100.01)], list("ABCDEF"))
        self.assertIsNone(motor_los(None)["value"])
        for q in (0,1800,1900):
            self.assertIsNone(delay_components(60,25,1800,q,cycles=5)["value"])
        self.assertIsNone(delay_components(60,25,1800,500,cycles=None)["value"])

    def test_incomplete_lane_set_cannot_receive_good_grade(self):
        lanes = {k:dict(intersection_id="A",approach_id="North") for k in ("l1","l2")}
        node, arm = dict(metrics={}), dict(metrics={})
        low = delay_components(60, 29, 1800, 300, cycles=5)
        high = delay_components(60, 29, 1800, 1350, cycles=5)
        rows = {("intersection","A"): node, ("direction","A/North"): arm,
                ("lane","l1"):dict(metrics=dict(model_delay_sec=low))}
        roll_up(rows,lanes)
        for row in (node, arm):
            self.assertIsNone(row["metrics"]["los"]["value"])
            delay = row["metrics"]["model_delay_sec"]
            self.assertIsNone(delay["value"])
            self.assertEqual(delay["qualified_lanes"]["lane_id"], "l1")
        rows["lane","l2"] = dict(metrics=dict(model_delay_sec=high))
        roll_up(rows,lanes)
        for row in (node, arm):
            self.assertEqual(row["metrics"]["los"]["value"],"F")
            delay = row["metrics"]["model_delay_sec"]
            self.assertEqual(delay["lane_id"], "l2")
            self.assertEqual(delay["lane_inputs"]["l2"]["demand_pcu"],112.5)
