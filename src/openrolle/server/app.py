"""FastAPI app: serves the browser UI and streams the ride over a WebSocket."""

from contextlib import asynccontextmanager
from pathlib import Path

from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from openrolle.adapters.ble_ftms import scan_ftms_trainers
from openrolle.adapters.gpx_loader import load_gpx
from openrolle.core.route import Route
from openrolle.core.trainer import Trainer
from openrolle.server.ride import RideManager

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


def _same_origin(origin: str | None, host: str | None) -> bool:
    """True if a browser ``Origin`` header matches the server's own ``Host``.

    Browsers let any website open WebSockets to (and POST to) localhost, so
    without this check a malicious page could drive the trainer. Requests
    without an Origin header come from non-browser clients and are allowed.
    """
    if origin is None:
        return True
    return bool(host) and urlsplit(origin).netloc == host


async def _require_same_origin(request: Request) -> None:
    if not _same_origin(request.headers.get("origin"), request.headers.get("host")):
        raise HTTPException(status_code=403, detail="Cross-origin request rejected")


def create_app(route: Route | None = None, time_scale: float = 1.0, trainer: Trainer | None = None) -> FastAPI:
    manager = RideManager(route or load_gpx(), time_scale=time_scale, trainer=trainer)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await manager.startup()
        yield
        await manager.shutdown()

    app = FastAPI(title="OpenRolle", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html")

    @app.post("/api/scan-trainers", dependencies=[Depends(_require_same_origin)])
    async def scan_trainers() -> dict:
        """Scan for nearby FTMS trainers."""
        devices = await scan_ftms_trainers(timeout_s=5.0)
        return {"devices": devices}

    @app.post("/api/scan-hr-monitors", dependencies=[Depends(_require_same_origin)])
    async def scan_hr_monitors() -> dict:
        """Scan for nearby heart rate monitors."""
        devices = await scan_ftms_trainers(timeout_s=5.0, device_type="hr")
        return {"devices": devices}

    @app.post("/api/scan-cadence-sensors", dependencies=[Depends(_require_same_origin)])
    async def scan_cadence_sensors() -> dict:
        """Scan for nearby cadence sensors."""
        devices = await scan_ftms_trainers(timeout_s=5.0, device_type="cadence")
        return {"devices": devices}

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        if not _same_origin(ws.headers.get("origin"), ws.headers.get("host")):
            await ws.close(code=1008)  # policy violation
            return
        await ws.accept()
        await manager.add_client(ws)
        try:
            while True:
                msg = await ws.receive_json()
                match msg.get("type"):
                    case "start":
                        manager.start()
                    case "pause":
                        manager.pause()
                    case "resume":
                        manager.resume()
                    case "end":
                        manager.end()
                    case "settings":
                        manager.apply_settings(msg)
                    case "connect_trainer":
                        await manager.connect_device("trainer", msg.get("address"))
                    case "disconnect_trainer":
                        await manager.disconnect_device("trainer")
                    case "connect_hr":
                        await manager.connect_device("hr", msg.get("address"))
                    case "disconnect_hr":
                        await manager.disconnect_device("hr")
                    case "connect_cadence":
                        await manager.connect_device("cadence", msg.get("address"))
                    case "disconnect_cadence":
                        await manager.disconnect_device("cadence")
        except WebSocketDisconnect:
            pass
        finally:
            manager.remove_client(ws)

    return app
