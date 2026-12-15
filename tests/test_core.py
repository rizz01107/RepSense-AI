"""Unit tests for the pure pose maths: angles, rep counting, form checks.

These modules need only numpy, so CI does not install MediaPipe/YOLO.
"""
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "repsense-AI" / "backend"))

from core.angle_calculator import AngleCalculator, raw_angle
from core.form_checker import FormChecker
from core import rep_counter as rc


def pt(x, y, visibility=1.0):
    return {"x": x, "y": y, "visibility": visibility}


# --- raw_angle -------------------------------------------------------------

def test_raw_angle_right_angle():
    assert raw_angle((1, 0), (0, 0), (0, 1)) == pytest.approx(90.0)


def test_raw_angle_straight_and_folded():
    assert raw_angle((-1, 0), (0, 0), (1, 0)) == pytest.approx(180.0)
    assert raw_angle((1, 0), (0, 0), (2, 0)) == pytest.approx(0.0)


def test_raw_angle_is_symmetric():
    assert raw_angle((1, 1), (0, 0), (0, 1)) == pytest.approx(
        raw_angle((0, 1), (0, 0), (1, 1)))


# --- AngleCalculator smoothing ---------------------------------------------

def test_first_reading_is_returned_unsmoothed():
    calc = AngleCalculator()
    assert calc.angle("knee", pt(1, 0), pt(0, 0), pt(0, 1)) == pytest.approx(90.0)


def test_outlier_jump_is_rejected():
    calc = AngleCalculator()
    calc.angle("knee", pt(1, 0), pt(0, 0), pt(0, 1))          # 90 degrees
    # Next frame claims 0 degrees: a >40 degree jump in one frame is noise.
    assert calc.angle("knee", pt(1, 0), pt(0, 0), pt(2, 0)) == pytest.approx(90.0)


def test_low_visibility_returns_last_known_value():
    calc = AngleCalculator()
    calc.angle("knee", pt(1, 0), pt(0, 0), pt(0, 1))
    hidden = pt(0, 1, visibility=0.1)
    assert calc.angle("knee", pt(1, 0), pt(0, 0), hidden) == pytest.approx(90.0)


def test_all_angles_keeps_zero_degree_knee():
    """Regression: 0 degrees is falsy but valid; the averaged knee was dropped."""
    calc = AngleCalculator()
    kp = {
        "left_hip": pt(0, 1), "left_knee": pt(0, 0), "left_ankle": pt(0, 2),
        "right_hip": pt(1, 1), "right_knee": pt(1, 0), "right_ankle": pt(1, 2),
    }
    angles = calc.all_angles(kp)
    assert angles["left_knee"] == pytest.approx(0.0)
    assert angles["knee"] == pytest.approx(0.0)


def test_all_angles_empty_input():
    assert AngleCalculator().all_angles({}) == {}


# --- RepCounter --------------------------------------------------------------

class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def time(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def drive(counter, clock, values, step=0.3):
    out = None
    for value in values:
        clock.advance(step)
        out = counter.update({"knee": value})
    return out


def test_squat_counts_one_rep_per_full_cycle():
    clock = FakeClock()
    counter = rc.RepCounter("Squat")
    with mock.patch.object(rc.time, "time", clock.time):
        # stand -> descend -> bottom (counts) -> rise -> stand
        out = drive(counter, clock, [170, 110, 100, 120, 160])
        assert out["count"] == 1
        assert out["state"] == "READY"
        out = drive(counter, clock, [110, 100, 120, 160])
        assert out["count"] == 2


def test_partial_squat_does_not_count():
    clock = FakeClock()
    counter = rc.RepCounter("Squat")
    with mock.patch.object(rc.time, "time", clock.time):
        out = drive(counter, clock, [170, 110, 130, 170])  # never reaches bottom
        assert out["count"] == 0


def test_missing_angle_is_ignored():
    counter = rc.RepCounter("Squat")
    out = counter.update({})
    assert out["count"] == 0 and out["angle"] is None


def test_plank_is_timed_not_counted():
    counter = rc.RepCounter("Plank")
    out = counter.update({"back": 175})
    assert out["count"] == 0 and out["rep"] is False


def test_reset_clears_count():
    clock = FakeClock()
    counter = rc.RepCounter("Squat")
    with mock.patch.object(rc.time, "time", clock.time):
        drive(counter, clock, [170, 110, 100, 120, 160])
    counter.reset()
    assert counter.count == 0 and counter.state == "READY"


# --- FormChecker -------------------------------------------------------------

def test_squat_shallow_depth_warns_and_deducts():
    feedback, score = FormChecker().check("Squat", {"knee": 140, "back": 170}, phase="down")
    assert [f.severity for f in feedback] == ["warning"]
    assert score == 80


def test_deadlift_round_back_is_an_error():
    feedback, score = FormChecker().check("Deadlift", {"back": 140})
    assert feedback[0].severity == "error"
    assert score == 65


def test_good_form_scores_100():
    feedback, score = FormChecker().check("Deadlift", {"back": 175})
    assert feedback[0].severity == "good" and score == 100


def test_unknown_exercise_gets_generic_feedback():
    feedback, score = FormChecker().check("Zumba", {})
    assert score == 100 and feedback[0].joint == "overall"
