import json
import unittest
from unittest.mock import patch
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

from de.gold.delay import delay_components, motor_los
from de.los23.__main__ import SOURCE, analyze, run
from de.los23.model import balance, calculate, inventory, report
from de.los23.field import ApproachStudy, signal_wait
from de.los23.actuated import fixed_plan
from de.los23.routes import coverage
from de.los23.engineering import left_fit, figure38, figure43, first_crossing, permissive_capacity
from de.los23.profiles import StudyRegistry, private_actuator
from de.los23.observe import buckets, collision_quality
from de.los23.view import render


def movement(key, q, saturation=1800, phases=(("G", 29), ("r", 31))):
    return dict(id=key, dir=key, q=q, S=saturation, missing=[], phases=phases)


def evaluate(*moves):
    row = dict(movements=moves, reasons=[], los=None)
    calculate(row, 2)
    return row


class ModelTests(unittest.TestCase):
    def test_figure38_bounds(self):
        self.assertIsNone(figure38(7.99))
        self.assertAlmostEqual(figure38(8), 1.18)
        self.assertAlmostEqual(figure38(14), 1.09)
        self.assertEqual(figure38(20), 1)
        self.assertEqual(figure38(34), 1)
        self.assertIsNone(figure38(34.01))

    def test_permissive_chart_and_storage(self):
        self.assertIsNone(figure43(701, .45))
        self.assertIsNone(figure43(300, .39))
        self.assertAlmostEqual(figure43(100, .45), 445)
        self.assertEqual(first_crossing([(0, 0), (3, 0), (3, 4)], [(2, 2), (6, 2)]), 5)
        self.assertIsNone(first_crossing([(0, 0), (3, 0)], [(0, 1), (3, 1)]))
        calc = permissive_capacity(100, 23, 60, 1800, 9, 4.5)
        self.assertAlmostEqual(calc["Ppc"], 120)
        self.assertAlmostEqual(calc["P"], 510)
        self.assertAlmostEqual(permissive_capacity(100, 23, 60, 900, 9, 4.5)["P"], 360)
        self.assertIsNone(permissive_capacity(100, 23, 60, None, 9, 4.5)["P"])

    def test_f17_does_not_imply_f5_for_g(self):
        left = movement("l", 300, phases=(("g", 29), ("r", 31)))
        left["f32"] = {"P": 450.}
        r = evaluate(movement("s", 300), left)
        self.assertAlmostEqual(r["P"], 600)
        self.assertIsNone(r["los"])
        self.assertIn("PERMISSIVE_DELAY_METHOD_REQUIRED", r["reasons"])

    def test_collision_warning_requires_matched_events_and_retained_vehicles(self):
        events = [{"vehicles": ["a", "b"]}]
        self.assertEqual(collision_quality(events, 1, "warn", {"a", "b"}), "WARNING_RETAINED")
        for count, action, retained in [(1, "warn", {"b"}), (2, "warn", {"a", "b"}),
                                         (1, "remove", {"a", "b"})]:
            self.assertEqual(collision_quality(events, count, action, retained), "UNVERIFIED_COLLISION")
        self.assertEqual(collision_quality([], 0, "warn", set()), "CLEAR")
    def test_signal_wait_is_independent_of_demand(self):
        shared = [movement("s", 0), movement("l", 0, phases=(("g", 29), ("r", 31)))]
        self.assertAlmostEqual(signal_wait(shared)["uniform_wait_s"], 31**2 / 120)
        self.assertIsNone(signal_wait(shared + [movement("r", 0, phases=(("r", 31), ("G", 29)))]))

    def test_single_matches_existing_gold(self):
        r = evaluate(movement("s", 900))
        expected = delay_components(60, 29, 1800, 900, cycles=2)
        self.assertEqual(r["delay_s"], expected["value"])
        self.assertEqual(r["los"], motor_los(expected["value"])["value"])

    def test_f3_and_f17(self):
        r = evaluate(movement("s", 300, 1800), movement("r", 300, 900))
        self.assertAlmostEqual(r["S"], 1200)
        self.assertAlmostEqual(r["P"], 600)
        self.assertIsNotNone(r["los"])

    def test_zero_with_missing_geometry(self):
        self.assertIsNotNone(evaluate(movement("s", 200), movement("t", 0, None))["los"])
        self.assertIsNone(evaluate(movement("s", 200), movement("t", 1, None))["los"])
        self.assertEqual(evaluate(movement("s", 0))["reasons"], ["NO_DEMAND"])

    def test_no_permissive_or_different_service(self):
        for phases in [(("g", 29), ("r", 31)), (("r", 31), ("G", 29))]:
            self.assertIsNone(evaluate(movement("s", 300), movement("l", 100, phases=phases))["los"])

    def test_negative_and_missing_counts(self):
        c = buckets()
        c["entered"]["car"] = 1
        self.assertFalse(balance(c)[1])
        c["out"]["car"] = 1
        self.assertTrue(balance(c)[1])
        c["out"]["car"] = 2
        c["initial"]["car"] = 1
        self.assertFalse(balance(c)[1])

    def test_domain_and_table(self):
        self.assertIsNone(evaluate(movement("s", 1800))["los"])
        for idx, limit in enumerate([20, 35, 50, 70, 100]):
            self.assertEqual(motor_los(limit)["value"], "ABCDE"[idx])
            self.assertEqual(motor_los(limit + .01)["value"], "BCDEF"[idx])

    def test_never_overwrite(self):
        with TemporaryDirectory() as directory:
            with self.assertRaises(FileExistsError):
                run(Path(directory), 1, False)


class NetworkTests(unittest.TestCase):
    def test_wire_compatibility_preserves_crossing_and_only_omits_optional_loss(self):
        from observation.analytics_collector import MeasurementCollector
        from unittest.mock import Mock
        samples = []
        for enabled in (True, False):
            collector = MeasurementCollector.__new__(MeasurementCollector)
            collector.emit_approach_loss = enabled
            collector.trips = Mock()
            collector.trips.measurement_role.return_value = "DEMAND"
            collector.accumulator = Mock()
            collector.entry_losses = {"v": {("A", "East"): (1, 3, 2.)}}
            collector._cross("v", {"time_loss": 6., "vehicle_class": "car"},
                             "STOP_LINE_CROSSING", "A", "East", "lane", None, 1, 9, 10, False)
            samples.append(collector.accumulator.add.call_args.args[1])
        self.assertEqual(samples[0].pop("approach_time_loss_sec"), 4.)
        self.assertEqual(samples[0], samples[1])

    def test_window_conserves_carry_and_excludes_prior_served(self):
        from de.los23.windows import interval_counts
        first, last = buckets(), buckets()
        first["entered"]["car"], first["served"]["car"], first["final"]["car"] = 4, 3, 1
        last["entered"]["car"], last["served"]["car"], last["final"]["car"] = 6, 6, 0
        result = interval_counts({"a": first}, {"a": last})["a"]
        self.assertEqual(result["initial"]["car"], 1)
        self.assertEqual(result["served"]["car"], 3)
        net, ok = balance(result)
        self.assertTrue(ok)
        self.assertEqual(net["car"], 2)
        with self.assertRaises(ValueError):
            interval_counts({"a": last}, {"a": first})

    def test_shared_fixed_mixed_capture_isolated_and_switchable(self):
        from configuration.model_params import get_registry
        from runtime.network_controller import NetworkRuntimeController
        from de.los23.live import prepare, capture_options
        reg = get_registry()
        live = NetworkRuntimeController(["A", "B", "C", "D", "M"])
        original = live.demand
        with TemporaryDirectory() as directory:
            config = SOURCE / "intersection.sumocfg"
            folder = Path(directory)
            meta = prepare(live, reg, folder, config, SOURCE / "intersection.net.xml", 42, .01)
            self.assertEqual(meta["simulation_run_id"], folder.name)
            self.assertEqual(meta["target_vph"], 4800)
            self.assertEqual(len(reg.boundary_sources()), 9)
            self.assertNotIn("c_north", original._buckets)
            self.assertIn("c_north", live.demand._buckets)
            args = capture_options(folder / "los23", config)
            self.assertIn("detectors.add.xml", args[1])
            self.assertIn("tls.add.xml", args[1])
            self.assertNotIn("--route-files", args)
            live.demand.set_profile("peak")
            live.demand.set_traffic_condition("MORNING_PEAK")
            self.assertEqual(live.demand._od.at(0)["movements"]["c_north"], {"straight": 1.0})

    def test_sources_are_isolated_and_budget_preserved(self):
        from configuration.model_params import get_registry
        from actuators import demand
        original = get_registry().boundary_sources()
        for name in ("mixed", "through", "corridors", "linked"):
            config = StudyRegistry(get_registry(), name)
            self.assertEqual(sum(config.targets.values()), 4800)
            self.assertEqual(len({s["source_edge"] for s in config.sources.values()}),
                             11 if name == "corridors" else 10)
            act = private_actuator(config)
            self.assertEqual(sum(b.target_delta_vph for b in act._buckets.values())
                             + sum(s["baseline_veh_per_hour"] for s in config.sources.values()), 4800)
            self.assertEqual(act._pick_route_vtype("c_north", 1)[1], "35113721#0")
            self.assertEqual(demand.get_registry().boundary_sources(), original)
        self.assertEqual(len(original), 9)

    def test_linked_diversifies_destinations_without_forcing_lanes(self):
        from configuration.model_params import get_registry
        reg = StudyRegistry(get_registry(), "linked")
        self.assertEqual(reg.targets["c_main"] + reg.targets["c_main_branch"] +
                         reg.targets["c_north"], 900)
        self.assertEqual(reg.sources["b_main"]["to_edge"], "1222962347#0")
        self.assertEqual(reg.sources["b_south_mid"]["to_edge"], "408246393#8")
        self.assertEqual(reg.sources["c_main_branch"]["to_edge"], "408246393#8")
        self.assertTrue(all("departLane" not in s for s in reg.sources.values()))

    def test_opposing_flow_and_missing_radius(self):
        result = report(self.data, defaultdict(buckets), {}, 420, 7)
        lefts = {(r["node"], r["approach"]): m for r in result["rows"] for m in r["movements"]
                 if m["dir"] == "l" and "opposing_candidates" in m}
        self.assertEqual(lefts["M", "East"]["opposing_candidates"]["lanes"], ["694973742#2_0"])
        self.assertGreater(lefts["M", "East"]["f32"]["P"], 0)
        self.assertIsNone(lefts["D", "East"]["f32"]["P"])

    def test_radius_floor_is_opt_in_and_preserves_geometry(self):
        estimated = inventory(SOURCE / "intersection.net.xml", estimate=True)
        self.assertEqual(self.data["radius_mode"], "STRICT_TCCS")
        self.assertEqual(estimated["radius_mode"], "ESTIMATED_TCCS")
        changed = set()
        for old, new in zip(self.data["movements"], estimated["movements"], strict=True):
            if new["f_r_method"] != "ESTIMATED_FLOOR_8M":
                self.assertEqual(old["model_saturation_flow_pcu_h"], new["model_saturation_flow_pcu_h"])
                self.assertEqual(old["f_r"], new["f_r"])
                continue
            self.assertEqual(new["f_r_method"], "ESTIMATED_FLOOR_8M")
            self.assertEqual(new["movement_direction"], "r")
            geom = new["geometry_qualification"]
            self.assertLess(geom["estimated_radius_m"], 8)
            self.assertIsNone(geom["qualified_radius_m"])
            self.assertEqual(new["turning_radius_m"], 8)
            self.assertAlmostEqual(new["f_r"], 1.18)
            self.assertIsNone(old["model_saturation_flow_pcu_h"])
            self.assertGreater(new["model_saturation_flow_pcu_h"], 0)
            changed.add(new["lane_id"])
        self.assertIn("-694973742#0_0", changed)
        self.assertNotIn("35113721#4_0", changed)  # excessive asymmetry
        result = report(estimated, defaultdict(buckets), {}, 420, 7)
        self.assertEqual(result["valid"], 0)
        self.assertFalse(any(r["uses_radius_floor"] for r in result["rows"]))

    def test_floor_report_marks_active_turn_only_and_respects_data_quality(self):
        estimated = inventory(SOURCE / "intersection.net.xml", estimate=True)
        lane = "-694973742#0_0"
        move = next(m for m in estimated["movements"]
                    if m["lane_id"] == lane and m["movement_direction"] == "r")
        counts = defaultdict(buckets)
        c = counts[move["movement_id"]]
        c["entered"]["car"] = c["served"]["car"] = 5
        strict = report(self.data, counts, {}, 420, 7)
        result = report(estimated, counts, {}, 420, 7)
        self.assertEqual(strict["valid"], 0)
        self.assertEqual(result["valid"], 1)
        self.assertEqual([r["lane"] for r in result["rows"] if r["uses_radius_floor"]], [lane])
        blocked = report(estimated, counts, {"*": {"FRAME_GAP"}}, 420, 7)
        self.assertEqual(blocked["valid"], 0)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "index.html"
            result["baseline_differences"] = None
            render(result, path)
            html = path.read_text(encoding="utf-8")
            self.assertIn("ESTIMATED_TCCS", html)
            self.assertIn("5.39 m → tra ở 8 m", html)

    def test_paired_radius_reports_reuse_one_observation_and_fixed_phases(self):
        data = inventory(SOURCE / "intersection.net.xml")
        fixed_plan(data)
        move = next(m for m in data["movements"]
                    if m["lane_id"] == "-694973742#0_0" and m["movement_direction"] == "r")
        counts = defaultdict(buckets)
        c = counts[move["movement_id"]]
        c["entered"]["car"] = c["served"]["car"] = 5

        def observe_once(*args, quality, boundaries=None):
            quality.update(events=[], count=0)
            return counts, {}

        with TemporaryDirectory() as directory, patch("de.los23.__main__.observe", side_effect=observe_once) as probe, \
                patch("de.los23.__main__.subprocess.check_output", return_value="test"), patch("builtins.print"):
            folder = Path(directory)
            for name in ("intersection.net.xml", "detectors.add.xml", "intersection.rou.xml"):
                (folder / name).write_bytes((SOURCE / name).read_bytes())
            analyze(folder, data, 420, .01, 7, {}, False, estimate=True)
            probe.assert_called_once()
            strict, estimated = [json.loads((folder / name).read_text(encoding="utf-8"))
                                 for name in ("strict.json", "report.json")]
            self.assertEqual((strict["valid"], estimated["valid"]), (0, 1))
            self.assertTrue((folder / "strict.html").exists())
            self.assertTrue((folder / "index.html").exists())
            for a, b in zip(strict["rows"], estimated["rows"], strict=True):
                self.assertEqual(a["q"], b["q"])
                for x, y in zip(a["movements"], b["movements"], strict=True):
                    self.assertEqual(x["counts"], y["counts"])
                    self.assertEqual(x["phases"], y["phases"])

    def test_fit_only_applies_to_supported_left_geometry(self):
        fitted = inventory(SOURCE / "intersection.net.xml", fit=True)
        moves = [m for m in fitted["movements"] if m.get("study_fit")]
        self.assertTrue(moves)
        for m in moves:
            self.assertEqual(m["movement_direction"], "l")
            self.assertIsNone(m["geometry_qualification"]["qualified_radius_m"])
            self.assertGreaterEqual(m["turning_radius_m"], 8.)
            self.assertLessEqual(m["study_fit"]["max_error_m"], .60)
        path = moves[0]["internal_connection_path"]
        geometry = moves[0]["geometry_qualification"]
        self.assertIsNone(left_fit(path[::-1], geometry))
        self.assertIsNone(left_fit(path[:4], geometry))
        self.assertIsNone(left_fit(path, dict(geometry, fit_max_error_m=.61)))
        self.assertIsNone(left_fit(path, dict(geometry, kasa_radius_m=35)))

    def test_g14_west_lane_two_uses_f_s_for_delay(self):
        # G.14 pp.118-119: 75 s, effective green 37 s, q=574, S=1887.
        straight = movement("s", 574*.93, 1887, (("G", 36), ("r", 39)))
        left = movement("l", 574*.07, 1887, (("g", 36), ("r", 39)))
        left.update(dir="l", f32={"P": 442}, opposing_candidates={"verified_for_f32": True})
        row = dict(movements=[straight, left], reasons=[], los=None)
        calculate(row, 48, g14=True)
        self.assertEqual(round(row["delay_s"]), 14)
        self.assertEqual(row["los"], "A")
        self.assertAlmostEqual(row["components"]["degree"], 574/(1887*37/75))
        self.assertAlmostEqual(row["P"], 1/(.93/(1887*37/75)+.07/442))
        for modified, reason in [(dict(left, opposing_candidates={}), "PERMISSIVE_DELAY_METHOD_REQUIRED"),
                                 (dict(left, phases=(("r", 39), ("g", 36))), "DIFFERENT_SERVICE_WINDOWS")]:
            blocked = dict(movements=[straight, modified], reasons=[], los=None)
            calculate(blocked, 48, g14=True)
            self.assertIn(reason, blocked["reasons"])
            self.assertIsNone(blocked["los"])

    def test_slope_requires_qualified_turn_and_keeps_small_turns_unavailable(self):
        turns = [m for m in self.data["movements"] if m["f_r_method"] == "FIG38_LINEAR_8_20"]
        self.assertEqual(len(turns), 6)
        self.assertTrue(all(m["model_saturation_flow_pcu_h"] < 2000 for m in turns))
        self.assertTrue(all(m["model_saturation_flow_pcu_h"] is None for m in self.data["movements"]
                            if m["movement_direction"] in ("r", "l", "t")
                            and m["geometry_qualification"]["estimated_radius_m"] < 8))
    @classmethod
    def setUpClass(cls):
        cls.data = inventory(SOURCE / "intersection.net.xml")

    def test_requests(self):
        mappings = {(m["tls_id"], m["conflict_mapping"]["request_index"]) for m in self.data["movements"]}
        self.assertEqual(len(mappings), 65)
        west = next(m for m in self.data["movements"]
                    if m["lane_id"] == "35114553#3_0" and m["movement_direction"] == "l")
        self.assertEqual(len(west["internal_lane_ids"]), 2)
        self.assertEqual(west["conflict_mapping"]["request_index"], 9)
        self.assertEqual(west["conflict_mapping"]["same_phase_priority"],
                         ["411926415/-694973742#0_0>-35114553#3_0/s"])

    def test_demo_reference_does_not_edit_source(self):
        data = inventory(SOURCE / "intersection.net.xml")
        fixed_plan(data)
        self.assertEqual({sum(d for _, d in m["phases"]) for m in data["movements"]}, {60})
        self.assertEqual({sum(d for _, d in m["phases"]) for m in self.data["movements"]}, {90})

    def test_routes_do_not_substitute_for_served_counts(self):
        result = report(self.data, defaultdict(buckets), {}, 420, 7)
        edges = ["654858471#8", "654858471#9"]
        rows = list(coverage(self.data, [{"edges": edges}], [edges], result))
        self.assertEqual(len(rows), 23)
        possible = [r for r in rows if r["realized_route_turns"]]
        self.assertEqual(len(possible), 3)
        self.assertTrue(all(r["served"] == 0 and r["model_los"] is None for r in possible))

    def test_disruption_keeps_diagnostic_counts_and_geometry_only(self):
        move = next(m for m in self.data["movements"] if m["movement_direction"] == "l"
                    and m["lane_id"] == "35114553#3_0")
        counts = defaultdict(buckets)
        c = counts[move["movement_id"]]
        c["entered"]["car"] = c["served"]["car"] = 2
        result = report(self.data, counts, {"*": {"DISRUPTED_RUN"}}, 420, 7)
        row = next(r for r in result["rows"] if r["lane"] == move["lane_id"])
        self.assertIn("F32_OPPOSING_FLOW", row["engineering_blockers"])
        self.assertIsNone(row["los"])
        self.assertIsNone(row["q"])
        self.assertEqual(result["valid"], 0)

    def test_gap_is_not_zero(self):
        result = report(self.data, defaultdict(buckets), {"*": {"FRAME_GAP"}}, 180, 2)
        self.assertEqual(len(result["rows"]), 23)
        self.assertEqual(result["measured"], 0)
        self.assertTrue(all(r["reasons"] == ["FRAME_GAP"] for r in result["rows"]))
        self.assertTrue(all(n["los"] is None for n in result["nodes"].values()))

    def test_speed_study_keeps_lane_changes_and_does_not_fill_los(self):
        study = ApproachStudy(SOURCE, self.data, 1.)
        move = next(m for m in self.data["movements"] if m["lane_id"] == "408246393#6_1")
        lane = move["lane_id"]
        for vid, speed in (("a", 0), ("b", 50)):
            study.sample(vid, "408246393#6_0", "car", speed)
            study.sample(vid, lane, "car", speed)
            study.sample(vid, move["internal_lane_ids"][0], "car", speed)
        result = report(self.data, defaultdict(buckets), {}, 180, 2)
        row = next(r for r in result["rows"] if r["lane"] == lane)
        row["movements"][0]["counts"]["served"]["car"] = 2
        study.attach(result)
        self.assertEqual(row["research"]["mean_speed_deficit_s"], 1)
        self.assertEqual(row["research"]["mean_stopped_s"], 1)
        self.assertEqual(row["research"]["reference_band"], "A")
        self.assertIsNone(row["los"])
        self.assertEqual(result["research"]["graded"], 1)
        self.assertEqual(result["research"]["signal_lanes"], 23)
        self.assertEqual(result["valid"], 0)
        row["measured"] = False
        study.attach(result)
        self.assertIsNone(row["research"]["reference_band"])

    def test_unfinished_vehicle_and_no_node_overclaim(self):
        counts = defaultdict(buckets)
        move = next(m for m in self.data["movements"] if m["lane_id"] == "408246393#6_1")
        c = counts[move["movement_id"]]
        c["entered"]["car"] = c["final"]["car"] = 1
        result = report(self.data, counts, {}, 180, 2)
        self.assertEqual(result["valid"], 1)
        self.assertIsNone(result["nodes"]["A"]["los"])
        self.assertEqual(next(r for r in result["rows"] if r["los"])["q"], 20)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "index.html"
            result["baseline_differences"] = None
            render(result, path)
            self.assertEqual(path.read_text(encoding="utf-8").count("<tr data-node"), 23)
