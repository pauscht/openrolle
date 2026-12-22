"""Plain data types shared by the core and the adapters."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Telemetry:
    """One sample from the trainer."""

    power_w: int
    cadence_rpm: float
    speed_kmh: float


@dataclass(frozen=True)
class RideState:
    """Snapshot of the ride after one control-loop tick."""

    elapsed_s: float
    distance_m: float
    target_grade: float
    grade: float
    telemetry: Telemetry


@dataclass(frozen=True)
class TrackPoint:
    """One point of a route as it comes from a GPX file."""

    lat: float
    lon: float
    ele: float | None = None
