import pytest

from openrolle.adapters.mock_trainer import MockTrainer
from openrolle.core.models import Telemetry
from openrolle.core.trainer import Trainer


async def collect(trainer: MockTrainer) -> list[Telemetry]:
    return [t async for t in trainer.telemetry()]


def test_mock_trainer_satisfies_trainer_protocol():
    assert isinstance(MockTrainer(), Trainer)


async def test_telemetry_requires_connect():
    trainer = MockTrainer(max_samples=1, interval_s=0)
    with pytest.raises(RuntimeError):
        await collect(trainer)


async def test_set_grade_requires_connect():
    trainer = MockTrainer()
    with pytest.raises(RuntimeError):
        await trainer.set_grade(3.0)


async def test_emits_configured_constant_telemetry():
    trainer = MockTrainer(power_w=210, cadence_rpm=88.5, speed_kmh=31.2, max_samples=3, interval_s=0)
    await trainer.connect()
    samples = await collect(trainer)
    assert samples == [Telemetry(power_w=210, cadence_rpm=88.5, speed_kmh=31.2)] * 3


async def test_replays_scripted_telemetry():
    script = [
        Telemetry(power_w=100, cadence_rpm=70, speed_kmh=20),
        Telemetry(power_w=300, cadence_rpm=95, speed_kmh=38),
    ]
    trainer = MockTrainer(script=script, interval_s=0)
    await trainer.connect()
    assert await collect(trainer) == script


async def test_records_grades_sent():
    trainer = MockTrainer()
    await trainer.connect()
    await trainer.set_grade(2.5)
    await trainer.set_grade(-1.0)
    assert trainer.grades == [2.5, -1.0]
    assert trainer.current_grade == -1.0


async def test_rejects_grade_beyond_trainer_limit():
    # Mirrors the real D500: the trainer cannot simulate more than 12 %.
    trainer = MockTrainer(max_grade=12.0)
    await trainer.connect()
    with pytest.raises(ValueError):
        await trainer.set_grade(12.5)


async def test_waits_interval_between_samples(monkeypatch):
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr("openrolle.adapters.mock_trainer.asyncio.sleep", fake_sleep)
    trainer = MockTrainer(max_samples=3, interval_s=1.0)
    await trainer.connect()
    await collect(trainer)
    assert sleeps == [1.0, 1.0]
