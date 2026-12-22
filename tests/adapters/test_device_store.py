"""Tests for device storage and persistence."""

import time
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from openrolle.adapters.models import Device, Base
from openrolle.adapters.device_store import DeviceStore


def _create_test_db(tmp_path: Path):
    """Create in-memory test database."""
    db_file = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(engine)
    return engine


def test_device_model_creation():
    """Device model can be instantiated with required fields."""
    device = Device(
        name="VANRYSEL D500",
        address="AA:BB:CC:DD:EE:FF",
        device_type="trainer",
        last_connected=None
    )
    assert device.name == "VANRYSEL D500"
    assert device.address == "AA:BB:CC:DD:EE:FF"
    assert device.device_type == "trainer"


def test_save_device_inserts_new(tmp_path):
    """save_device inserts a new device and sets last_connected."""
    engine = _create_test_db(tmp_path)
    store = DeviceStore(engine)
    device = store.save_device("D500", "AA:BB:CC:DD:EE:FF", "trainer")
    assert device.name == "D500"
    assert device.last_connected is not None


def test_save_device_updates_existing(tmp_path):
    """save_device updates last_connected if device already exists."""
    engine = _create_test_db(tmp_path)
    store = DeviceStore(engine)
    d1 = store.save_device("D500", "AA:BB:CC:DD:EE:FF", "trainer")
    t1 = d1.last_connected

    # Sleep a tiny bit to ensure timestamp differs
    time.sleep(0.01)
    d2 = store.save_device("D500", "AA:BB:CC:DD:EE:FF", "trainer")

    assert d2.address == d1.address
    assert d2.last_connected > t1


def test_get_last_devices_returns_sorted(tmp_path):
    """get_last_devices returns devices sorted by last_connected DESC."""
    engine = _create_test_db(tmp_path)
    store = DeviceStore(engine)
    store.save_device("Device1", "AA:BB:CC:00:00:01", "trainer")
    store.save_device("Device2", "AA:BB:CC:00:00:02", "trainer")
    store.save_device("Device3", "AA:BB:CC:00:00:03", "trainer")

    devices = store.get_last_devices("trainer", limit=5)
    assert len(devices) == 3
    assert devices[0].name == "Device3"  # Most recent first


def test_save_device_keeps_last_n(tmp_path):
    """save_device keeps only last 5 devices, deletes oldest."""
    engine = _create_test_db(tmp_path)
    store = DeviceStore(engine)
    for i in range(7):
        store.save_device(f"Device{i}", f"AA:BB:CC:00:00:{i:02x}", "trainer")

    devices = store.get_last_devices("trainer", limit=100)
    assert len(devices) == 5  # Only 5 kept
    # Oldest ones (0, 1) should be deleted
    device_names = {d.name for d in devices}
    assert "Device0" not in device_names
    assert "Device1" not in device_names


def test_get_device_by_address(tmp_path):
    """get_device_by_address fetches single device or None."""
    engine = _create_test_db(tmp_path)
    store = DeviceStore(engine)
    store.save_device("D500", "AA:BB:CC:DD:EE:FF", "trainer")

    device = store.get_device_by_address("AA:BB:CC:DD:EE:FF")
    assert device is not None
    assert device.name == "D500"

    device_missing = store.get_device_by_address("ZZ:ZZ:ZZ:ZZ:ZZ:ZZ")
    assert device_missing is None


def test_delete_device(tmp_path):
    """delete_device removes device by address."""
    engine = _create_test_db(tmp_path)
    store = DeviceStore(engine)
    store.save_device("D500", "AA:BB:CC:DD:EE:FF", "trainer")

    deleted = store.delete_device("AA:BB:CC:DD:EE:FF")
    assert deleted is True

    device = store.get_device_by_address("AA:BB:CC:DD:EE:FF")
    assert device is None
