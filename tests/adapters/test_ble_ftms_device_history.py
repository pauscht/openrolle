"""Tests for FtmsTrainer auto-reconnect functionality."""

import asyncio
from unittest.mock import Mock, AsyncMock, MagicMock, patch
from pathlib import Path

import pytest

from openrolle.adapters.ble_ftms import FtmsTrainer
from openrolle.adapters.device_store import DeviceStore
from openrolle.adapters.models import Device, DeviceType, Base
from sqlalchemy import create_engine


def _create_test_db(tmp_path: Path):
    """Create in-memory test database."""
    db_file = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(engine)
    return engine


@pytest.mark.asyncio
async def test_ftms_trainer_connect_with_device_store(tmp_path):
    """FtmsTrainer.connect() accepts and uses device_store parameter."""
    engine = _create_test_db(tmp_path)
    device_store = DeviceStore(engine)

    # Create trainer with device store
    trainer = FtmsTrainer(device_store=device_store)

    # Should not crash
    assert trainer._device_store == device_store


@pytest.mark.asyncio
async def test_ftms_trainer_falls_back_to_scan_if_no_saved_devices(tmp_path):
    """FtmsTrainer.connect() falls back to scan if no saved devices."""
    engine = _create_test_db(tmp_path)
    device_store = DeviceStore(engine)

    with patch('openrolle.adapters.ble_ftms.BleakScanner') as mock_scanner:
        # Mock a device discovery
        mock_device = MagicMock()
        mock_device.name = "D500"
        mock_device.address = "AA:BB:CC:DD:EE:FF"
        mock_scanner.discover = AsyncMock(return_value=[mock_device])

        # Mock BleakClient
        with patch('openrolle.adapters.ble_ftms.BleakClient') as mock_client_class:
            mock_client = AsyncMock()
            mock_client.is_connected = True
            mock_client_class.return_value = mock_client

            trainer = FtmsTrainer(device_store=device_store, timeout_s=0.1)
            await trainer.connect()

            # Should have attempted connection
            assert trainer._connected

            # Device should be recorded
            saved_devices = device_store.get_last_devices("trainer")
            assert len(saved_devices) == 1
            assert saved_devices[0].address == "AA:BB:CC:DD:EE:FF"


@pytest.mark.asyncio
async def test_ftms_trainer_records_connected_device(tmp_path):
    """FtmsTrainer.connect() records device to store after successful connection."""
    engine = _create_test_db(tmp_path)
    device_store = DeviceStore(engine)

    with patch('openrolle.adapters.ble_ftms.BleakScanner') as mock_scanner:
        mock_device = MagicMock()
        mock_device.name = "VANRYSEL"
        mock_device.address = "11:22:33:44:55:66"
        mock_scanner.discover = AsyncMock(return_value=[mock_device])

        with patch('openrolle.adapters.ble_ftms.BleakClient') as mock_client_class:
            mock_client = AsyncMock()
            mock_client.is_connected = True
            mock_client_class.return_value = mock_client

            trainer = FtmsTrainer(device_store=device_store, timeout_s=0.1)
            await trainer.connect()

            # Verify device was saved
            device = device_store.get_device_by_address("11:22:33:44:55:66")
            assert device is not None
            assert device.name == "VANRYSEL"
            assert device.device_type == DeviceType.TRAINER
