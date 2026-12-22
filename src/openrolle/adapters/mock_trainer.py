"""Hardware-free trainer for tests and demos."""

import asyncio
from collections.abc import AsyncIterator, Sequence

from openrolle.core.grade_controller import D500_MAX_GRADE
from openrolle.core.models import Telemetry


class MockTrainer:
    """Emits constant or scripted telemetry and records the grades it receives.

    With ``script`` the samples are replayed once; otherwise a constant sample is
    emitted ``max_samples`` times (forever if ``None``).
    """

    def __init__(
        self,
        power_w: int = 200,
        cadence_rpm: float = 90.0,
        speed_kmh: float = 30.0,
        *,
        script: Sequence[Telemetry] | None = None,
        max_samples: int | None = None,
        interval_s: float = 1.0,
        max_grade: float = D500_MAX_GRADE,
    ) -> None:
        self._constant = Telemetry(power_w=power_w, cadence_rpm=cadence_rpm, speed_kmh=speed_kmh)
        self._script = list(script) if script is not None else None
        self._max_samples = max_samples
        self._interval_s = interval_s
        self._max_grade = max_grade
        self._connected = False
        self.grades: list[float] = []

    @property
    def current_grade(self) -> float | None:
        return self.grades[-1] if self.grades else None

    async def connect(self) -> None:
        self._connected = True

    async def telemetry(self) -> AsyncIterator[Telemetry]:
        self._require_connected()
        for i, sample in enumerate(self._samples()):
            if i > 0 and self._interval_s > 0:
                await asyncio.sleep(self._interval_s)
            yield sample

    async def set_grade(self, grade_percent: float) -> None:
        self._require_connected()
        if grade_percent > self._max_grade:
            raise ValueError(f"grade {grade_percent} % exceeds trainer max {self._max_grade} %")
        self.grades.append(grade_percent)

    def _samples(self):
        if self._script is not None:
            yield from self._script
            return
        i = 0
        while self._max_samples is None or i < self._max_samples:
            yield self._constant
            i += 1

    def _require_connected(self) -> None:
        if not self._connected:
            raise RuntimeError("trainer not connected; call connect() first")
