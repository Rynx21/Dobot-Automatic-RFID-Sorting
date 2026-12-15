import pytest

from app import create_app


@pytest.fixture
def app(tmp_path):
    app = create_app(testing=True)
    app.config["DATA_DIR"] = tmp_path
    app.config["HARDWARE_MODE"] = "simulation"
    app.config["RFID_MODE"] = "simulation"
    app.config["DOBOT_MODE"] = "simulation"
    app.config["PI_TO_PC_SCAN_BRIDGE"] = False
    app.config["API_TOKEN"] = ""

    from app.controller import Controller

    app.extensions["controller"] = Controller(app.config)
    return app


@pytest.fixture
def client(app):
    return app.test_client()


def test_status_reports_simulation_and_queue(client):
    response = client.get("/api/status")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["mode"] == "simulation"
    assert payload["rfid"]["mode"] == "simulation"
    assert payload["dobot"]["mode"] == "simulation"


def test_vip_cycle(client, app):
    response = client.post("/api/cycle", json={"uid": "04A1B2C3"})
    assert response.status_code == 201
    payload = response.get_json()
    assert payload["category"] == "VIP"
    assert payload["destination"] == "RIGHT"
    assert payload["outcome"] == "success"
    assert payload["data_source"] == "simulation"


def test_standard_cycle(client):
    response = client.post("/api/cycle", json={"uid": "04D4E5F6"})
    assert response.status_code == 201
    payload = response.get_json()
    assert payload["category"] == "STANDARD"
    assert payload["destination"] == "LEFT"
    assert payload["outcome"] == "success"


def test_unregistered_cycle_uses_safe_fallback(client):
    response = client.post("/api/cycle", json={"uid": "DEADBEEF"})
    assert response.status_code == 201
    payload = response.get_json()
    assert payload["outcome"] == "fallback"
    assert payload["destination"] == "SAFE"
    assert payload["category"] is None


def test_failed_cycle_uses_safe_error_state(client):
    controller = client.application.extensions["controller"]
    controller.rfid.next_uid = None
    response = client.post("/api/cycle", json={})
    assert response.status_code == 201
    payload = response.get_json()
    assert payload["outcome"] == "failed"
    assert payload["destination"] == "SAFE"
    assert payload["error_reason"] == "RFID read timeout"


def test_api_token_is_enforced(app):
    app.config["API_TOKEN"] = "test-token"
    client = app.test_client()
    assert client.get("/api/status").status_code == 401
    response = client.get(
        "/api/status",
        headers={"Authorization": "Bearer test-token"},
    )
    assert response.status_code == 200


def test_event_queue_persists_and_deduplicates(app):
    controller = app.extensions["controller"]
    event = {
        "event_uuid": "test-event-1",
        "uid": "04A1B2C3",
        "created_at": "2026-12-07T00:00:00+00:00",
    }
    controller.event_queue.enqueue(event)
    controller.event_queue.enqueue(event)
    assert controller.event_queue.counts()["pending"] == 1


def test_network_sync_marks_duplicate_delivery(app, monkeypatch):
    import importlib

    controller_module = importlib.import_module("app.controller")
    controller = app.extensions["controller"]
    controller.config["PC_API_URL"] = "http://127.0.0.1:5999"
    controller.config["PC_API_TOKEN"] = "token"
    event = {
        "event_uuid": "sync-event-1",
        "uid": "04A1B2C3",
        "created_at": "2026-12-07T00:00:00+00:00",
    }
    controller.event_queue.enqueue(event)

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"accepted": True, "duplicate": True}

    monkeypatch.setattr(controller_module.requests, "post", lambda *args, **kwargs: Response())
    result = controller.sync_pending_events()
    assert result["delivered"] == 1
    assert result["pending"] == 0


def test_network_outage_keeps_event_pending(app, monkeypatch):
    import importlib
    import requests

    controller_module = importlib.import_module("app.controller")
    controller = app.extensions["controller"]
    controller.config["PC_API_URL"] = "http://127.0.0.1:5999"
    controller.config["PC_API_TOKEN"] = ""
    event = {
        "event_uuid": "outage-event-1",
        "created_at": "2026-12-07T00:00:00+00:00",
    }
    controller.event_queue.enqueue(event)

    def unavailable(*args, **kwargs):
        raise requests.ConnectionError("offline")

    monkeypatch.setattr(controller_module.requests, "post", unavailable)
    result = controller.sync_pending_events()
    assert result["delivered"] == 0
    assert result["pending"] == 1


def test_event_queue_survives_controller_recreation(tmp_path):
    app = create_app(testing=True)
    app.config["DATA_DIR"] = tmp_path
    app.config["HARDWARE_MODE"] = "simulation"
    app.config["API_TOKEN"] = ""

    from app.controller import Controller

    first = Controller(app.config)
    first.event_queue.enqueue({
        "event_uuid": "restart-recovery-event",
        "created_at": "2026-12-07T00:00:00+00:00",
    })

    recreated = Controller(app.config)
    assert recreated.event_queue.counts()["pending"] == 1


def test_hid_uid_normalization():
    from drivers.hid_rfid import normalize_hid_uid
    assert normalize_hid_uid("04a1-b2-c3") == "04A1B2C3"
    assert normalize_hid_uid("2998621267") == "B2BB5453"
    assert normalize_hid_uid("04A1B2C3") == "04A1B2C3"
    assert normalize_hid_uid("04A1B2C3D4E5F6") == "04A1B2C3D4E5F6"
    assert normalize_hid_uid("04A1B2C3D4E5F607") is None


def test_coordinates_are_uncalibrated_by_default(app):
    controller = app.extensions["controller"]
    assert controller.coordinates.missing()
    assert "PICKUP" in controller.coordinates.missing()
    assert controller.coordinates.positions["HOME"]["calibrated"] is False


def test_physical_cycle_requires_coordinates(tmp_path):
    app = create_app(testing=True)
    app.config["DATA_DIR"] = tmp_path
    app.config["HARDWARE_MODE"] = "physical"
    app.config["RFID_MODE"] = "physical"
    app.config["DOBOT_MODE"] = "physical"
    app.config["PI_TO_PC_SCAN_BRIDGE"] = False
    app.config["RFID_READER_MODEL"] = "VOTTAN"
    app.config["RFID_VID"] = "34BF"
    app.config["RFID_PID"] = "FF03"

    from app.controller import Controller

    controller = Controller(app.config)
    with pytest.raises(RuntimeError, match="Automatic sorting disabled"):
        controller.run_cycle(uid_override="04A1B2C3")


def test_safety_reset_requires_physical_estop_release(app):
    controller = app.extensions["controller"]
    controller.safety.emergency_stop()
    with pytest.raises(RuntimeError, match="Physical emergency stop"):
        controller.safety.reset(physical_estop_released=False)
    controller.safety.reset(physical_estop_released=True)
    assert controller.safety.emergency_stopped is False


def test_manual_jog_is_locked_before_confirmation(app):
    from drivers.dobot_controller import DobotController

    controller = app.extensions["controller"]
    controller.mode = "physical"
    controller.dobot = DobotController()
    controller.dobot.motion_enabled = False
    with pytest.raises(RuntimeError, match="not connected|disabled"):
        controller.dobot.move_absolute(100, 100, 100, 0)


def test_scan_bridge_rejects_physical_dobot_configuration(app, tmp_path, monkeypatch):
    import importlib

    controller_module = importlib.import_module("app.controller")
    physical_dobot_created = []
    monkeypatch.setattr(
        controller_module,
        "DobotController",
        lambda **kwargs: physical_dobot_created.append(kwargs),
    )
    config = app.config.copy()
    config.update({
        "DATA_DIR": tmp_path,
        "HARDWARE_MODE": "simulation",
        "RFID_MODE": "simulation",
        "DOBOT_MODE": "physical",
        "PI_TO_PC_SCAN_BRIDGE": True,
    })

    with pytest.raises(ValueError, match="requires physical RFID and DOBOT_MODE=simulation"):
        controller_module.Controller(config)
    assert physical_dobot_created == []


def test_scan_bridge_forwards_scans_and_never_runs_pi_cycle(app, tmp_path, monkeypatch):
    import importlib

    controller_module = importlib.import_module("app.controller")

    class FakeReader:
        def connect(self):
            return True

        def status(self):
            return {"connected": True}

    monkeypatch.setattr(
        controller_module,
        "DetectedRfidReader",
        lambda **kwargs: FakeReader(),
    )
    config = app.config.copy()
    config.update({
        "DATA_DIR": tmp_path,
        "HARDWARE_MODE": "simulation",
        "RFID_MODE": "physical",
        "DOBOT_MODE": "simulation",
        "PI_TO_PC_SCAN_BRIDGE": True,
        "PC_API_URL": "http://laptop.test:5000",
        "PC_API_TOKEN": "pc-ingest-test-token",
    })
    controller = controller_module.Controller(config)
    captured = {}
    scan = {
        "scan_id": "pi-scan-1",
        "uid": "04A1B2C3",
        "scan_timestamp": "2026-01-01T00:00:00+00:00",
    }
    controller.scan_bridge_queue.put_nowait(scan)

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"accepted": True}

    def post(url, json, headers, timeout):
        captured.update({
            "url": url,
            "json": json,
            "headers": headers,
            "timeout": timeout,
        })
        controller.scan_bridge_stop.set()
        return Response()

    monkeypatch.setattr(controller_module.requests, "post", post)
    controller._deliver_queued_scans()

    assert captured["url"] == "http://laptop.test:5000/api/simulator/pi-scan"
    assert captured["json"] == scan
    assert captured["headers"] == {
        "Authorization": "Bearer pc-ingest-test-token",
    }
    assert controller.status()["physical_motion_enabled"] is False
    assert controller.status()["scan_bridge"]["last_result"] == "accepted"
    app.extensions["controller"] = controller
    response = app.test_client().post("/api/cycle", json={"uid": "04A1B2C3"})
    assert response.status_code == 409
    assert "disabled" in response.get_json()["error"]

