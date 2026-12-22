import pytest

from openrolle.adapters.mock_trainer import MockTrainer
from openrolle.core.grade_controller import GradeController
from openrolle.core.models import RideState, Telemetry
from openrolle.core.session import RideSession


class FakeClock:
    """Returns successive timestamps, one per call."""

    def __init__(self, times: list[float]) -> None:
        self._times = iter(times)

    def __call__(self) -> float:
        return next(self._times)


def flat(_distance_m: float) -> float:
    return 0.0


def fast_controller() -> GradeController:
    return GradeController(max_change_per_s=100.0)


async def test_run_connects_trainer():
    trainer = MockTrainer(max_samples=1, interval_s=0)
    session = RideSession(trainer, flat, clock=FakeClock([0.0]))
    await session.run()  # would raise if telemetry() ran unconnected


async def test_integrates_distance_from_speed():
    # 36 km/h = 10 m/s; samples at t=0, 1, 2, 3.5 -> 35 m
    trainer = MockTrainer(speed_kmh=36.0, max_samples=4, interval_s=0)
    session = RideSession(trainer, flat, clock=FakeClock([0.0, 1.0, 2.0, 3.5]))
    final = await session.run()
    assert final.distance_m == pytest.approx(35.0)
    assert final.elapsed_s == pytest.approx(3.5)


async def test_distance_uses_current_sample_speed():
    script = [
        Telemetry(power_w=0, cadence_rpm=0, speed_kmh=0.0),
        Telemetry(power_w=200, cadence_rpm=90, speed_kmh=36.0),
        Telemetry(power_w=200, cadence_rpm=90, speed_kmh=18.0),
    ]
    trainer = MockTrainer(script=script, interval_s=0)
    session = RideSession(trainer, flat, clock=FakeClock([0.0, 1.0, 2.0]))
    final = await session.run()
    assert final.distance_m == pytest.approx(10.0 + 5.0)


async def test_looks_up_grade_at_current_distance_and_sends_it():
    looked_up: list[float] = []

    def grade_at(distance_m: float) -> float:
        looked_up.append(distance_m)
        return 4.0 if distance_m >= 10.0 else 0.0

    trainer = MockTrainer(speed_kmh=36.0, max_samples=3, interval_s=0)
    session = RideSession(
        trainer, grade_at, controller=fast_controller(), clock=FakeClock([0.0, 1.0, 2.0])
    )
    await session.run()
    assert looked_up == pytest.approx([0.0, 10.0, 20.0])
    assert trainer.grades == [0.0, 4.0]  # unchanged 4.0 at tick 3 is not resent


async def test_grade_is_clamped_to_trainer_max():
    trainer = MockTrainer(max_samples=2, interval_s=0)
    session = RideSession(
        trainer, lambda d: 20.0, controller=fast_controller(), clock=FakeClock([0.0, 1.0])
    )
    final = await session.run()
    assert final.target_grade == pytest.approx(20.0)
    assert final.grade == pytest.approx(12.0)
    assert trainer.grades[-1] == pytest.approx(12.0)


async def test_grade_change_is_rate_limited():
    trainer = MockTrainer(max_samples=4, interval_s=0)
    session = RideSession(
        trainer,
        lambda d: 8.0,
        controller=GradeController(max_change_per_s=1.0),
        clock=FakeClock([0.0, 1.0, 2.0, 3.0]),
    )
    await session.run()
    assert trainer.grades == pytest.approx([0.0, 1.0, 2.0, 3.0])


async def test_default_controller_respects_d500_max_grade():
    trainer = MockTrainer(max_samples=30, interval_s=0)
    session = RideSession(trainer, lambda d: 15.0, clock=FakeClock([float(t) for t in range(30)]))
    final = await session.run()
    assert final.grade == pytest.approx(12.0)
    assert max(trainer.grades) <= 12.0


async def test_publishes_state_each_tick():
    states: list[RideState] = []
    trainer = MockTrainer(power_w=250, cadence_rpm=92, speed_kmh=36.0, max_samples=2, interval_s=0)
    session = RideSession(trainer, flat, clock=FakeClock([10.0, 11.0]))
    await session.run(on_state=states.append)
    assert [s.elapsed_s for s in states] == pytest.approx([0.0, 1.0])
    assert [s.distance_m for s in states] == pytest.approx([0.0, 10.0])
    assert states[-1].telemetry == Telemetry(power_w=250, cadence_rpm=92, speed_kmh=36.0)
    assert session.state == states[-1]


async def test_run_without_samples_returns_none():
    trainer = MockTrainer(script=[], interval_s=0)
    session = RideSession(trainer, flat, clock=FakeClock([]))
    assert await session.run() is None
    assert session.state is None


async def test_runs_with_real_clock_and_mock_trainer():
    # Smoke test: real asyncio sleeps and time.monotonic, no fakes.
    trainer = MockTrainer(speed_kmh=36.0, max_samples=3, interval_s=0.01)
    final = await RideSession(trainer, lambda d: 2.0).run()
    assert final.distance_m > 0
    assert trainer.grades  # something was sent


class ScriptedClock:
    """Like FakeClock, but runs an action right before returning the n-th timestamp."""

    def __init__(self, times: list[float], actions: dict[int, object]) -> None:
        self._times = times
        self._actions = actions
        self._calls = 0

    def __call__(self) -> float:
        action = self._actions.get(self._calls)
        if action is not None:
            action()
        t = self._times[self._calls]
        self._calls += 1
        return t


async def test_pause_freezes_distance_and_elapsed_time():
    # 36 km/h = 10 m/s, one tick per second; paused for ticks 2 and 3 (t=2, t=3).
    trainer = MockTrainer(speed_kmh=36.0, max_samples=6, interval_s=0)
    states: list[RideState] = []
    clock_actions: dict[int, object] = {}
    clock = ScriptedClock([0.0, 1.0, 2.0, 3.0, 4.0, 5.0], clock_actions)
    session = RideSession(trainer, flat, clock=clock)
    clock_actions[2] = session.pause
    clock_actions[4] = session.resume
    final = await session.run(on_state=states.append)
    assert final.distance_m == pytest.approx(30.0)  # 3 active seconds after t=0
    assert final.elapsed_s == pytest.approx(3.0)
    # All samples published, but paused samples have frozen distance/elapsed
    assert len(states) == 6
    assert states[2].distance_m == pytest.approx(10.0)  # paused at 10m (1s * 10m/s)
    assert states[3].distance_m == pytest.approx(10.0)  # still 10m (paused)


async def test_grade_is_not_changed_while_paused():
    trainer = MockTrainer(speed_kmh=36.0, max_samples=4, interval_s=0)
    clock_actions: dict[int, object] = {}
    session = RideSession(
        trainer,
        lambda d: 5.0 if d > 5 else 0.0,
        controller=fast_controller(),
        clock=ScriptedClock([0.0, 1.0, 2.0, 3.0], clock_actions),
    )
    clock_actions[1] = session.pause
    await session.run()
    assert trainer.grades == [0.0]
    assert session.paused is True
