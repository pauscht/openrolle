"""A ridable route: distance along the track -> grade, elevation and position."""

import bisect
import math
from collections.abc import Sequence

from openrolle.core.models import TrackPoint

EARTH_RADIUS_M = 6_371_000.0
MIN_POINT_SPACING_M = 0.01


def haversine_m(a: TrackPoint, b: TrackPoint) -> float:
    lat1, lat2 = math.radians(a.lat), math.radians(b.lat)
    dlat = lat2 - lat1
    dlon = math.radians(b.lon - a.lon)
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(h))


def _interp(xs: Sequence[float], ys: Sequence[float], x: float) -> float:
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    i = bisect.bisect_right(xs, x)
    x0, x1 = xs[i - 1], xs[i]
    f = (x - x0) / (x1 - x0)
    return ys[i - 1] + f * (ys[i] - ys[i - 1])


def _fill_missing(values: list[float | None]) -> list[float]:
    """Missing elevations take the nearest known one; none at all means flat at 0 m."""
    known = [v for v in values if v is not None]
    if not known:
        return [0.0] * len(values)
    out: list[float] = []
    last = known[0]
    for v in values:
        last = v if v is not None else last
        out.append(last)
    return out


class Route:
    """GPS track with smoothed elevation.

    Elevation is resampled every ``resample_m`` and smoothed with a moving average over
    ``smoothing_m`` (GPX elevation is noisy; without this the resistance would jump).
    """

    def __init__(
        self,
        points: Sequence[TrackPoint],
        name: str = "Strecke",
        resample_m: float = 10.0,
        smoothing_m: float = 100.0,
    ) -> None:
        self.name = name
        self._points: list[TrackPoint] = []
        self._dist: list[float] = []
        for p in points:
            if not self._points:
                self._points.append(p)
                self._dist.append(0.0)
                continue
            step = haversine_m(self._points[-1], p)
            if step < MIN_POINT_SPACING_M:
                continue
            self._points.append(p)
            self._dist.append(self._dist[-1] + step)
        if len(self._points) < 2:
            raise ValueError("route needs at least two distinct points")
        self.length_m = self._dist[-1]

        raw = _fill_missing([p.ele for p in self._points])
        # Evenly spaced samples (~resample_m apart) so no tiny last interval spikes the grade.
        n = max(1, round(self.length_m / resample_m))
        self._xs = [self.length_m * i / n for i in range(n + 1)]
        resampled = [_interp(self._dist, raw, x) for x in self._xs]
        self._ele = self._smooth(resampled, smoothing_m / 2)
        self._grades = [
            (self._ele[i + 1] - self._ele[i]) / (self._xs[i + 1] - self._xs[i]) * 100.0
            for i in range(len(self._xs) - 1)
        ]

    def _smooth(self, values: list[float], half_window_m: float) -> list[float]:
        out = []
        lo = hi = 0
        total = 0.0
        for x in self._xs:
            while hi < len(self._xs) and self._xs[hi] <= x + half_window_m:
                total += values[hi]
                hi += 1
            while self._xs[lo] < x - half_window_m:
                total -= values[lo]
                lo += 1
            out.append(total / (hi - lo))
        return out

    # --- lookups -----------------------------------------------------------

    def grade_at(self, distance_m: float) -> float:
        i = bisect.bisect_right(self._xs, distance_m) - 1
        return self._grades[min(max(i, 0), len(self._grades) - 1)]

    def elevation_at(self, distance_m: float) -> float:
        return _interp(self._xs, self._ele, distance_m)

    def position_at(self, distance_m: float) -> tuple[float, float]:
        lat = _interp(self._dist, [p.lat for p in self._points], distance_m)
        lon = _interp(self._dist, [p.lon for p in self._points], distance_m)
        return lat, lon

    # --- for the UI ----------------------------------------------------------

    def track(self) -> list[list[float]]:
        """[lat, lon, distance_m] per point, for drawing the map."""
        return [[p.lat, p.lon, d] for p, d in zip(self._points, self._dist)]

    def profile(self, step_m: float = 25.0) -> list[tuple[float, float]]:
        n = math.ceil(self.length_m / step_m)
        distances = [min(i * step_m, self.length_m) for i in range(n + 1)]
        return [(d, self.elevation_at(d)) for d in distances]

    def grade_sections(self, step_m: float = 50.0) -> list[tuple[float, float, float]]:
        """(start_m, end_m, average grade) every ``step_m``, for colouring the profile."""
        n = max(1, round(self.length_m / step_m))
        bounds = [self.length_m * i / n for i in range(n + 1)]
        return [
            (a, b, (self.elevation_at(b) - self.elevation_at(a)) / (b - a) * 100.0)
            for a, b in zip(bounds, bounds[1:])
        ]
