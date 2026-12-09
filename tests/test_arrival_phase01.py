import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Visualize"))
import pytest
from actuators.arrival import ArrivalClock


def test_uniform_fractional_and_multiple():
    clock = ArrivalClock(1)
    assert clock.advance(1, 14400) == [.25, .5, .75, 1]
    assert clock.advance(2, 0) == []


def test_profile_hazard_survives_boundary():
    clock = ArrivalClock(1)
    assert clock.advance_profile(2, [(0, 1800), (1, 7200)]) == [1.25, 1.75]


def test_poisson_reproducible_and_partition_independent():
    one, split = ArrivalClock(42, "poisson"), ArrivalClock(42, "poisson")
    whole = one.advance(100, 3600)
    pieces = split.advance(50, 3600) + split.advance(100, 3600)
    assert pieces == pytest.approx(whole)
    assert len(whole) > 70
    assert len(set(round(b-a, 6) for a,b in zip(whole,whole[1:]))) > 20


@pytest.mark.parametrize("rate", [-1, float("nan"), float("inf")])
def test_invalid_rates(rate):
    with pytest.raises(ValueError):
        ArrivalClock(1).advance(1, rate)


def test_overload_keeps_due_requests_and_public_delta_scope():
    from actuators.demand import ScenarioDemandActuator
    from configuration.model_params import get_registry
    a = ScenarioDemandActuator()
    a.set_profile("oversaturated")
    a._baseline_owned = True
    a._try_insert = lambda *args: False
    a.tick(None, 100)
    snapshot = a.research_snapshot()
    assert snapshot["requested"] > 7000
    assert snapshot["application_pending"] == snapshot["requested"]
    assert snapshot["conserved"]
    assert snapshot["accepted"] == 0
    expected = sum(int(100 * b.target_delta_vph / 3600) for b in a._buckets.values())
    assert a.stats["scheduled_total"] == expected
    assert a.stats["pending_total"] == expected
    # Exercise the pressure logging threshold as well as queue growth.
    for _ in range(40):
        a.tick(None, .01)
    assert a.research_snapshot()["conserved"]
    assert set(a.stats) == {"inserted_total", "failed_total", "pending_total", "scheduled_total"}
    before = a.research_snapshot()["requested"]
    a.set_profile("normal")
    assert a.research_snapshot()["requested"] == before
    assert a.stats["pending_total"] >= expected


def test_normal_flow_transfer_preserves_assets(tmp_path):
    import xml.etree.ElementTree as ET
    from actuators.demand_inputs import runtime_route_files
    from configuration.model_params import get_registry
    vis = Path(__file__).resolve().parents[1] / "Visualize" / "Visualize"
    original = (vis / "intersection.rou.xml").read_bytes()
    output = runtime_route_files(vis / "intersection.sumocfg", tmp_path, get_registry().boundary_sources())
    root = ET.parse(output).getroot()
    assert len(root.findall("vType")) == 8
    assert not root.findall("flow")
    assert (vis / "intersection.rou.xml").read_bytes() == original
