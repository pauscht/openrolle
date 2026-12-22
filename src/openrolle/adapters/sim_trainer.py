"""Simulated trainer for the browser demo: rider power -> speed via simple physics.

The physics lives here only. With a real FTMS trainer the trainer itself turns the
grade into resistance and reports the resulting speed.
"""

import asyncio
import math
from collections.abc import AsyncIterator
from typing import Literal

from openrolle.core.grade_controller import D500_MAX_GRADE
from openrolle.core.models import Telemetry

Mode = Literal["auto", "manual"]

MASS_KG = 85.0  # rider + bike
CRR = 0.004
CDA_M2 = 0.32
AIR_DENSITY = 1.2
G = 9.81
SPEED_TIME_CONSTANT_S = 3.0  # crude inertia: how fast speed follows power/grade
CADENCE_RPM = 88.0


def steady_speed_kmh(power_w: float, grade_percent: float) -> float:
    """Speed at which rider power balances gravity, rolling and air resistance."""
    theta = math.atan(grade_percent / 100.0)
    linear = MASS_KG * G * (CRR * math.cos(theta) + math.sin(theta))
    cubic = 0.5 * AIR_DENSITY * CDA_M2

    def surplus(v: float) -> float:
        return linear * v + cubic * v**3 - power_w

    lo, hi = 0.0, 40.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if surplus(mid) < 0:
            lo = mid
        else:
            hi = mid
    return lo * 3.6


def auto_power_w(ftp_w: float, grade_percent: float) -> int:
    """Typical rider effort: 65 % FTP on the flat, harder uphill, easier downhill."""
    intensity = min(max(0.65 + 0.03 * grade_percent, 0.40), 0.95)
    return round(ftp_w * intensity)


class SimulatedTrainer:
    def __init__(
        self,
        *,
        mode: Mode = "auto",
        ftp_w: int = 200,
        manual_power_w: int = 150,
        interval_s: float = 1.0,
        sim_dt_s: float = 1.0,
        max_grade: float = D500_MAX_GRADE,
    ) -> None:
        if mode not in ("auto", "manual"):
            raise ValueError(f"unknown mode {mode!r}")
        self.mode: Mode = mode
        self.ftp_w = ftp_w
        self.manual_power_w = manual_power_w
        self._interval_s = interval_s
        self._sim_dt_s = sim_dt_s
        self._max_grade = max_grade
        self._grade = 0.0
        self._speed_kmh = 0.0
        self._connected = False
        self._stopped = False

    async def connect(self) -> None:
        self._connected = True

    def stop(self) -> None:
        """End the current telemetry stream after the current sample."""
        self._stopped = True

    def reset(self) -> None:
        """Back to standstill on the flat (for a new ride)."""
        self._speed_kmh = 0.0
        self._grade = 0.0

    def current_power_w(self) -> int:
        if self.mode == "manual":
            return self.manual_power_w
        return auto_power_w(self.ftp_w, self._grade)

    async def telemetry(self) -> AsyncIterator[Telemetry]:
        self._require_connected()
        self._stopped = False
        first = True
        while not self._stopped:
            if not first and self._interval_s > 0:
                await asyncio.sleep(self._interval_s)
                if self._stopped:
                    break
            first = False
            yield self._step()

    async def set_grade(self, grade_percent: float) -> None:
        self._require_connected()
        if grade_percent > self._max_grade:
            raise ValueError(f"grade {grade_percent} % exceeds trainer max {self._max_grade} %")
        self._grade = grade_percent

    def _step(self) -> Telemetry:
        power = self.current_power_w()
        target = steady_speed_kmh(power, self._grade)
        blend = min(1.0, self._sim_dt_s / SPEED_TIME_CONSTANT_S)
        self._speed_kmh += (target - self._speed_kmh) * blend
        cadence = CADENCE_RPM if power > 0 else 0.0
        return Telemetry(power_w=power, cadence_rpm=cadence, speed_kmh=self._speed_kmh)

    def _require_connected(self) -> None:
        if not self._connected:
            raise RuntimeError("trainer not connected; call connect() first")
