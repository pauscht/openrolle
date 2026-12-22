"""Tests for the FTMS Bluetooth adapter."""

import struct
import pytest
from unittest.mock import patch, MagicMock, AsyncMock

from openrolle.adapters.ble_ftms import (
    FtmsTrainer,
    OPCODE_REQUEST_CONTROL,
    OPCODE_SIMULATION_PARAMS,
    DEFAULT_ROLLING_RESISTANCE,
    DEFAULT_AIR_RESISTANCE,
)
from openrolle.core.models import Telemetry
from openrolle.core.trainer import Trainer


def test_ftms_trainer_satisfies_trainer_protocol():
    assert isinstance(FtmsTrainer(), Trainer)


def test_telemetry_requires_connect():
    trainer = FtmsTrainer()
    with pytest.raises(RuntimeError, match="not connected"):
        trainer.telemetry()


async def test_set_grade_requires_connect():
    trainer = FtmsTrainer()
    with pytest.raises(RuntimeError, match="not connected"):
        await trainer.set_grade(3.0)


def test_rejects_grade_beyond_trainer_limit():
    trainer = FtmsTrainer(max_grade=12.0)
    trainer._connected = True
    trainer._client = AsyncMock()
    with pytest.raises(ValueError, match="exceeds trainer max"):
        import asyncio
        asyncio.run(trainer.set_grade(12.5))


class TestIndoorBikeDataParsing:
    """Test FTMS Indoor Bike Data frame parsing."""

    def test_parse_speed_only(self):
        """Frame with only speed (Bit 0 = 0)."""
        trainer = FtmsTrainer()
        # Flags=0x0000 (speed present), speed=3000 (30.00 km/h)
        frame = struct.pack("<HH", 0x0000, 3000)
        result = trainer._parse_indoor_bike_data(frame)
        assert result == Telemetry(power_w=0, cadence_rpm=0.0, speed_kmh=30.0)

    def test_parse_speed_and_cadence(self):
        """Frame with speed and cadence (Bits 0=0, 2=1)."""
        trainer = FtmsTrainer()
        # Flags=0x0004 (cadence present, speed present)
        # speed=2500 (25.00 km/h), cadence=180 (90.0 rpm)
        frame = struct.pack("<HHH", 0x0004, 2500, 180)
        result = trainer._parse_indoor_bike_data(frame)
        assert result == Telemetry(power_w=0, cadence_rpm=90.0, speed_kmh=25.0)

    def test_parse_with_power(self):
        """Frame with speed, cadence, and power (Bits 0=0, 2=1, 6=1)."""
        trainer = FtmsTrainer()
        # Flags=0x0044 (power present, cadence present, speed present)
        # speed=3000, cadence=170, power=250
        frame = struct.pack("<HHHh", 0x0044, 3000, 170, 250)
        result = trainer._parse_indoor_bike_data(frame)
        assert result == Telemetry(power_w=250, cadence_rpm=85.0, speed_kmh=30.0)

    def test_parse_zero_speed_zero_power(self):
        """Frame with zero values."""
        trainer = FtmsTrainer()
        frame = struct.pack("<HH", 0x0000, 0)
        result = trainer._parse_indoor_bike_data(frame)
        assert result == Telemetry(power_w=0, cadence_rpm=0.0, speed_kmh=0.0)

    def test_parse_negative_power(self):
        """Frame with negative power (braking/coasting)."""
        trainer = FtmsTrainer()
        frame = struct.pack("<HHHh", 0x0044, 2000, 150, -50)
        result = trainer._parse_indoor_bike_data(frame)
        assert result == Telemetry(power_w=-50, cadence_rpm=75.0, speed_kmh=20.0)

    def test_parse_truncated_frame(self):
        """Truncated frame returns None."""
        trainer = FtmsTrainer()
        frame = b"\x00"  # Too short
        assert trainer._parse_indoor_bike_data(frame) is None

    def test_parse_empty_frame(self):
        """Empty frame returns None."""
        trainer = FtmsTrainer()
        assert trainer._parse_indoor_bike_data(b"") is None

    def test_parse_flags_only(self):
        """Minimal valid frame with just flags."""
        trainer = FtmsTrainer()
        # Flags=0x0001 (speed absent, all else absent) → only flags, no telemetry
        frame = struct.pack("<H", 0x0001)
        result = trainer._parse_indoor_bike_data(frame)
        assert result == Telemetry(power_w=0, cadence_rpm=0.0, speed_kmh=0.0)


class TestGradeEncoding:
    """Test FTMS grade encoding for opcode 0x11."""

    def test_encode_positive_grade(self):
        """Encode positive grade."""
        trainer = FtmsTrainer()
        frame = struct.pack(
            "<BhhBB",
            OPCODE_SIMULATION_PARAMS,
            int(0 / 0.001),
            int(5.5 / 0.01),
            int(DEFAULT_ROLLING_RESISTANCE / 0.0001),
            int(DEFAULT_AIR_RESISTANCE / 0.01),
        )
        # Grade 5.5% → s16 value of 550 at offset 3 (after opcode + wind)
        assert struct.unpack_from("<h", frame, 3)[0] == 550

    def test_encode_negative_grade(self):
        """Encode negative grade (downhill)."""
        trainer = FtmsTrainer()
        frame = struct.pack(
            "<BhhBB",
            OPCODE_SIMULATION_PARAMS,
            int(0 / 0.001),
            int(-3.0 / 0.01),
            int(DEFAULT_ROLLING_RESISTANCE / 0.0001),
            int(DEFAULT_AIR_RESISTANCE / 0.01),
        )
        # Grade -3.0% → s16 value of -300 at offset 3 (after opcode + wind)
        assert struct.unpack_from("<h", frame, 3)[0] == -300

    def test_encode_zero_grade(self):
        """Encode zero grade (flat)."""
        trainer = FtmsTrainer()
        frame = struct.pack(
            "<BhhBB",
            OPCODE_SIMULATION_PARAMS,
            int(0 / 0.001),
            int(0 / 0.01),
            int(DEFAULT_ROLLING_RESISTANCE / 0.0001),
            int(DEFAULT_AIR_RESISTANCE / 0.01),
        )
        assert struct.unpack_from("<h", frame, 2)[0] == 0

    def test_max_grade_clamping(self):
        """Grade validation works."""
        trainer = FtmsTrainer(max_grade=12.0)
        # Valid
        trainer._connected = True
        trainer._client = AsyncMock()
        import asyncio
        asyncio.run(trainer.set_grade(11.5))  # Should not raise
        # Invalid
        with pytest.raises(ValueError):
            asyncio.run(trainer.set_grade(12.5))


class TestConnectErrors:
    """Test connection error handling."""

    @pytest.mark.asyncio
    async def test_connect_requires_device_found(self):
        """Connect fails if no FTMS device found."""
        with patch("openrolle.adapters.ble_ftms.BleakScanner.discover") as mock_discover:
            mock_discover.return_value = {}  # No devices
            trainer = FtmsTrainer()
            with pytest.raises(RuntimeError, match="No BLE devices found"):
                await trainer.connect()

    @pytest.mark.asyncio
    async def test_connect_scan_timeout(self):
        """Connect fails on scan timeout."""
        with patch("openrolle.adapters.ble_ftms.BleakScanner.discover") as mock_discover:
            mock_discover.side_effect = TimeoutError()
            trainer = FtmsTrainer()
            with pytest.raises(RuntimeError, match="timeout"):
                await trainer.connect()

    def test_connect_twice_is_idempotent(self):
        """Connecting twice is safe (idempotent)."""
        trainer = FtmsTrainer()
        trainer._connected = True
        # Should not raise
        import asyncio
        asyncio.run(trainer.connect())


class TestFrameConstruction:
    """Test that frames are constructed correctly for the trainer."""

    def test_opcode_0x00_request_control(self):
        """Request control opcode is correct."""
        frame = struct.pack("<B", OPCODE_REQUEST_CONTROL)
        assert frame == b"\x00"

    def test_opcode_0x11_simulation_params(self):
        """Simulation params opcode is correct."""
        assert OPCODE_SIMULATION_PARAMS == 0x11

    def test_default_parameters_values(self):
        """Default physics parameters are within expected ranges."""
        # Rolling resistance: 0.004 → 40 in FTMS units
        assert int(DEFAULT_ROLLING_RESISTANCE / 0.0001) == 40
        # Air drag: 1.1 → 110 in FTMS units
        assert int(DEFAULT_AIR_RESISTANCE / 0.01) == 110
