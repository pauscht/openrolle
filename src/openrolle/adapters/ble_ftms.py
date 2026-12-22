"""Bluetooth FTMS trainer adapter for real indoor trainers."""

import asyncio
import struct
from collections.abc import AsyncIterator
from typing import Optional

from bleak import BleakClient, BleakError, BleakScanner

from openrolle.core.grade_controller import D500_MAX_GRADE
from openrolle.core.models import Telemetry

# FTMS Service and Characteristic UUIDs
FTMS_SERVICE_UUID = "00001826-0000-1000-8000-00805f9b34fb"
INDOOR_BIKE_DATA_CHAR = "00002ad2-0000-1000-8000-00805f9b34fb"
CONTROL_POINT_CHAR = "00002ad9-0000-1000-8000-00805f9b34fb"

# FTMS Opcodes
OPCODE_REQUEST_CONTROL = 0x00
OPCODE_SIMULATION_PARAMS = 0x11

# Default FTMS physics parameters
DEFAULT_ROLLING_RESISTANCE = 0.004
DEFAULT_AIR_RESISTANCE = 1.1


async def scan_ftms_trainers(timeout_s: float = 5.0, device_type: str = "trainer") -> list[dict]:
    """Scan for nearby Bluetooth devices and return device info.

    Args:
        timeout_s: Scan timeout in seconds
        device_type: Type of device to scan for ("trainer", "hr", "cadence")
    """
    try:
        devices = await asyncio.wait_for(
            BleakScanner.discover(timeout=timeout_s),
            timeout=timeout_s + 1.0,
        )

        # Handle both old and new Bleak API formats
        if isinstance(devices, dict):
            devices = list(devices.keys())
        elif not isinstance(devices, list):
            devices = list(devices) if hasattr(devices, "__iter__") else []

        # Define filter hints per device type
        filters = {
            "trainer": ["vanrysel", "d500", "trainer", "ftms", "bike", "direct"],
            "hr": ["heart", "hr ", "pulse", "hrm", "cadence"],  # HR monitors often include cadence
            "cadence": ["cadence", "speed", "sensor", "crank"],
        }
        filter_hints = filters.get(device_type, filters["trainer"])

        result = []
        for device in devices:
            name = getattr(device, "name", None)
            address = getattr(device, "address", None)
            rssi = getattr(device, "rssi", None)

            # Filter: only devices matching the device type
            if name and any(hint in name.lower() for hint in filter_hints):
                result.append({
                    "name": name,
                    "address": address,
                    "rssi": rssi,
                })

        return sorted(result, key=lambda d: d.get("rssi", 0), reverse=True)
    except asyncio.TimeoutError:
        return []
    except Exception:
        return []


class FtmsTrainer:
    """Real Bluetooth FTMS trainer adapter.

    Connects to trainers via BLE (Fitness Machine Service 0x1826),
    reads telemetry from Indoor Bike Data characteristic (0x2AD2),
    and sends grades via Simulation Parameters opcode (0x11).
    """

    def __init__(self, max_grade: float = D500_MAX_GRADE, timeout_s: float = 5.0, device_store=None) -> None:
        self._client: Optional[BleakClient] = None
        self._device_name: Optional[str] = None
        self._max_grade = max_grade
        self._timeout_s = timeout_s
        self._connected = False
        self._last_distance = 0.0
        self._device_store = device_store
        # Settings (compatible with SimulatedTrainer interface)
        self.mode = "auto"  # FTMS only supports grade-based control
        self.ftp_w = 250  # Functional Threshold Power (informational)
        self.manual_power_w = 200  # Not used by FTMS

    def stop(self) -> None:
        """Stop telemetry stream (no-op for real trainer; it keeps running)."""
        pass

    def reset(self) -> None:
        """Reset state for new ride (no-op for real trainer)."""
        pass

    async def connect(self) -> None:
        """Connect to FTMS trainer, trying saved devices first, then full scan."""
        if self._connected:
            return  # Already connected, idempotent

        # Try auto-reconnect to saved devices first
        if self._device_store:
            try:
                await self._try_auto_reconnect()
                if self._connected:
                    return
            except Exception:
                # Fall through to full scan if auto-reconnect fails
                pass

        # Fallback: full BLE scan
        await self._connect_via_scan()

    async def _try_auto_reconnect(self) -> None:
        """Try to reconnect to last saved trainer devices."""
        try:
            last_devices = self._device_store.get_last_devices("trainer", limit=5)
            if not last_devices:
                return

            for last_dev in last_devices:
                try:
                    print(f"Trying to reconnect to {last_dev.name} ({last_dev.address})...")

                    # Create a minimal device object for BleakClient
                    class _MockDevice:
                        def __init__(self, name: str, address: str):
                            self.name = name
                            self.address = address

                    mock_device = _MockDevice(last_dev.name, last_dev.address)
                    self._client = BleakClient(mock_device)

                    await asyncio.wait_for(self._client.connect(), timeout=self._timeout_s)
                    self._device_name = last_dev.name
                    self._connected = True
                    print(f"[DEBUG] _device_name set to: {self._device_name}")

                    # Request control from trainer
                    await self._request_control()
                    print(f"Connected to {self._device_name}")

                    # Record this successful connection
                    self._device_store.save_device(
                        last_dev.name,
                        last_dev.address,
                        last_dev.device_type
                    )
                    return

                except (asyncio.TimeoutError, BleakError):
                    # Try next device in history
                    self._connected = False
                    self._client = None
                    continue
        except Exception:
            # If anything goes wrong with auto-reconnect, fall back to scan
            pass

    async def _connect_via_scan(self) -> None:
        """Perform full BLE scan and connect to first trainer found."""
        try:
            print("Scanning for FTMS trainers (5s)...")
            # Bleak 3.x: discover() returns list of BleakDevice objects
            discovered_devices = await asyncio.wait_for(
                BleakScanner.discover(timeout=self._timeout_s),
                timeout=self._timeout_s + 1.0,
            )

            # Try to connect to devices that look like trainers
            target_device = None
            devices_to_try = []

            # Handle both old and new Bleak APIs
            if isinstance(discovered_devices, dict):
                # Bleak < 3.0: {device: adv_data}
                devices_to_try = list(discovered_devices.keys())
            elif isinstance(discovered_devices, list):
                # Bleak 3.x: list of BleakDevice
                devices_to_try = discovered_devices
            else:
                # Fallback: try to iterate
                try:
                    devices_to_try = list(discovered_devices)
                except TypeError:
                    devices_to_try = []

            # Look for trainer by name (Van Rysel: "VANRYSEL", "D500", "DIRECT-D500", etc)
            # If no name match, just take first device
            for device in devices_to_try:
                if hasattr(device, "name") and device.name:
                    name_lower = device.name.lower()
                    if any(hint in name_lower for hint in ["vanrysel", "d500", "trainer", "ftms", "bike", "direct"]):
                        target_device = device
                        break

            # If no name matched, try first unnamed device or any device
            if target_device is None and devices_to_try:
                target_device = devices_to_try[0]

            if target_device is None:
                raise RuntimeError(
                    f"No BLE devices found. Make sure trainer is on and in Bluetooth range."
                )

            print(f"Connecting to {target_device.name or target_device.address}...")
            self._client = BleakClient(target_device)
            await self._client.connect()
            self._device_name = target_device.name or target_device.address
            self._connected = True
            print(f"[DEBUG] _device_name set to: {self._device_name}")

            # Request control from trainer
            await self._request_control()
            print(f"Connected to {self._device_name}")

            # Record this connection
            if self._device_store:
                self._device_store.save_device(
                    target_device.name or "Unknown",
                    target_device.address,
                    "trainer"
                )

        except asyncio.TimeoutError:
            raise RuntimeError("BLE scan timeout — make sure trainer is on and discoverable")
        except BleakError as e:
            raise RuntimeError(f"Bluetooth error: {e}")

    def telemetry(self) -> AsyncIterator[Telemetry]:
        """Stream telemetry from FTMS Indoor Bike Data characteristic."""
        if not self._connected or self._client is None:
            raise RuntimeError("trainer not connected; call connect() first")
        return self._telemetry_generator()

    async def set_grade(self, grade_percent: float) -> None:
        """Send Simulation Parameters (grade) to trainer."""
        if not self._connected or self._client is None:
            raise RuntimeError("trainer not connected; call connect() first")

        if grade_percent > self._max_grade:
            raise ValueError(
                f"grade {grade_percent}% exceeds trainer max {self._max_grade}%"
            )

        # Build FTMS Simulation Parameters frame (opcode 0x11)
        # Format: opcode (1) + wind (s16) + grade (s16) + Crr (u8) + Cw (u8)
        frame = struct.pack(
            "<BhhBB",
            OPCODE_SIMULATION_PARAMS,
            int(0 / 0.001),  # Wind speed in 0.001 m/s increments (0 for MVP)
            int(grade_percent / 0.01),  # Grade in 0.01% increments
            int(DEFAULT_ROLLING_RESISTANCE / 0.0001),  # Crr in 0.0001 increments
            int(DEFAULT_AIR_RESISTANCE / 0.01),  # Cw in 0.01 kg/m increments
        )

        try:
            await self._client.write_gatt_char(CONTROL_POINT_CHAR, frame)
        except BleakError as e:
            raise RuntimeError(f"failed to send grade command: {e}")

    async def _telemetry_generator(self) -> AsyncIterator[Telemetry]:
        """Internal generator for telemetry streaming."""
        assert self._client is not None

        queue: asyncio.Queue[bytes] = asyncio.Queue()

        def on_notification(sender, data: bytearray) -> None:
            """Callback when Indoor Bike Data notification arrives."""
            queue.put_nowait(bytes(data))

        try:
            # Subscribe to Indoor Bike Data notifications
            await self._client.start_notify(INDOOR_BIKE_DATA_CHAR, on_notification)

            while True:
                try:
                    frame = await asyncio.wait_for(
                        queue.get(),
                        timeout=10.0,  # Timeout if no data for 10 seconds
                    )
                    telemetry = self._parse_indoor_bike_data(frame)
                    if telemetry is not None:
                        yield telemetry
                except asyncio.TimeoutError:
                    raise RuntimeError("telemetry timeout: no data from trainer")

        except asyncio.CancelledError:
            pass
        finally:
            if self._client and self._client.is_connected:
                try:
                    await self._client.stop_notify(INDOOR_BIKE_DATA_CHAR)
                except BleakError:
                    pass

    def _parse_indoor_bike_data(self, frame: bytes) -> Optional[Telemetry]:
        """Parse FTMS Indoor Bike Data frame into Telemetry.

        Frame format (variable length, min 7 bytes):
        - Flags (u16): Bit 0 inverted (0=speed present, 1=absent)
        - Speed (u16, 0.01 km/h), if Bit 0 = 0
        - Avg Speed (u16, 0.01 km/h), if Bit 1 = 1
        - Cadence (u16, 0.5 rpm), if Bit 2 = 1
        - Avg Cadence (u16, 0.5 rpm), if Bit 3 = 1
        - Distance (u24), if Bit 4 = 1
        - Resistance (s16), if Bit 5 = 1
        - Power (s16, W), if Bit 6 = 1
        - Avg Power (s16, W), if Bit 7 = 1
        """
        if len(frame) < 2:
            return None

        try:
            flags = struct.unpack_from("<H", frame, 0)[0]
            offset = 2

            speed_kmh = 0.0
            cadence_rpm = 0.0
            power_w = 0

            # Speed present (Bit 0 inverted: 0 = present)
            if (flags & 0x0001) == 0:
                if len(frame) < offset + 2:
                    return None
                speed_kmh = struct.unpack_from("<H", frame, offset)[0] * 0.01
                offset += 2

            # Cadence (Bit 2)
            if flags & 0x0004:
                if len(frame) < offset + 2:
                    return None
                cadence_rpm = struct.unpack_from("<H", frame, offset)[0] * 0.5
                offset += 2

            # Power (Bit 6)
            if flags & 0x0040:
                # Skip avg speed if present (Bit 1)
                if flags & 0x0002:
                    offset += 2
                # Skip avg cadence if present (Bit 3)
                if flags & 0x0008:
                    offset += 2
                # Skip distance if present (Bit 4)
                if flags & 0x0010:
                    offset += 3
                # Skip resistance if present (Bit 5)
                if flags & 0x0020:
                    offset += 2

                if len(frame) < offset + 2:
                    return None
                power_w = struct.unpack_from("<h", frame, offset)[0]
                offset += 2

            return Telemetry(power_w=power_w, cadence_rpm=cadence_rpm, speed_kmh=speed_kmh)

        except struct.error:
            return None

    async def _request_control(self) -> None:
        """Send Request Control opcode (0x00) to trainer."""
        assert self._client is not None

        frame = struct.pack("<B", OPCODE_REQUEST_CONTROL)
        try:
            await self._client.write_gatt_char(CONTROL_POINT_CHAR, frame)
        except BleakError as e:
            raise RuntimeError(f"failed to request control: {e}")
