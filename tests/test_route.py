import pytest

from openrolle.core.models import TrackPoint
from openrolle.core.route import Route

# 0.001° latitude ≈ 111.195 m (haversine, R = 6 371 km)
STEP_DEG = 0.001
STEP_M = 111.195


def track(elevations: list[float], lon: float = 8.0) -> list[TrackPoint]:
    """Points heading due north, one every ~111 m."""
    return [TrackPoint(lat=48.0 + i * STEP_DEG, lon=lon, ele=e) for i, e in enumerate(elevations)]


def climb(n: int, grade_percent: float) -> list[float]:
    return [i * STEP_M * grade_percent / 100 for i in range(n)]


def test_length_is_cumulative_great_circle_distance():
    route = Route(track([0.0] * 10))
    assert route.length_m == pytest.approx(9 * STEP_M, rel=1e-3)


def test_constant_climb_gives_constant_grade():
    route = Route(track(climb(20, 5.0)))
    for d in (300.0, 1000.0, 1700.0):
        assert route.grade_at(d) == pytest.approx(5.0, abs=0.05)


def test_noisy_flat_elevation_is_smoothed():
    # Typical GPS logging: a point every ~11 m, elevation jitters ±1 m (raw: up to 18 %).
    points = [
        TrackPoint(lat=48.0 + i * STEP_DEG / 10, lon=8.0, ele=100.0 + (1.0 if i % 2 else -1.0))
        for i in range(200)
    ]
    route = Route(points)
    grades = [route.grade_at(d) for d in range(0, int(route.length_m), 10)]
    assert max(abs(g) for g in grades) < 2.0


def test_short_last_resample_interval_does_not_spike_grade():
    # 205 m with 10 m resampling would leave a 5 m tail; a tiny tail must not create a spike.
    points = [TrackPoint(48.0, 8.0, 100.0), TrackPoint(48.0 + 205.0 / 111_195, 8.0, 100.0)]
    points.append(TrackPoint(points[-1].lat + 0.6 / 111_195, 8.0, 100.06))  # +0.6 m, 10 %
    route = Route(points, smoothing_m=0.0)
    assert abs(route.grade_at(route.length_m)) < 1.0


def test_change_from_flat_to_climb():
    elevations = [0.0] * 10 + [i * STEP_M * 0.08 for i in range(1, 11)]
    route = Route(track(elevations))
    assert route.grade_at(3 * STEP_M) == pytest.approx(0.0, abs=0.1)
    assert route.grade_at(16 * STEP_M) == pytest.approx(8.0, abs=0.1)


def test_grade_outside_route_uses_nearest_end():
    route = Route(track(climb(10, 4.0)))
    assert route.grade_at(-50.0) == pytest.approx(route.grade_at(0.0))
    assert route.grade_at(1e6) == pytest.approx(route.grade_at(route.length_m))


def test_elevation_at_follows_smoothed_profile():
    route = Route(track(climb(20, 5.0)))
    mid = 10 * STEP_M
    assert route.elevation_at(mid) == pytest.approx(mid * 0.05, abs=0.5)


def test_position_at_interpolates_along_track():
    points = track([0.0] * 3)
    route = Route(points)
    assert route.position_at(0.0) == pytest.approx((points[0].lat, points[0].lon))
    assert route.position_at(route.length_m) == pytest.approx((points[-1].lat, points[-1].lon))
    half = route.position_at(STEP_M / 2)
    assert half == pytest.approx((48.0 + STEP_DEG / 2, 8.0), abs=1e-6)


def test_track_lists_points_with_distance_for_the_map():
    route = Route(track([0.0] * 3))
    t = route.track()
    assert len(t) == 3
    assert t[0] == pytest.approx([48.0, 8.0, 0.0])
    assert t[-1][2] == pytest.approx(route.length_m)


def test_duplicate_points_are_ignored():
    points = track([0.0, 5.0, 10.0])
    route = Route([points[0], points[0], points[1], points[1], points[2]])
    assert route.length_m == pytest.approx(2 * STEP_M, rel=1e-3)
    assert len(route.track()) == 3


def test_missing_elevation_counts_as_flat():
    points = [TrackPoint(lat=48.0 + i * STEP_DEG, lon=8.0, ele=None) for i in range(5)]
    route = Route(points)
    assert route.grade_at(200.0) == pytest.approx(0.0)


def test_profile_and_grade_sections_cover_the_route():
    route = Route(track(climb(20, 5.0)))
    profile = route.profile(step_m=100.0)
    assert profile[0][0] == 0.0
    assert profile[-1][0] == pytest.approx(route.length_m)
    sections = route.grade_sections()
    assert sections[0][0] == 0.0
    assert sections[-1][1] == pytest.approx(route.length_m)
    assert all(a[1] == pytest.approx(b[0]) for a, b in zip(sections, sections[1:]))


def test_needs_at_least_two_distinct_points():
    with pytest.raises(ValueError):
        Route([])
    p = TrackPoint(lat=48.0, lon=8.0, ele=0.0)
    with pytest.raises(ValueError):
        Route([p, p])
