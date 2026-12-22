"""One demo ride at a time: simulated trainer + session, broadcast to all browsers."""

import asyncio
import time
from dataclasses import asdict
from typing import Any, Literal

from fastapi import WebSocket

from openrolle.adapters.sim_trainer import SimulatedTrainer
from openrolle.core.models import RideState
from openrolle.core.route import Route
from openrolle.core.session import RideSession
from openrolle.core.trainer import Trainer

Phase = Literal["idle", "riding", "paused", "finished"]
"""idle -> riding <-> paused -> (end) -> idle;  riding -> finished (route end) -> (end) -> idle"""

FTP_RANGE = (50, 600)
MANUAL_POWER_RANGE = (0, 1500)


def _clamp_int(value: Any, lo: int, hi: int, fallback: int) -> int:
    try:
        return min(max(int(value), lo), hi)
    except (TypeError, ValueError):
        return fallback


class RideManager:
    def __init__(self, route: Route, time_scale: float = 1.0, trainer: Trainer | None = None) -> None:
        self.route = route
        self._time_scale = time_scale
        self.trainer = trainer or SimulatedTrainer(interval_s=1.0 / time_scale, sim_dt_s=1.0)
        self._clients: set[WebSocket] = set()
        self._outbox: asyncio.Queue[dict] = asyncio.Queue()
        self._pump: asyncio.Task | None = None
        self._ride: asyncio.Task | None = None
        self._session: RideSession | None = None
        self._reached_finish = False
        self._discard = False
        self.phase: Phase = "idle"
        self.last_state: RideState | None = None
        # Auto-pause/resume thresholds (hysteresis to avoid flicker)
        self.auto_pause_enabled = True
        self.auto_start_power_w = 50  # Resume when power > this
        self.auto_pause_power_w = 20  # Pause when power < this
        self.auto_pause_grace_period_s = 3.0  # Delay after manual resume before auto-pause kicks in
        self._resume_time: float | None = None  # Track when user manually resumed
        # Device tracking for HR monitor and cadence sensor
        self._devices = {
            "trainer": {"connected": False, "name": None, "address": None},
            "hr": {"connected": False, "name": None, "address": None},
            "cadence": {"connected": False, "name": None, "address": None},
        }

    # --- lifecycle ---------------------------------------------------------

    async def startup(self) -> None:
        await self.trainer.connect()
        self._pump = asyncio.create_task(self._pump_outbox())
        # Trainer is always connected (simulated or real)
        trainer_name = getattr(self.trainer, "_device_name", "Unknown")
        self._devices["trainer"]["connected"] = True
        self._devices["trainer"]["name"] = trainer_name
        # Notify clients about trainer connection
        self._send({
            "type": "trainer_status",
            "connected": True,
            "name": trainer_name,
        })

    async def shutdown(self) -> None:
        self.trainer.stop()
        for task in (self._ride, self._pump):
            if task:
                task.cancel()

    # --- commands from the browser -----------------------------------------

    def start(self) -> None:
        if self.phase != "idle" or (self._ride and not self._ride.done()):
            return
        self.trainer.reset()
        self._reached_finish = False
        self._discard = False
        self.last_state = None
        scale = self._time_scale
        self._session = RideSession(
            self.trainer, self.route.grade_at, clock=lambda: time.monotonic() * scale
        )
        self._ride = asyncio.create_task(self._run(self._session))
        self._set_phase("riding")

    def pause(self) -> None:
        if self.phase == "riding" and self._session:
            self._session.pause()
            self._set_phase("paused")

    def resume(self) -> None:
        if self.phase == "paused" and self._session:
            self._session.resume()
            self._resume_time = time.monotonic()  # Start grace period for auto-pause
            self._set_phase("riding")

    def end(self) -> None:
        """Finish the ride for good. Only allowed when paused or at the finish line."""
        if self.phase == "paused":
            self._discard = True
            self.trainer.stop()  # _run() then switches to idle
        elif self.phase == "finished":
            self.last_state = None
            self._set_phase("idle")

    def apply_settings(self, data: dict) -> None:
        t = self.trainer
        if data.get("mode") in ("auto", "manual"):
            t.mode = data["mode"]
        if "ftp_w" in data:
            t.ftp_w = _clamp_int(data["ftp_w"], *FTP_RANGE, fallback=t.ftp_w)
        if "manual_power_w" in data:
            t.manual_power_w = _clamp_int(
                data["manual_power_w"], *MANUAL_POWER_RANGE, fallback=t.manual_power_w
            )
        self._send({"type": "settings", "settings": self.settings()})

    async def connect_device(self, device_type: str, address: str | None) -> None:
        """Connect to a device (HR monitor, cadence sensor, etc.)."""
        if device_type not in self._devices or not address:
            return
        # For now, just mark as connected. Real implementation would establish BLE connection.
        self._devices[device_type]["connected"] = True
        self._devices[device_type]["address"] = address
        # In a real implementation, derive the name from scanning results
        self._devices[device_type]["name"] = f"{device_type.upper()} {address[-5:]}"
        self._send({
            "type": f"{device_type}_status",
            "connected": True,
            "name": self._devices[device_type]["name"],
        })

    async def disconnect_device(self, device_type: str) -> None:
        """Disconnect from a device."""
        if device_type not in self._devices:
            return
        self._devices[device_type]["connected"] = False
        self._devices[device_type]["address"] = None
        self._send({
            "type": f"{device_type}_status",
            "connected": False,
            "name": self._devices[device_type]["name"],
        })

    # --- websocket clients -------------------------------------------------

    async def add_client(self, ws: WebSocket) -> None:
        self._clients.add(ws)
        await ws.send_json(self.hello_message())

    def remove_client(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    # --- messages ----------------------------------------------------------

    def settings(self) -> dict:
        t = self.trainer
        return {"mode": t.mode, "ftp_w": t.ftp_w, "manual_power_w": t.manual_power_w}

    def hello_message(self) -> dict:
        return {
            "type": "hello",
            "route": {
                "name": self.route.name,
                "length_m": self.route.length_m,
                "profile": [list(p) for p in self.route.profile()],
                "grades": [list(s) for s in self.route.grade_sections()],
                "track": self.route.track(),
            },
            "settings": self.settings(),
            "phase": self.phase,
            "state": self._state_message(self.last_state) if self.last_state else None,
            "trainer": {
                "connected": self._devices["trainer"]["connected"],
                "name": self._devices["trainer"]["name"] or "Trainer",
            },
            "hr": {
                "connected": self._devices["hr"]["connected"],
                "name": self._devices["hr"]["name"] or "Herzfrequenz",
            },
            "cadence": {
                "connected": self._devices["cadence"]["connected"],
                "name": self._devices["cadence"]["name"] or "Drehzahl",
            },
        }

    def _set_phase(self, phase: Phase) -> None:
        self.phase = phase
        self._send({"type": "status", "phase": phase})

    @staticmethod
    def _state_message(state: RideState) -> dict:
        data = asdict(state)
        data.update(data.pop("telemetry"))
        return {"type": "state", **data}

    # --- internals ---------------------------------------------------------

    async def _run(self, session: RideSession) -> None:
        try:
            await session.run(on_state=self._on_state)
        finally:
            self._session = None
            if self._reached_finish and not self._discard:
                self._set_phase("finished")
            else:
                self.last_state = None
                self._set_phase("idle")

    def _on_state(self, state: RideState) -> None:
        self.last_state = state
        self._send(self._state_message(state))

        # Auto-pause/resume based on power
        if self.auto_pause_enabled and self._session:
            power_w = state.telemetry.power_w
            # Check if grace period is over after manual resume
            grace_active = (
                self._resume_time is not None
                and time.monotonic() - self._resume_time < self.auto_pause_grace_period_s
            )

            if self.phase == "riding" and power_w < self.auto_pause_power_w and not grace_active:
                self._session.pause()
                self._set_phase("paused")
            elif self.phase == "paused" and power_w > self.auto_start_power_w:
                self._session.resume()
                self._resume_time = time.monotonic()
                self._set_phase("riding")

        if state.distance_m >= self.route.length_m:
            self._reached_finish = True
            self.trainer.stop()

    def _send(self, msg: dict) -> None:
        self._outbox.put_nowait(msg)

    async def _pump_outbox(self) -> None:
        # A single sender keeps message order (states before the final status).
        while True:
            msg = await self._outbox.get()
            for ws in list(self._clients):
                try:
                    await ws.send_json(msg)
                except Exception:
                    self._clients.discard(ws)
