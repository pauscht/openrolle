"""Device persistence layer with auto-reconnect history."""

from datetime import datetime

from sqlalchemy import select, desc, delete
from sqlalchemy.orm import Session

from openrolle.adapters.models import Device, DeviceType

LAST_N_DEVICES = 5


class DeviceStore:
    """Manage Bluetooth device history with auto-reconnect support."""

    def __init__(self, engine):
        """Initialize device store with SQLAlchemy engine."""
        self._engine = engine

    def save_device(self, name: str, address: str, device_type: str) -> Device:
        """Save or update device, maintaining last N devices per type."""
        with Session(self._engine) as session:
            # Find existing device
            stmt = select(Device).where(Device.address == address)
            existing = session.execute(stmt).scalar_one_or_none()

            if existing:
                # Update last_connected
                existing.last_connected = datetime.now()
                device = existing
            else:
                # Create new device
                device = Device(
                    name=name,
                    address=address,
                    device_type=DeviceType(device_type),
                    last_connected=datetime.now()
                )
                session.add(device)

            session.commit()

            # Materialize device data before session closes
            result = Device(
                id=device.id,
                name=device.name,
                address=device.address,
                device_type=device.device_type,
                last_connected=device.last_connected
            )

        # Prune old devices: keep only LAST_N_DEVICES per type (outside session)
        self._prune_old_devices(device_type)

        return result

    def _prune_old_devices(self, device_type: str) -> None:
        """Delete oldest devices, keeping only LAST_N_DEVICES per type."""
        with Session(self._engine) as session:
            # Fetch all devices of this type, ordered by last_connected DESC
            stmt = select(Device).where(
                Device.device_type == DeviceType(device_type)
            ).order_by(desc(Device.last_connected))

            devices = session.execute(stmt).scalars().all()

            # Delete devices beyond LAST_N_DEVICES
            if len(devices) > LAST_N_DEVICES:
                to_delete = devices[LAST_N_DEVICES:]
                for device in to_delete:
                    session.delete(device)
                session.commit()

    def get_last_devices(self, device_type: str, limit: int = 5) -> list[Device]:
        """Get last N devices of given type, sorted by last_connected DESC."""
        with Session(self._engine) as session:
            stmt = select(Device).where(
                Device.device_type == DeviceType(device_type)
            ).order_by(desc(Device.last_connected)).limit(limit)

            # Return detached instances (copy data before closing session)
            devices = session.execute(stmt).scalars().all()
            # Need to detach from session and copy data
            result = []
            for d in devices:
                result.append(Device(
                    id=d.id,
                    name=d.name,
                    address=d.address,
                    device_type=d.device_type,
                    last_connected=d.last_connected
                ))
            return result

    def get_device_by_address(self, address: str) -> Device | None:
        """Fetch device by MAC address."""
        with Session(self._engine) as session:
            stmt = select(Device).where(Device.address == address)
            device = session.execute(stmt).scalar_one_or_none()
            if device is None:
                return None
            # Detach from session
            return Device(
                id=device.id,
                name=device.name,
                address=device.address,
                device_type=device.device_type,
                last_connected=device.last_connected
            )

    def delete_device(self, address: str) -> bool:
        """Delete device by address. Return True if deleted, False if not found."""
        with Session(self._engine) as session:
            stmt = delete(Device).where(Device.address == address)
            result = session.execute(stmt)
            session.commit()
            return result.rowcount > 0
