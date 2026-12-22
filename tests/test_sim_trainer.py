import pytest

from openrolle.adapters.sim_trainer import SimulatedTrainer, auto_power_w, steady_speed_kmh
from openrolle.core.trainer import Trainer


# --- physics (mock only) ---------------------------------------------------


def test_flat_200w_is_a_plausible_speed():
    assert 30.0 <= steady_speed_kmh(200, 0.0) <= 38.0


def test_more_power_is_faster():
    assert steady_speed_kmh(300, 0.0) > steady_speed_kmh(150, 0.0)


def test_steeper_is_slower():
    assert steady_speed_kmh(200, 8.0) < steady_speed_kmh(200, 2.0) < steady_speed_kmh(200, 0.0)


def test_no_power_on_flat_means_standing_still():
    assert steady_speed_kmh(0, 0.0) == pytest.approx(0.0, abs=0.1)


def test_coasting_downhill_still_rolls():
    assert steady_speed_kmh(0, -6.0) > 20.0


# --- auto power from FTP ---------------------------------------------------


def test_auto_power_on_flat_is_65_percent_ftp():
    assert auto_power_w(ftp_w=200, grade_percent=0.0) == 130


def test_auto_power_rises_uphill_and_is_capped_at_95_percent():
    assert auto_power_w(200, 4.0) > auto_power_w(200, 0.0)
    assert auto_power_w(200, 12.0) == 190


def test_auto_power_drops_downhill_with_floor_at_40_percent():
    assert auto_power_w(200, -3.0) < auto_power_w(200, 0.0)
    assert auto_power_w(200, -10.0) == 80


# --- trainer behaviour -----------------------------------------------------


async def take(trainer: SimulatedTrainer, n: int):
    out = []
    async for t in trainer.telemetry():
        out.append(t)
        if len(out) == n:
            break
    return out


def test_satisfies_trainer_protocol():
    assert isinstance(SimulatedTrainer(), Trainer)


async def test_requires_connect():
    trainer = SimulatedTrainer(interval_s=0)
    with pytest.raises(RuntimeError):
        await take(trainer, 1)
    with pytest.raises(RuntimeError):
        await trainer.set_grade(1.0)


async def test_rejects_grade_beyond_d500_max():
    trainer = SimulatedTrainer()
    await trainer.connect()
    with pytest.raises(ValueError):
        await trainer.set_grade(12.5)


async def test_manual_mode_uses_slider_power():
    trainer = SimulatedTrainer(mode="manual", manual_power_w=250, interval_s=0)
    await trainer.connect()
    (sample,) = await take(trainer, 1)
    assert sample.power_w == 250


async def test_auto_mode_power_follows_ftp_and_grade():
    trainer = SimulatedTrainer(mode="auto", ftp_w=300, interval_s=0)
    await trainer.connect()
    await trainer.set_grade(0.0)
    (flat,) = await take(trainer, 1)
    await trainer.set_grade(10.0)
    (climb,) = await take(trainer, 1)
    assert flat.power_w == auto_power_w(300, 0.0)
    assert climb.power_w == auto_power_w(300, 10.0)


async def test_settings_can_change_while_riding():
    trainer = SimulatedTrainer(mode="manual", manual_power_w=100, interval_s=0)
    await trainer.connect()
    await take(trainer, 1)
    trainer.manual_power_w = 300
    (sample,) = await take(trainer, 1)
    assert sample.power_w == 300


async def test_speed_approaches_steady_state_with_inertia():
    trainer = SimulatedTrainer(mode="manual", manual_power_w=200, interval_s=0)
    await trainer.connect()
    samples = await take(trainer, 60)
    speeds = [s.speed_kmh for s in samples]
    assert speeds[0] < speeds[5] < speeds[-1]  # accelerates from standstill
    assert speeds[-1] == pytest.approx(steady_speed_kmh(200, 0.0), rel=0.02)


async def test_speed_drops_after_grade_increase():
    trainer = SimulatedTrainer(mode="manual", manual_power_w=200, interval_s=0)
    await trainer.connect()
    flat = (await take(trainer, 60))[-1].speed_kmh
    await trainer.set_grade(8.0)
    climb = (await take(trainer, 60))[-1].speed_kmh
    assert climb < flat / 2


async def test_cadence_is_zero_without_power():
    trainer = SimulatedTrainer(mode="manual", manual_power_w=0, interval_s=0)
    await trainer.connect()
    (sample,) = await take(trainer, 1)
    assert sample.cadence_rpm == 0
    trainer.manual_power_w = 200
    (sample,) = await take(trainer, 1)
    assert sample.cadence_rpm > 0


async def test_stop_ends_telemetry_and_start_allows_new_stream():
    trainer = SimulatedTrainer(interval_s=0)
    await trainer.connect()
    seen = 0
    async for _ in trainer.telemetry():
        seen += 1
        if seen == 3:
            trainer.stop()
    assert seen == 3
    assert len(await take(trainer, 2)) == 2  # a new stream runs again


async def test_rejects_unknown_mode():
    with pytest.raises(ValueError):
        SimulatedTrainer(mode="turbo")
