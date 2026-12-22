"""SQLAlchemy models for device storage and sessions."""

from datetime import datetime
from pathlib import Path
import enum

from sqlalchemy import create_engine, Column, Integer, String, DateTime, Enum
from sqlalchemy.orm import declarative_base

Base = declarative_base()


class DeviceType(str, enum.Enum):
    """Supported device types for Bluetooth connectivity."""
    TRAINER = "trainer"
    HR = "hr"
    CADENCE = "cadence"


class Device(Base):
    """Bluetooth device history record."""
    __tablename__ = "devices"

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    address = Column(String, unique=True, nullable=False)
    device_type = Column(Enum(DeviceType), nullable=False)
    last_connected = Column(DateTime, nullable=True)


def get_db_path() -> Path:
    """Return path to SQLite database file."""
    db_dir = Path.home() / ".openrolle"
    db_dir.mkdir(exist_ok=True)
    return db_dir / "devices.db"


def init_db():
    """Initialize database and create tables. Returns SQLAlchemy engine."""
    engine = create_engine(f"sqlite:///{get_db_path()}")
    Base.metadata.create_all(engine)
    return engine
