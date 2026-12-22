"""Start the demo: ``uv run openrolle`` (or ``python -m openrolle.server``)."""

import argparse
import asyncio
import sys

import uvicorn
from bleak import BleakScanner

from openrolle.adapters.ble_ftms import FtmsTrainer
from openrolle.adapters.device_store import DeviceStore
from openrolle.adapters.gpx_loader import DEMO_GPX, GpxError, load_gpx
from openrolle.adapters.mock_trainer import MockTrainer
from openrolle.adapters.models import init_db
from openrolle.server.app import create_app


async def scan_ble_devices() -> None:
    """Scan and list all nearby BLE devices."""
    print("Scanning for BLE devices (5s)...")
    try:
        devices = await asyncio.wait_for(BleakScanner.discover(timeout=5.0), timeout=6.0)

        if isinstance(devices, dict):
            devices = list(devices.keys())
        elif not isinstance(devices, list):
            devices = list(devices) if hasattr(devices, "__iter__") else []

        if not devices:
            print("No BLE devices found.")
            return

        print(f"\nFound {len(devices)} BLE device(s):")
        for i, device in enumerate(devices, 1):
            name = getattr(device, "name", "?")
            addr = getattr(device, "address", "?")
            rssi = getattr(device, "rssi", None)
            rssi_str = f" (RSSI: {rssi})" if rssi else ""
            print(f"  {i}. {name or '(unnamed)':<30} {addr}{rssi_str}")
    except asyncio.TimeoutError:
        print("Scan timeout.")
    except Exception as e:
        print(f"Scan error: {e}")


def main() -> None:
    parser = argparse.ArgumentParser(description="OpenRolle with real or simulated trainer")
    parser.add_argument(
        "--gpx", default=DEMO_GPX, metavar="DATEI",
        help="GPX-Strecke, die gefahren wird (ohne Angabe: mitgelieferte Demo-Runde)",
    )
    parser.add_argument(
        "--trainer", choices=["sim", "ftms", "mock", "scan"], default="ftms",
        help="Trainer-Typ: 'sim' (simuliert), 'ftms' (Bluetooth), 'mock' (Mock für Tests), 'scan' (zeige BLE-Geräte)",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--zeitraffer", type=float, default=1.0, metavar="FAKTOR",
        help="Simulation schneller als Echtzeit laufen lassen, z. B. 5",
    )
    args = parser.parse_args()

    # Handle scan mode
    if args.trainer == "scan":
        asyncio.run(scan_ble_devices())
        return

    try:
        route = load_gpx(args.gpx)
    except (OSError, GpxError) as exc:
        sys.exit(f"GPX-Datei {args.gpx} lässt sich nicht laden: {exc}")

    # Initialize device database
    device_store = None
    try:
        engine = init_db()
        device_store = DeviceStore(engine)
    except Exception as e:
        print(f"Warning: Could not initialize device database: {e}")

    # Choose trainer based on --trainer argument
    trainer = None
    if args.trainer == "ftms":
        trainer = FtmsTrainer(device_store=device_store)
    elif args.trainer == "mock":
        trainer = MockTrainer(interval_s=1.0)
    # args.trainer == "sim" → None, use default SimulatedTrainer

    print(f"Strecke: {route.name} ({route.length_m / 1000:.2f} km)")
    print(f"Trainer: {args.trainer}")
    print(f"OpenRolle läuft auf http://{args.host}:{args.port}")
    uvicorn.run(create_app(route=route, time_scale=args.zeitraffer, trainer=trainer), host=args.host, port=args.port,
                log_level="warning")


if __name__ == "__main__":
    main()
