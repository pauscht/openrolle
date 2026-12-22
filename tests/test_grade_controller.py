import pytest

from openrolle.core.grade_controller import GradeController


def test_passes_through_grade_within_limits_and_rate():
    ctrl = GradeController(max_change_per_s=100.0)
    assert ctrl.update(5.0, dt=1.0) == pytest.approx(5.0)


def test_clamps_to_van_rysel_d500_max_grade_by_default():
    ctrl = GradeController(max_change_per_s=100.0)
    assert ctrl.update(18.0, dt=1.0) == pytest.approx(12.0)


def test_clamps_to_min_grade():
    ctrl = GradeController(min_grade=-10.0, max_change_per_s=100.0)
    assert ctrl.update(-25.0, dt=1.0) == pytest.approx(-10.0)


def test_limits_rate_of_change_upwards():
    ctrl = GradeController(max_change_per_s=1.0)
    assert ctrl.update(8.0, dt=1.0) == pytest.approx(1.0)
    assert ctrl.update(8.0, dt=2.0) == pytest.approx(3.0)


def test_limits_rate_of_change_downwards():
    ctrl = GradeController(max_change_per_s=1.0, initial_grade=5.0)
    assert ctrl.update(-5.0, dt=0.5) == pytest.approx(4.5)


def test_zero_dt_keeps_current_grade():
    ctrl = GradeController(max_change_per_s=1.0, initial_grade=2.0)
    assert ctrl.update(10.0, dt=0.0) == pytest.approx(2.0)


def test_clamps_before_rate_limiting():
    # Target 20 % is clamped to 12 % first; rate limit then approaches 12, never beyond.
    ctrl = GradeController(max_change_per_s=5.0, initial_grade=10.0)
    assert ctrl.update(20.0, dt=1.0) == pytest.approx(12.0)


def test_current_grade_property_tracks_last_output():
    ctrl = GradeController(max_change_per_s=1.0)
    ctrl.update(3.0, dt=1.0)
    assert ctrl.current_grade == pytest.approx(1.0)


def test_rejects_invalid_limits():
    with pytest.raises(ValueError):
        GradeController(min_grade=5.0, max_grade=-5.0)
    with pytest.raises(ValueError):
        GradeController(max_change_per_s=0.0)


def test_rejects_negative_dt():
    ctrl = GradeController()
    with pytest.raises(ValueError):
        ctrl.update(1.0, dt=-1.0)
