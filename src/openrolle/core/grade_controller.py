"""Turns a raw route grade into a grade that is safe to send to the trainer."""

# Van Rysel D500 (FTMS) supports up to 12 % simulated grade.
D500_MAX_GRADE = 12.0
DEFAULT_MIN_GRADE = -10.0
DEFAULT_MAX_CHANGE_PER_S = 1.0


class GradeController:
    """Clamps the target grade to the trainer's range and limits its rate of change."""

    def __init__(
        self,
        min_grade: float = DEFAULT_MIN_GRADE,
        max_grade: float = D500_MAX_GRADE,
        max_change_per_s: float = DEFAULT_MAX_CHANGE_PER_S,
        initial_grade: float = 0.0,
    ) -> None:
        if min_grade >= max_grade:
            raise ValueError("min_grade must be below max_grade")
        if max_change_per_s <= 0:
            raise ValueError("max_change_per_s must be positive")
        self.min_grade = min_grade
        self.max_grade = max_grade
        self.max_change_per_s = max_change_per_s
        self._current = initial_grade

    @property
    def current_grade(self) -> float:
        return self._current

    def update(self, target_grade: float, dt: float) -> float:
        """Advance by ``dt`` seconds towards ``target_grade`` and return the new grade."""
        if dt < 0:
            raise ValueError("dt must not be negative")
        target = min(max(target_grade, self.min_grade), self.max_grade)
        max_step = self.max_change_per_s * dt
        step = min(max(target - self._current, -max_step), max_step)
        self._current += step
        return self._current
