"""End-to-end tests for device history persistence across sessions."""

from pathlib import Path
from sqlalchemy import create_engine

from openrolle.adapters.models import Device, Base
from openrolle.adapters.device_store import DeviceStore


def _create_test_db(tmp_path: Path):
    """Create test database at specified path."""
    db_file = tmp_path / "devices.db"
    engine = create_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(engine)
    return engine


def test_device_history_persists_across_sessions(tmp_path):
    """Device is saved after connection and retrieved on next run."""
    # Session 1: Connect to a device
    engine1 = _create_test_db(tmp_path)
    store1 = DeviceStore(engine1)
    store1.save_device("D500", "AA:BB:CC:DD:EE:FF", "trainer")

    devices = store1.get_last_devices("trainer")
    assert len(devices) == 1
    assert devices[0].name == "D500"
    assert devices[0].address == "AA:BB:CC:DD:EE:FF"

    # Session 2: New engine, same DB file → device is still there
    engine2 = _create_test_db(tmp_path)
    store2 = DeviceStore(engine2)
    devices = store2.get_last_devices("trainer")
    assert len(devices) == 1
    assert devices[0].name == "D500"
    assert devices[0].address == "AA:BB:CC:DD:EE:FF"


def test_multiple_device_types_isolated(tmp_path):
    """Different device types maintain separate histories."""
    engine = _create_test_db(tmp_path)
    store = DeviceStore(engine)

    # Save trainer and HR devices
    store.save_device("Trainer1", "11:11:11:11:11:11", "trainer")
    store.save_device("HR1", "22:22:22:22:22:22", "hr")
    store.save_device("Trainer2", "33:33:33:33:33:33", "trainer")

    # Verify isolation
    trainers = store.get_last_devices("trainer", limit=10)
    assert len(trainers) == 2
    assert all(d.device_type == "trainer" for d in trainers)

    hrs = store.get_last_devices("hr", limit=10)
    assert len(hrs) == 1
    assert hrs[0].device_type == "hr"


def test_device_duplication_prevented(tmp_path):
    """Connecting to same device twice doesn't create duplicates."""
    engine = _create_test_db(tmp_path)
    store = DeviceStore(engine)

    # Connect to same device twice
    store.save_device("D500", "AA:BB:CC:DD:EE:FF", "trainer")
    store.save_device("D500", "AA:BB:CC:DD:EE:FF", "trainer")

    devices = store.get_last_devices("trainer", limit=10)
    assert len(devices) == 1
    assert devices[0].address == "AA:BB:CC:DD:EE:FF"
