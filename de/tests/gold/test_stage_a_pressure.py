"""Pressure calibration, strict coverage and historical serving requirements."""

import json
from dataclasses import asdict

import pytest

from de.gold.business import Claim, DirectionSample, VERIFIED_DEFINITION, WindowSpec, compute_fixture_window
from de.gold.pressure import PressureDefinition
from de.gold_runtime.business_reader import overview
from de.gold_runtime.pressure_calibration import evaluate
from de.gold_runtime.stage_a import load_pressure_definition
from de.silver.incremental_contract import canonical_hash


def test_calibrated_pressure_keeps_unrounded_severity_and_full_network_population():
    definition = PressureDefinition("fixture", 50, 40, 70, "MEASURED_ZERO", "test fixture", "1" * 64)
    population = (("A", ("East", "West")), ("B", ("East",)), ("C", ("East",)))
    slots = tuple(i * 1_000_000 for i in range(60))
    spec = WindowSpec(0, 60, slots, population, slots[-1])

    def rows(missing=False):
        samples = []
        for tick in slots:
            samples.extend((Claim(tick, tick, "A", f"A{tick}", (
                DirectionSample("East", 200, 160, 40, 1, 59.9),
                DirectionSample("West", 200, 152, 40, 20, 88))),
                Claim(tick, tick, "B", f"B{tick}", (DirectionSample("East", 0, 0, None, 0, 0),)),
                Claim(tick, tick, "C", f"C{tick}", (
                    DirectionSample("East", 25, 19, 40, 4, None if missing and tick == 0 else 88),))))
        result = compute_fixture_window(spec, samples, definition_set=VERIFIED_DEFINITION)
        return json.loads(result.encode(pressure_definition=definition))["rows"]

    physical = rows()
    directions = {(r["intersection"], r["direction"]): r for r in physical if r["grain"] == "direction"}
    assert directions["A", "East"]["pressure_score"]["value"] == 69.95
    assert directions["A", "East"]["pressure_score"]["severity"] == "MODERATE"
    assert directions["B", "East"]["pressure_score"]["value"] == 0
    assert physical[-1]["high_pressure_count"]["high_intersections"] == ["A", "C"]
    assert rows(missing=True)[-1]["high_pressure_count"]["value"] is None
    selection = dict(duration=60, participants=["A", "B", "C"], windows=[
        dict(start=0, state="PUBLISHED", rows=physical),
        dict(start=60, state="MISSING_WINDOW", rows=[]),
        dict(start=120, state="PUBLISHED", rows=physical)])
    view = overview(selection)
    assert view["pressure_ranking"]["rows"][0]["intersection"] == "A"
    assert view["pressure_ranking"]["rows"][0]["worst_pressure_direction"] == ["A", "West"]
    assert len(view["pressure_heatmap"]) == 9
    assert view["pressure_heatmap"][3]["status"] == "MISSING_WINDOW"
    assert view["bottleneck_persistence"]["rows"]["A"]["longest_streak"] == 1
    assert view["bottleneck_persistence"]["rows"]["A"]["high_share"] is None
    gap = overview(selection, selected_start=60)
    assert gap["selected_state"] == "MISSING_WINDOW"
    assert all(item["value"] is None for item in gap["kpis"].values())
    assert [point["status"] for point in view["intersection_trends"]["A"]["queue_p95"]] == [
        "OK", "MISSING_WINDOW", "OK"]


def test_calibration_does_not_pass_without_independent_positives_or_joint_coverage():
    assert not evaluate([("NORMAL_RED", (0, 0))], 50, 70)["meets_targets"]
    missed = evaluate([("NORMAL_RED", (0, 0)), ("BOTTLENECK", None)], 50, 70)
    assert missed["missed_bottleneck"] == 1 and not missed["meets_targets"]
    assert evaluate([("NORMAL_RED", (0, 0)), ("BOTTLENECK", (90, 90))], 50, 70)["meets_targets"]


def test_duration_thresholds_keep_scores_and_common_definition_identity():
    common = PressureDefinition("fixture", 75, 20, 25.5, "MEASURED_ZERO", "fixture", "1" * 64)
    legacy = asdict(common)
    del legacy["high_threshold_300"]
    del legacy["occupancy_method"]
    assert common.digest == canonical_hash(legacy)
    split = PressureDefinition(**asdict(common) | {"high_threshold_300": 24.5, "occupancy_method": "lane_percent_v2"})
    assert split.digest != common.digest
    with pytest.raises(ValueError, match="Duration-specific"):
        split.severity(25)
    for duration, severity, count in ((60, "MODERATE", 0), (300, "HIGH", 1)):
        slots = tuple(i * 1_000_000 for i in range(duration))
        spec = WindowSpec(0, duration, slots, (("A", ("East",)),), slots[-1])
        claims = [Claim(t, t, "A", str(t), (DirectionSample("East", 10, 10, None, 3, 0),))
                  for t in slots]
        result = compute_fixture_window(spec, claims, definition_set=VERIFIED_DEFINITION)
        rows = json.loads(result.encode(pressure_definition=split,
            measurement_methods=[["A", "East", {"occupancy": [["lane_percent_v2", None]]}]]))["rows"]
        assert rows[0]["pressure_score"]["value"] == 25
        assert rows[0]["pressure_score"]["severity"] == severity
        assert rows[-1]["high_pressure_count"]["value"] == count
        wrong = json.loads(result.encode(pressure_definition=split,
            measurement_methods=[["A", "East", {"occupancy": [["e2_percent_v2", None]]}]]))["rows"]
        assert wrong[0]["pressure_score"]["value"] is None
        assert wrong[-1]["high_pressure_count"]["value"] is None


def test_publication_rejects_a_holdout_with_other_duration_thresholds(tmp_path):
    from hashlib import sha256

    passed = {"60": {"meets_targets": True}, "300": {"meets_targets": True}}
    report = dict(candidates=[dict(occupancy_weight=75, high_threshold=25.5, high_threshold_300=24.5,
                                   calibration=passed, holdout=passed)])
    holdout = tmp_path / "report.json"
    holdout.write_text(json.dumps(report))
    document = dict(version="fixture", occupancy_weight_pct=75, moderate_threshold=20,
                    high_threshold=25.5, empty_policy="MEASURED_ZERO", approval_reference="fixture",
                    holdout_sha256=sha256(holdout.read_bytes()).hexdigest())
    definition = tmp_path / "definition.json"
    definition.write_text(json.dumps(document))
    with pytest.raises(ValueError, match="meet targets"):
        load_pressure_definition(definition, holdout)
    definition.write_text(json.dumps(document | {"high_threshold_300": 24.5}))
    assert load_pressure_definition(definition, holdout).high_for_duration(300) == 24.5
