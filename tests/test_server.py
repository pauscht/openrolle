import pytest
from fastapi.testclient import TestClient

from openrolle.core.models import TrackPoint
from openrolle.core.route import Route
from openrolle.server.app import create_app


def straight_route(length_m: float, name: str = "Test") -> Route:
    """Flat route heading due north."""
    end = TrackPoint(lat=48.0 + length_m / 111_195, lon=8.0, ele=200.0)
    return Route([TrackPoint(lat=48.0, lon=8.0, ele=200.0), end], name=name)


def receive_until(ws, predicate, limit=5000):
    for _ in range(limit):
        msg = ws.receive_json()
        if predicate(msg):
            return msg
    raise AssertionError("expected message not received")


def test_index_serves_the_browser_ui():
    with TestClient(create_app()) as client:
        resp = client.get("/")
        assert resp.status_code == 200
        assert "OpenRolle" in resp.text
        assert client.get("/static/app.js").status_code == 200


def test_hello_contains_route_profile_track_and_settings():
    route = straight_route(200.0, name="Hausrunde")
    with TestClient(create_app(route=route)) as client, client.websocket_connect("/ws") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello"
        r = hello["route"]
        assert r["name"] == "Hausrunde"
        assert r["length_m"] == pytest.approx(200.0, rel=1e-3)
        assert r["profile"][0] == pytest.approx([0.0, 200.0])
        assert r["grades"][0][0] == 0.0
        assert r["grades"][-1][1] == pytest.approx(r["length_m"])
        assert len(r["track"]) == 2
        assert r["track"][0] == pytest.approx([48.0, 8.0, 0.0])
        assert r["track"][1] == pytest.approx([48.0 + 200.0 / 111_195, 8.0, r["length_m"]])
        assert hello["settings"] == {"mode": "auto", "ftp_w": 200, "manual_power_w": 150}
        assert hello["phase"] == "idle"


def phase(ws, expected):
    return receive_until(ws, lambda m: m["type"] == "status" and m["phase"] == expected)


def test_start_streams_ride_state():
    with TestClient(create_app(time_scale=1000)) as client, client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "start"})
        phase(ws, "riding")
        state = receive_until(ws, lambda m: m["type"] == "state" and m["distance_m"] > 0)
        for key in ("elapsed_s", "target_grade", "grade", "power_w", "cadence_rpm", "speed_kmh"):
            assert key in state


def test_pause_resume_and_end_after_pause():
    with TestClient(create_app(time_scale=1000)) as client, client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "start"})
        phase(ws, "riding")
        receive_until(ws, lambda m: m["type"] == "state" and m["distance_m"] > 0)
        ws.send_json({"type": "pause"})
        phase(ws, "paused")
        ws.send_json({"type": "resume"})
        phase(ws, "riding")
        ws.send_json({"type": "pause"})
        phase(ws, "paused")
        ws.send_json({"type": "end"})
        phase(ws, "idle")
    with client.websocket_connect("/ws") as ws:
        hello = ws.receive_json()
        assert hello["phase"] == "idle"
        assert hello["state"] is None  # ride was discarded


def test_end_is_refused_while_riding():
    with TestClient(create_app(time_scale=1000)) as client, client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "start"})
        phase(ws, "riding")
        ws.send_json({"type": "end"})
        ws.send_json({"type": "pause"})
        # The next phase change is the pause: the end request was ignored.
        status = receive_until(ws, lambda m: m["type"] == "status" and m["phase"] != "riding")
        assert status["phase"] == "paused"


def test_manual_power_setting_reaches_the_trainer():
    with TestClient(create_app(time_scale=1000)) as client, client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "settings", "mode": "manual", "manual_power_w": 333})
        settings = receive_until(ws, lambda m: m["type"] == "settings")
        assert settings["settings"]["manual_power_w"] == 333
        ws.send_json({"type": "start"})
        receive_until(ws, lambda m: m["type"] == "state" and m["power_w"] == 333)


def test_invalid_settings_are_clamped():
    with TestClient(create_app()) as client, client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "settings", "mode": "turbo", "ftp_w": 5000, "manual_power_w": -20})
        settings = receive_until(ws, lambda m: m["type"] == "settings")["settings"]
        assert settings == {"mode": "auto", "ftp_w": 600, "manual_power_w": 0}


def test_ride_finishes_at_end_of_route():
    route = straight_route(30.0)
    with (
        TestClient(create_app(route=route, time_scale=1000)) as client,
        client.websocket_connect("/ws") as ws,
    ):
        ws.receive_json()
        ws.send_json({"type": "start"})
        phase(ws, "finished")
        ws.send_json({"type": "end"})
        phase(ws, "idle")


def test_default_route_is_the_bundled_demo_gpx():
    with TestClient(create_app()) as client, client.websocket_connect("/ws") as ws:
        hello = ws.receive_json()
        assert hello["route"]["name"] == "Demo-Runde"
        assert len(hello["route"]["track"]) > 100


def test_websocket_rejects_foreign_origin():
    from starlette.websockets import WebSocketDisconnect

    with TestClient(create_app()) as client:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws", headers={"origin": "https://evil.example"}) as ws:
                ws.receive_json()


def test_websocket_accepts_same_origin():
    with TestClient(create_app()) as client:
        with client.websocket_connect("/ws", headers={"origin": "http://testserver"}) as ws:
            assert ws.receive_json()["type"] == "hello"


def test_scan_endpoint_rejects_foreign_origin():
    with TestClient(create_app()) as client:
        res = client.post("/api/scan-trainers", headers={"origin": "https://evil.example"})
        assert res.status_code == 403
