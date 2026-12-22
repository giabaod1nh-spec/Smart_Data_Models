from pathlib import Path
import sys
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Visualize"))
from actuators.merge_assist import BEND, EXIT, RETURN, RIGHT, ROAD, UTURN, MergeAssist


@pytest.fixture
def junction():
    t = Mock()
    lanes = {key: [] for key in (BEND, RETURN, RIGHT, UTURN, EXIT + "_0", ROAD + "_1", ROAD + "_2")}
    t.lane.getIDList.return_value = list(lanes)
    t.lane.getLastStepVehicleIDs.side_effect = lanes.get
    t.lane.getLength.return_value = 176
    t.lane.getAllowed.return_value = t.lane.getDisallowed.return_value = ()
    v = t.vehicle
    v.getRoute.return_value = [ROAD, EXIT]
    v.getRouteIndex.return_value = 0
    v.getLength.return_value = 5
    v.getMinGap.return_value = 2
    v.getWaitingTime.return_value = v.getAccumulatedWaitingTime.return_value = 12
    v.getNeighbors.return_value = ()
    v.getSpeed.return_value = 2
    v.getLanePosition.return_value = 160
    v.couldChangeLane.return_value = True
    return t, lanes


def test_turn_gets_short_gap_without_stopping_vehicle_inside(junction):
    t, lanes = junction
    lanes[RIGHT] = ["next"]
    lanes[BEND] = ["bus"]
    lanes[UTURN] = ["turn"]
    t.vehicle.getSpeed.side_effect = lambda car: 0 if car == "turn" else 2
    assist = MergeAssist()
    assist.tick(t, 10)
    t.vehicle.slowDown.assert_called_once_with("next", 0., 1.)
    t.vehicle.getIDList.return_value = ["next"]
    assist.tick(t, 15)
    t.vehicle.setSpeed.assert_called_once_with("next", -1)
    t.vehicle.slowDown.assert_called_once()


def test_no_gap_when_exit_full(junction):
    t, lanes = junction
    lanes[RIGHT] = ["next"]
    lanes[UTURN] = ["turn"]
    t.vehicle.getSpeed.side_effect = lambda car: 0 if car == "turn" else 2
    lanes[EXIT + "_0"] = ["stopped"]
    t.vehicle.getLanePosition.side_effect = lambda car: 6 if car == "stopped" else 160
    MergeAssist().tick(t, 10)
    t.vehicle.slowDown.assert_not_called()


@pytest.mark.parametrize("pos,target", [(10, 2), (145, 0), (175, None)])
def test_adjacent_lane_and_return_distance(junction, pos, target):
    t, lanes = junction
    lanes[ROAD + "_1"] = ["a", "b", "c"]
    t.vehicle.getLanePosition.return_value = pos
    MergeAssist().tick(t, 10)
    if target is None:
        t.vehicle.changeLane.assert_not_called()
    else:
        t.vehicle.changeLane.assert_called_once_with("c", target, 2.)


def test_yield_before_merging_and_release_on_suspension(junction):
    t, lanes = junction
    lanes[ROAD + "_1"] = ["merge"]
    lanes[RIGHT] = ["follower"]
    t.vehicle.getNeighbors.side_effect = lambda car, side: [("follower", 1)] if side == 1 else []
    assist = MergeAssist()
    assist.tick(t, 10)
    t.vehicle.slowDown.assert_called_once_with("follower", 1., 1.5)
    t.vehicle.changeLane.assert_not_called()
    t.vehicle.getIDList.return_value = ["follower"]
    assist.tick(t, 11, suspended=True)
    t.vehicle.setSpeed.assert_called_once_with("follower", -1)


def test_no_shift_when_sumo_blocks_or_lane_occupied(junction):
    t, lanes = junction
    lanes[ROAD + "_1"] = ["merge"]
    lanes[RIGHT] = ["overlap"]
    assist = MergeAssist()
    assist.tick(t, 1)
    lanes[RIGHT] = []
    t.vehicle.couldChangeLane.return_value = False
    assist.tick(t, 2)
    t.vehicle.changeLane.assert_not_called()


def test_no_intervention_for_moving_turn_or_unrelated_route(junction):
    t, lanes = junction
    lanes[RIGHT] = ["next"]
    lanes[UTURN] = ["turn"]
    assist = MergeAssist()
    assist.tick(t, 10)
    t.vehicle.slowDown.assert_not_called()
    t.vehicle.getSpeed.return_value = 0
    t.vehicle.getRoute.return_value = [ROAD, "35114207#5"]
    assist.tick(t, 11)
    t.vehicle.slowDown.assert_not_called()
