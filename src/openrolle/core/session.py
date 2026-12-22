"""The ride control loop: telemetry in, grade out."""

import time
from collections.abc import Callable

from openrolle.core.grade_controller import GradeController
from openrolle.core.models import RideState
from openrolle.core.trainer import Trainer

GradeLookup = Callable[[float], float]
"""Maps ridden distance in metres to the route grade in percent (``Route.grade_at`` in M1)."""

# FTMS transmits grade with 0.01 % resolution; smaller changes are not worth a BLE write.
_GRADE_RESOLUTION = 0.01


class RideSession:
    """Runs one ride: integrates distance and keeps the trainer's grade in sync with the route.

    Per telemetry sample:
      1. ``distance += speed * dt``
      2. ``target = grade_at(distance)``
      3. clamp + rate-limit via ``GradeController``
      4. ``trainer.set_grade`` (only when the grade changed)
      5. publish a ``RideState``
    """

    def __init__(
        self,
        trainer: Trainer,
        grade_at: GradeLookup,
        controller: GradeController | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._trainer = trainer
        self._grade_at = grade_at
        self._controller = controller or GradeController()
        self._clock = clock
        self._state: RideState | None = None
        self._paused = False

    @property
    def state(self) -> RideState | None:
        return self._state

    @property
    def paused(self) -> bool:
        return self._paused

    def pause(self) -> None:
        """Freeze the ride: no distance, no elapsed time, no grade changes, no states."""
        self._paused = True

    def resume(self) -> None:
        self._paused = False

    async def run(self, on_state: Callable[[RideState], None] | None = None) -> RideState | None:
        """Ride until the trainer's telemetry stream ends; return the final state."""
        await self._trainer.connect()

        last: float | None = None
        elapsed_s = 0.0
        distance_m = 0.0
        sent_grade: float | None = None

        async for sample in self._trainer.telemetry():
            now = self._clock()

            # When paused: show telemetry but freeze elapsed/distance
            if self._paused:
                last = now
                target = self._grade_at(distance_m)
                self._state = RideState(
                    elapsed_s=elapsed_s,
                    distance_m=distance_m,
                    target_grade=target,
                    grade=self._controller.current_grade,
                    telemetry=sample,
                )
                if on_state is not None:
                    on_state(self._state)
                continue

            dt = 0.0 if last is None else now - last
            last = now

            elapsed_s += dt
            distance_m += sample.speed_kmh / 3.6 * dt
            target = self._grade_at(distance_m)
            grade = self._controller.update(target, dt)

            if sent_grade is None or abs(grade - sent_grade) >= _GRADE_RESOLUTION:
                await self._trainer.set_grade(grade)
                sent_grade = grade

            self._state = RideState(
                elapsed_s=elapsed_s,
                distance_m=distance_m,
                target_grade=target,
                grade=grade,
                telemetry=sample,
            )
            if on_state is not None:
                on_state(self._state)

        return self._state
