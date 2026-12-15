import pytest
import uuid
import time
from datetime import datetime, timedelta, timezone

from app import create_app, db
from app.models import RfidTag, SimulatorBox, SimulatorScanEvent, SortingEvent
from app.database import parse_uid_input
from app.analytics import get_research_summary
from app.analytics import get_physical_research_metrics, calculate_percentage_difference
from app.models import TrialSession
from app.deployment import (
    PC_ONLY,
    PC_RASPBERRY,
    PC_PI_SIMULATION,
    check_hardware_prerequisites,
    get_deployment_mode,
    set_deployment_mode,
)


class FakeRawInputListener:
    device_path = r"\\?\HID#VID_34BF&PID_FF03#test-keyboard"

    def __init__(self, connected=True):
        self.connected = connected
        self.running = True
        self.armed_token = None
        self.armed_purpose = None
        self.pending_scans = {}

    def status(self):
        return {
            "connected": self.connected,
            "running": self.running,
            "state": "CONNECTED" if self.connected else "DEVICE_NOT_FOUND",
            "capture_status": "ARMED_FOREGROUND_ONLY" if self.armed_token else "DISARMED",
            "capture_purpose": self.armed_purpose,
            "error": None,
        }

    def arm(self, token, purpose, expires_at):
        if not self.connected:
            return False
        if self.armed_token:
            return self.armed_token == token and self.armed_purpose == purpose
        self.armed_token = token
        self.armed_purpose = purpose
        self.expires_at = expires_at
        return True

    def disarm(self, token=None):
        if token and self.armed_token and token != self.armed_token:
            return False
        self.armed_token = None
        self.armed_purpose = None
        self.pending_scans.clear()
        return True

    def capture(self, uid=None, event_type="scan", message=None):
        if not self.armed_token:
            raise AssertionError("Raw Input is not armed")
        capture_id = str(uuid.uuid4())
        self.pending_scans[capture_id] = {
            "uid": uid,
            "event_type": event_type,
            "message": message,
            "scan_timestamp": time.time(),
            "capture_id": capture_id,
            "scan_token": self.armed_token,
            "purpose": self.armed_purpose,
            "scan_source": "WINDOWS_RAW_INPUT",
            "vid": "34BF",
            "pid": "FF03",
            "device_path": self.device_path,
        }
        return capture_id

    def consume_scan(self, capture_id, token):
        scan = self.pending_scans.get(str(capture_id))
        if not scan or scan["scan_token"] != token or token != self.armed_token:
            return None
        self.pending_scans.pop(str(capture_id), None)
        if scan["purpose"] != "BOX_CREATION":
            self.disarm(token)
        return scan


@pytest.fixture
def app():
    app = create_app(testing=True)
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def login(client):
    return client.post(
        "/login",
        data={"username": "admin", "password": "admin123"},
        follow_redirects=True,
    )


def elapse_visual_cycle(app, duration_ms=3800):
    with app.app_context():
        manager = app.extensions["virtual_cycle_manager"]
        manager._started_clock = time.perf_counter() - duration_ms / 1000


def test_login_and_dashboard(client):
    response = login(client)
    assert response.status_code == 200
    assert b"Sorting Dashboard" in response.data


def test_register_tag_and_duplicate_rejected(client, app):
    login(client)
    response = client.post(
        "/tags/add",
        data={"uid": "11223344", "category": "VIP", "label": "Test VIP"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        assert RfidTag.query.filter_by(normalized_uid="11223344").count() == 1

    client.post(
        "/tags/add",
        data={"uid": "11223344", "category": "STANDARD", "label": "Duplicate"},
        follow_redirects=True,
    )
    with app.app_context():
        assert RfidTag.query.filter_by(normalized_uid="11223344").count() == 1


def test_simulation_scenarios(client, app):
    login(client)
    response = client.post(
        "/api/events/simulate",
        json={"uid": "04A1B2C3", "cycle_time_ms": 1000},
    )
    assert response.status_code == 201
    payload = response.get_json()
    assert payload["category"] == "VIP"
    assert payload["destination"] == "RIGHT"
    assert payload["data_source"] == "simulation"
    assert payload["scan_source"] == "SIMULATED_UID_ENTRY"

    client.post("/api/events/simulate", json={"uid": "DEADBEEF"})
    client.post("/api/events/simulate", json={"uid": None})

    with app.app_context():
        assert SortingEvent.query.count() == 3
        fallback = SortingEvent.query.filter_by(outcome="fallback").first()
        failed = SortingEvent.query.filter_by(outcome="failed").first()
        assert fallback.destination == "SAFE"
        assert failed.error_reason == "RFID read timeout"


def test_csv_export(client):
    login(client)
    client.post("/api/events/simulate", json={"uid": "04D4E5F6"})
    response = client.get("/export/csv")
    assert response.status_code == 200
    assert response.mimetype == "text/csv"
    assert b"event_uuid" in response.data
    assert b"simulation" in response.data


def test_unknown_route_requires_login(client):
    response = client.get("/tags")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_physical_event_ingestion_and_duplicate(client, app):
    app.config["PC_INGEST_TOKEN"] = "pc-ingest-token"
    payload = {
        "event_uuid": "network-event-1",
        "uid": "04A1B2C3",
        "category": "VIP",
        "destination": "RIGHT",
        "outcome": "success",
        "data_source": "physical",
        "cycle_time_ms": 1800,
    }
    headers = {"Authorization": "Bearer pc-ingest-token"}
    first = client.post("/api/events/physical", json=payload, headers=headers)
    second = client.post("/api/events/physical", json=payload, headers=headers)
    assert first.status_code == 201
    assert second.status_code == 200
    assert second.get_json()["duplicate"] is True

    with app.app_context():
        assert SortingEvent.query.filter_by(event_uuid="network-event-1").count() == 1
        event = SortingEvent.query.filter_by(event_uuid="network-event-1").first()
        assert event.data_source == "physical"
        assert event.destination == "RIGHT"


def test_physical_event_ingestion_requires_token(client, app):
    app.config["PC_INGEST_TOKEN"] = "pc-ingest-token"
    response = client.post(
        "/api/events/physical",
        json={"event_uuid": "unauthorized-event", "outcome": "success"},
    )
    assert response.status_code == 401


def test_decimal_and_hex_uid_registration(client, app):
    login(client)
    decimal_response = client.post(
        "/tags/add",
        data={"uid": "2998621267", "category": "VIP", "label": "Decimal UID"},
        follow_redirects=True,
    )
    assert decimal_response.status_code == 200
    assert b"B2BB5453" in decimal_response.data

    hex_response = client.post(
        "/tags/add",
        data={"uid": "04A1B2C3", "category": "STANDARD", "label": "Hex UID"},
        follow_redirects=True,
    )
    assert hex_response.status_code == 200

    with app.app_context():
        assert RfidTag.query.filter_by(normalized_uid="B2BB5453").count() == 1
        assert RfidTag.query.filter_by(normalized_uid="04A1B2C3").count() == 1


def test_simulation_event_is_not_promoted_to_physical(client, app):
    app.config["PC_INGEST_TOKEN"] = "pc-ingest-token"
    payload = {
        "event_uuid": "simulation-network-event",
        "uid": "04A1B2C3",
        "category": "VIP",
        "destination": "RIGHT",
        "outcome": "success",
        "data_source": "simulation",
        "cycle_time_ms": 100,
    }
    response = client.post(
        "/api/events/physical",
        json=payload,
        headers={"Authorization": "Bearer pc-ingest-token"},
    )
    assert response.status_code == 201
    with app.app_context():
        event = SortingEvent.query.filter_by(event_uuid="simulation-network-event").first()
        assert event.data_source == "simulation"


def test_research_summary_by_data_source(client, app):
    login(client)
    with app.app_context():
        db.session.add_all([
            SortingEvent(
                event_uuid="virtual-success",
                uid="04A1B2C3",
                category="VIP",
                destination="RIGHT",
                outcome="success",
                data_source="simulation",
                cycle_time_ms=1000,
            ),
            SortingEvent(
                event_uuid="virtual-failed",
                uid=None,
                outcome="failed",
                destination="SAFE",
                data_source="simulation",
                cycle_time_ms=500,
            ),
        ])
        db.session.commit()
        summary = get_research_summary(data_source="simulation")

    assert summary["total"] == 2
    assert summary["successes"] == 1
    assert summary["failures"] == 1
    assert summary["success_rate"] == 50.0
    assert summary["failed_rate"] == 50.0
    assert summary["average_cycle_ms"] == 750.0


def test_physical_metrics_exclude_simulation(client, app):
    with app.app_context():
        db.session.add_all([
            SortingEvent(
                event_uuid="physical-vip-1",
                uid="04A1B2C3",
                category="VIP",
                destination="RIGHT",
                outcome="success",
                data_source="physical",
                cycle_time_ms=1000,
            ),
            SortingEvent(
                event_uuid="physical-standard-1",
                uid="04D4E5F6",
                category="STANDARD",
                destination="RIGHT",
                outcome="fallback",
                data_source="physical",
                cycle_time_ms=1400,
            ),
            SortingEvent(
                event_uuid="simulation-vip",
                uid="04A1B2C3",
                category="VIP",
                destination="RIGHT",
                outcome="success",
                data_source="simulation",
                cycle_time_ms=10,
            ),
        ])
        db.session.commit()
        metrics = get_physical_research_metrics()
    assert metrics["trial_count"] == 2
    assert metrics["correct_count"] == 1
    assert metrics["accuracy_percent"] == 50.0
    assert metrics["average_cycle_ms"] == 1200.0
    assert metrics["cycle_stddev_ms"] == 282.84


def test_percentage_difference_and_trial_session(client, app):
    assert calculate_percentage_difference(100, 150) == 40.0
    login(client)
    response = client.post(
        "/research/trials",
        data={
            "name": "Physical verification batch",
            "planned_trials": "30",
            "notes": "Supervised",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        assert TrialSession.query.filter_by(name="Physical verification batch").count() == 1


def test_physical_exports_exclude_simulation(client, app):
    login(client)
    with app.app_context():
        db.session.add_all([
            SortingEvent(
                event_uuid="physical-export",
                uid="04A1B2C3",
                category="VIP",
                destination="RIGHT",
                outcome="success",
                data_source="physical",
                cycle_time_ms=900,
            ),
            SortingEvent(
                event_uuid="simulation-export",
                uid="04D4E5F6",
                category="STANDARD",
                destination="LEFT",
                outcome="success",
                data_source="simulation",
                cycle_time_ms=100,
            ),
        ])
        db.session.commit()
    response = client.get("/research/export/physical.csv")
    assert response.status_code == 200
    assert b"physical-export" in response.data
    assert b"simulation-export" not in response.data


def test_pc_only_deployment_switch(client, app):
    login(client)
    response = client.post(
        "/api/deployment/switch",
        json={"mode": "PC_ONLY", "confirmed": True},
    )
    assert response.status_code == 200
    assert response.get_json()["deployment_mode"] == PC_ONLY
    with app.app_context():
        assert get_deployment_mode() == PC_ONLY


def test_physical_deployment_requires_physical_pi_hardware(app, monkeypatch):
    import app.deployment as deployment_module

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "connected": True,
                "rfid_mode": "physical",
                "dobot_mode": "simulation",
                "rfid": {"connected": True, "mode": "physical"},
                "dobot": {"connected": True, "mode": "simulation"},
                "missing_coordinates": [],
                "emergency_stopped": False,
            }

    monkeypatch.setattr(deployment_module.requests, "get", lambda *args, **kwargs: Response())
    with app.app_context():
        checks = check_hardware_prerequisites()
    assert checks["rfid_connected"] is True
    assert checks["dobot_connected"] is False
    assert checks["ready"] is False


def test_pc_only_backend_cycle_cannot_log_success_without_visual_animation(client, app):
    login(client)
    before_count = client.get("/api/simulator/events").get_json()["events"]
    response = client.post(
        "/api/pc-only/cycle",
        json={"uid": "04A1B2C3"},
    )
    assert response.status_code == 409
    assert "Three.js" in response.get_json()["error"]
    assert client.get("/api/simulator/events").get_json()["events"] == before_count


def test_physical_pi_cycle_is_blocked_in_pc_only_mode(client, app):
    login(client)
    response = client.post(
        "/api/cycle/start",
        json={"uid": "04A1B2C3"},
    )
    assert response.status_code == 409
    assert "disabled" in response.get_json()["error"]


def test_raw_input_status_reports_foreground_device_filtering(app):
    listener = app.extensions["rfid_listener"]
    status = listener.status()
    assert status["vid"] == "34BF"
    assert status["pid"] == "FF03"
    assert status["capture_method"] == "Windows Raw Input"
    assert "VID/PID-filtered" in status["capture_scope"]
    assert "foreground-only" in status["capture_scope"]
    assert status["connected"] is False


def test_3d_simulator_requires_login(client):
    response = client.get("/simulator/3d")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_3d_simulator_renders_for_authenticated_user(client):
    login(client)
    response = client.get("/simulator/3d")
    assert response.status_code == 200
    assert b"Original Dobot Magician" in response.data
    assert b"not official CAD" in response.data
    assert b"dobot_simulator_3d.js" in response.data
    assert b'"three": "https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js"' in response.data
    for joint in (b"base", b"shoulder", b"elbow", b"wrist"):
        assert b'data-joint-slider="' + joint + b'"' in response.data
    assert b"Manufacturer range" in response.data
    assert b"Table 2.2" in response.data
    assert b'min="-90" max="90"' in response.data
    assert b'min="0" max="85"' in response.data
    assert b'min="-10" max="90"' in response.data
    assert b"<fieldset disabled>" in response.data
    assert b"Start Automatic Sorting" in response.data
    assert b"Enable Auto Sorting" in response.data
    assert b'id="render-quality"' in response.data
    assert b"Raw Input filters every key event by the originating device path" in response.data
    assert b"rfid-keyboard-uid" not in response.data


def test_3d_simulator_static_module_is_served(client):
    response = client.get("/static/dobot_simulator_3d.js")
    assert response.status_code == 200
    assert b"OrbitControls" in response.data
    assert b'from "./virtual_sorting.js"' in response.data
    sorting = client.get("/static/virtual_sorting.js")
    assert sorting.status_code == 200
    assert b"requestAutomaticQueueRun" in sorting.data
    assert b"removeQueuedBox" in sorting.data


def test_virtual_cycle_without_verified_box_cannot_record_sort_success(client, app):
    login(client)
    reader = FakeRawInputListener()
    app.extensions["rfid_listener"] = reader
    cycle_id = str(uuid.uuid4())
    started = client.post("/api/simulator/cycles/start", json={"cycle_id": cycle_id})
    assert started.status_code == 201

    forged = client.post(
        "/api/simulator/cycles/finish",
        json={
            "cycle_id": cycle_id,
            "box_id": "BOX-TEST-001",
            "uid": "04A1B2C3",
            "scan_source": "WINDOWS_RAW_INPUT",
        },
    )
    assert forged.status_code == 403

    arm = client.post("/api/simulator/scan-arm", json={})
    assert arm.status_code == 201
    scan_token = arm.get_json()["scan_token"]
    capture_id = reader.capture("04A1B2C3")
    consumed = client.post(
        "/api/simulator/scan/consume",
        json={"capture_id": capture_id, "scan_token": scan_token},
    )
    assert consumed.status_code == 200

    finished = client.post(
        "/api/simulator/cycles/finish",
        json={
            "cycle_id": cycle_id,
            "box_id": "BOX-TEST-001",
            "uid": "DEADBEEF",
            "scan_timestamp": 1,
            "scan_source": "WINDOWS_RAW_INPUT",
        },
    )
    assert finished.status_code == 409
    assert "virtual box is required" in finished.get_json()["error"]
    with app.app_context():
        assert SortingEvent.query.filter_by(event_uuid=cycle_id).count() == 0
    assert client.post(
        "/api/simulator/cycles/cancel",
        json={"cycle_id": cycle_id},
    ).status_code == 200


@pytest.mark.parametrize(
    "uid,scan_error,outcome,category,destination",
    [
        ("DEADBEEF", "", "fallback", None, "SAFE"),
        ("", "RFID scan timeout", "failed", None, "SAFE"),
    ],
)
def test_virtual_cycle_classifies_standard_unknown_and_scan_failure(
    client, uid, scan_error, outcome, category, destination
):
    login(client)
    cycle_id = str(uuid.uuid4())
    assert client.post("/api/simulator/cycles/start", json={"cycle_id": cycle_id}).status_code == 201
    response = client.post(
        "/api/simulator/cycles/finish",
        json={
            "cycle_id": cycle_id,
            "box_id": "BOX-TEST-002",
            "uid": uid,
            "scan_error": scan_error,
        },
    )
    assert response.status_code == 201
    event = response.get_json()
    assert event["outcome"] == outcome
    assert event["category"] == category
    assert event["destination"] == destination


@pytest.mark.parametrize(
    ("uid", "category", "destination"),
    [
        ("04A1B2C3", "VIP", "RIGHT"),
        ("04D4E5F6", "STANDARD", "LEFT"),
    ],
)
def test_success_requires_completed_visual_animation_for_verified_box(
    client, app, uid, category, destination
):
    login(client)
    reader = FakeRawInputListener()
    app.extensions["rfid_listener"] = reader
    arm = client.post("/api/simulator/box-scan/arm", json={})
    capture_id = reader.capture(uid)
    created = client.post(
        "/api/simulator/boxes/from-scan",
        json={"capture_id": capture_id, "scan_token": arm.get_json()["scan_token"]},
    )
    assert created.status_code == 201
    box = created.get_json()
    cycle_id = str(uuid.uuid4())
    assert client.post(
        "/api/simulator/cycles/start",
        json={"cycle_id": cycle_id, "box_id": box["id"]},
    ).status_code == 201

    premature = client.post(
        "/api/simulator/cycles/finish",
        json={
            "cycle_id": cycle_id,
            "box_id": box["id"],
            "animation_completed": True,
        },
    )
    assert premature.status_code == 409
    assert "duration" in premature.get_json()["error"]
    assert client.get("/api/simulator/boxes").get_json()["boxes"][0]["status"] == "PROCESSING"
    with app.app_context():
        assert SortingEvent.query.filter_by(event_uuid=cycle_id).count() == 0

    elapse_visual_cycle(app)
    unconfirmed = client.post(
        "/api/simulator/cycles/finish",
        json={
            "cycle_id": cycle_id,
            "box_id": box["id"],
            "animation_completed": False,
        },
    )
    assert unconfirmed.status_code == 409
    assert "has not confirmed completion" in unconfirmed.get_json()["error"]
    completed = client.post(
        "/api/simulator/cycles/finish",
        json={
            "cycle_id": cycle_id,
            "box_id": box["id"],
            "animation_completed": True,
            "scan_error": "",
        },
    )
    assert completed.status_code == 201
    event = completed.get_json()
    assert event["outcome"] == "success"
    assert event["category"] == category
    assert event["destination"] == destination
    assert event["cycle_time_ms"] >= app.config["SIMULATOR_MIN_SUCCESS_CYCLE_MS"]


def test_virtual_sorting_is_disabled_in_raspberry_mode(client, app):
    login(client)
    with app.app_context():
        set_deployment_mode(PC_RASPBERRY)

    response = client.post(
        "/api/simulator/cycles/start",
        json={"cycle_id": str(uuid.uuid4())},
    )
    assert response.status_code == 409
    status = client.get("/api/rfid/status")
    assert status.status_code == 200
    assert status.get_json()["connected"] is False
    assert client.post("/api/rfid/start").status_code == 409
    assert client.get("/api/rfid/stream").status_code == 409
    assert client.get("/api/simulator/boxes").status_code == 409
    assert client.post("/api/simulator/box-scan/arm", json={}).status_code == 409
    assert client.post("/api/simulator/scan-arm", json={}).status_code == 409
    simulator_page = client.get("/simulator/3d")
    assert simulator_page.status_code == 200
    assert b"Virtual sorting controls are disabled" in simulator_page.data
    assert b'<fieldset class="virtual-sorting-controls" disabled>' in simulator_page.data


def test_pi_scan_requires_ingest_token_and_simulation_mode(client, app):
    app.config["PC_INGEST_TOKEN"] = "pi-scan-test-token"
    payload = {"scan_id": str(uuid.uuid4()), "uid": "DEADBEEF"}
    headers = {"Authorization": "Bearer pi-scan-test-token"}

    unauthorized = client.post("/api/simulator/pi-scan", json=payload)
    assert unauthorized.status_code == 401
    wrong_mode = client.post(
        "/api/simulator/pi-scan",
        json=payload,
        headers=headers,
    )
    assert wrong_mode.status_code == 409

    with app.app_context():
        set_deployment_mode(PC_PI_SIMULATION)
    rejected = client.post(
        "/api/simulator/pi-scan",
        json=payload,
        headers=headers,
    )
    assert rejected.status_code == 200
    assert rejected.get_json()["accepted"] is False
    login(client)
    history = client.get("/api/simulator/scans").get_json()
    assert history["rejected_count"] == 1
    assert history["events"][0]["scan_source"] == "RASPBERRY_PI_HID"
    assert history["events"][0]["uid"] == "DEADBEEF"
    assert history["events"][0]["reason"].startswith("UID is not registered")
    assert client.get("/api/simulator/boxes").get_json()["boxes"] == []
    with app.app_context():
        assert RfidTag.query.filter_by(normalized_uid="DEADBEEF").first() is None

    tags_page = client.get("/tags")
    assert tags_page.status_code == 200
    assert b'id="scan-pi-new-tag"' in tags_page.data
    assert b"you choose the category and label before registering" in tags_page.data


def test_pi_rfid_scan_drives_only_virtual_sorting(client, app):
    login(client)
    app.config["PC_INGEST_TOKEN"] = "pi-scan-test-token"
    with app.app_context():
        set_deployment_mode(PC_PI_SIMULATION)

    scan_id = str(uuid.uuid4())
    scanned = client.post(
        "/api/simulator/pi-scan",
        json={"scan_id": scan_id, "uid": "04A1B2C3"},
        headers={"Authorization": "Bearer pi-scan-test-token"},
    )
    assert scanned.status_code == 201
    assert scanned.get_json()["scan_source"] == "RASPBERRY_PI_HID"
    box_id = scanned.get_json()["id"]

    cycle_id = str(uuid.uuid4())
    started = client.post(
        "/api/simulator/cycles/start",
        json={"cycle_id": cycle_id, "box_id": box_id},
    )
    assert started.status_code == 201
    elapse_visual_cycle(app)
    completed = client.post(
        "/api/simulator/cycles/finish",
        json={
            "cycle_id": cycle_id,
            "box_id": box_id,
            "animation_completed": True,
        },
    )
    assert completed.status_code == 201
    event = completed.get_json()
    assert event["outcome"] == "success"
    assert event["destination"] == "RIGHT"
    assert event["scan_source"] == "RASPBERRY_PI_HID"
    assert event["data_source"] == "simulation"
    assert event["deployment_mode"] == PC_PI_SIMULATION
    assert event["robot_operation_type"] == "SIMULATED"


def test_pi_simulation_mode_exposes_virtual_controls(client, app):
    login(client)
    with app.app_context():
        set_deployment_mode(PC_PI_SIMULATION)

    dashboard = client.get("/")
    assert b"PC + RASPBERRY PI RFID" in dashboard.data
    assert b"physical motion disabled" in dashboard.data
    assert b"Pi RFID Bridge Status" in dashboard.data

    response = client.get("/simulator/3d")
    assert response.status_code == 200
    assert b"PI RFID" in response.data
    assert b"no physical robot commands are sent" in response.data
    assert b'<fieldset class="virtual-sorting-controls" disabled>' not in response.data


def test_deployment_page_handles_pi_without_bridge_status(client, app, monkeypatch):
    login(client)
    with app.app_context():
        set_deployment_mode(PC_PI_SIMULATION)
    import app.routes as routes_module

    monkeypatch.setattr(
        routes_module,
        "check_pi_simulation_prerequisites",
        lambda: {
            "ready": False,
            "controller_connected": True,
            "rfid_connected": False,
            "simulated_dobot_connected": True,
            "physical_motion_disabled": True,
            "scan_bridge_enabled": False,
            "scan_bridge_running": False,
            "status": {"connected": True},
        },
    )
    response = client.get("/deployment")
    assert response.status_code == 200
    assert b"PC + Raspberry Pi 3D Simulation" in response.data
    assert b"Pi-to-PC scan bridge running: No" in response.data


def test_pi_simulation_deployment_switch_requires_safe_pi_status(client, app, monkeypatch):
    login(client)
    import app.routes as routes_module

    monitor = app.extensions["pi_status_monitor"]
    monkeypatch.setattr(monitor, "start", lambda: None)
    monkeypatch.setattr(
        routes_module,
        "check_pi_simulation_prerequisites",
        lambda: {
            "ready": False,
            "controller_connected": True,
            "rfid_connected": True,
            "simulated_dobot_connected": False,
            "physical_motion_disabled": False,
            "scan_bridge_enabled": True,
            "scan_bridge_running": False,
        },
    )
    rejected = client.post(
        "/api/deployment/switch",
        json={"mode": PC_PI_SIMULATION, "confirmed": True},
    )
    assert rejected.status_code == 409
    with app.app_context():
        assert get_deployment_mode() == PC_ONLY

    monkeypatch.setattr(
        routes_module,
        "check_pi_simulation_prerequisites",
        lambda: {
            "ready": True,
            "controller_connected": True,
            "rfid_connected": True,
            "simulated_dobot_connected": True,
            "physical_motion_disabled": True,
            "scan_bridge_enabled": True,
            "scan_bridge_running": True,
        },
    )
    activated = client.post(
        "/api/deployment/switch",
        json={"mode": PC_PI_SIMULATION, "confirmed": True},
    )
    assert activated.status_code == 200
    assert activated.get_json()["deployment_mode"] == PC_PI_SIMULATION


def test_simulator_uid_validation_uses_existing_registry(client):
    login(client)
    unknown = client.post("/api/simulator/uid", json={"uid": "0xDEADBEEF"})
    assert unknown.status_code == 200
    assert unknown.get_json()["uid"] == "DEADBEEF"
    assert unknown.get_json()["registered"] is False
    assert unknown.get_json()["category"] is None

    simulated = client.post("/api/simulator/uid", json={"uid": "04A1B2C3"})
    assert simulated.status_code == 200
    assert simulated.get_json()["registered"] is True
    assert client.get("/api/simulator/boxes").get_json()["boxes"] == []

    invalid = client.post("/api/simulator/uid", json={"uid": "123"})
    assert invalid.status_code == 400


def test_virtual_boxes_require_armed_reader_and_registered_classification(client, app):
    login(client)
    reader = FakeRawInputListener()
    app.extensions["rfid_listener"] = reader

    unarmed = client.post(
        "/api/simulator/boxes/from-scan",
        json={"uid": "04A1B2C3", "scan_token": "not-armed"},
    )
    assert unarmed.status_code == 409

    unknown_arm = client.post("/api/simulator/box-scan/arm", json={})
    unknown_capture = reader.capture("DEADBEEF")
    unknown = client.post(
        "/api/simulator/boxes/from-scan",
        json={
            "capture_id": unknown_capture,
            "scan_token": unknown_arm.get_json()["scan_token"],
        },
    )
    assert unknown.status_code == 404
    assert client.get("/api/simulator/boxes").get_json()["boxes"] == []

    vip_arm = client.post("/api/simulator/box-scan/arm", json={})
    vip_capture = reader.capture("04A1B2C3")
    vip = client.post(
        "/api/simulator/boxes/from-scan",
        json={
            "capture_id": vip_capture,
            "scan_token": vip_arm.get_json()["scan_token"],
        },
    )
    assert vip.status_code == 201
    vip_box = vip.get_json()
    assert vip_box["category"] == "VIP"
    assert vip_box["destination"] == "RIGHT"
    assert vip_box["registered"] is True
    assert vip_box["scan_source"] == "WINDOWS_RAW_INPUT"
    assert vip_box["status"] == "WAITING"

    duplicate_arm = client.post("/api/simulator/box-scan/arm", json={})
    duplicate_capture = reader.capture("04A1B2C3")
    duplicate = client.post(
        "/api/simulator/boxes/from-scan",
        json={
            "capture_id": duplicate_capture,
            "scan_token": duplicate_arm.get_json()["scan_token"],
        },
    )
    assert duplicate.status_code == 409

    standard_arm = client.post("/api/simulator/box-scan/arm", json={})
    standard_capture = reader.capture("04D4E5F6")
    standard = client.post(
        "/api/simulator/boxes/from-scan",
        json={
            "capture_id": standard_capture,
            "scan_token": standard_arm.get_json()["scan_token"],
        },
    )
    assert standard.status_code == 201
    assert standard.get_json()["category"] == "STANDARD"
    assert standard.get_json()["destination"] == "LEFT"
    assert len(client.get("/api/simulator/boxes").get_json()["boxes"]) == 2
    scan_history = client.get("/api/simulator/scans").get_json()
    assert scan_history["successful_count"] == 2
    assert scan_history["rejected_count"] == 2


def test_virtual_box_scan_canonicalizes_registered_category_and_active_status(client, app):
    login(client)
    reader = FakeRawInputListener()
    app.extensions["rfid_listener"] = reader
    with app.app_context():
        tag = RfidTag.query.filter_by(normalized_uid="04A1B2C3").first()
        tag.category = " vip tag "
        tag.status = "ACTIVE"
        db.session.commit()

    arm = client.post("/api/simulator/box-scan/arm", json={})
    capture_id = reader.capture("04A1B2C3")
    response = client.post(
        "/api/simulator/boxes/from-scan",
        json={"capture_id": capture_id, "scan_token": arm.get_json()["scan_token"]},
    )
    assert response.status_code == 201
    payload = response.get_json()
    assert payload["registered"] is True
    assert payload["category"] == "VIP"
    assert payload["destination"] == "RIGHT"


def test_waiting_virtual_box_can_be_removed_without_deleting_scan_history(client, app):
    login(client)
    reader = FakeRawInputListener()
    app.extensions["rfid_listener"] = reader
    token = client.post("/api/simulator/box-scan/arm", json={}).get_json()["scan_token"]
    capture_id = reader.capture("04A1B2C3")
    created = client.post(
        "/api/simulator/boxes/from-scan",
        json={"capture_id": capture_id, "scan_token": token},
    )
    assert created.status_code == 201
    box_id = created.get_json()["id"]

    removed = client.delete(f"/api/simulator/boxes/{box_id}", json={})
    assert removed.status_code == 200
    assert removed.get_json() == {"removed": True, "box_id": box_id}
    assert client.get("/api/simulator/boxes").get_json()["boxes"] == []
    history = client.get("/api/simulator/scans").get_json()
    assert history["successful_count"] == 1
    assert history["events"][0]["box_id"] == box_id


def test_processing_virtual_box_cannot_be_removed(client, app):
    login(client)
    reader = FakeRawInputListener()
    app.extensions["rfid_listener"] = reader
    token = client.post("/api/simulator/box-scan/arm", json={}).get_json()["scan_token"]
    capture_id = reader.capture("04A1B2C3")
    created = client.post(
        "/api/simulator/boxes/from-scan",
        json={"capture_id": capture_id, "scan_token": token},
    )
    box_id = created.get_json()["id"]
    cycle_id = str(uuid.uuid4())
    started = client.post(
        "/api/simulator/cycles/start",
        json={"cycle_id": cycle_id, "box_id": box_id},
    )
    assert started.status_code == 201

    removed = client.delete(f"/api/simulator/boxes/{box_id}", json={})
    assert removed.status_code == 409
    assert "waiting box" in removed.get_json()["error"].lower()


def test_legacy_verified_session_boxes_migrate_to_database(client, app):
    login(client)
    legacy_id = "BOX-{}".format(uuid.uuid4())
    with client.session_transaction() as flask_session:
        flask_session["simulator_boxes"] = [{
            "id": legacy_id,
            "uid": "04A1B2C3",
            "category": "VIP",
            "label": "Legacy verified box",
            "status": "WAITING",
            "scan_source": "WINDOWS_RAW_INPUT",
            "scan_timestamp": "2024-01-01T00:00:00+00:00",
        }]

    boxes = client.get("/api/simulator/boxes")
    assert boxes.status_code == 200
    assert boxes.get_json()["boxes"][0]["id"] == legacy_id
    with app.app_context():
        migrated = db.session.get(SimulatorBox, legacy_id)
        assert migrated is not None
        assert migrated.category == "VIP"


def test_incomplete_capture_is_recorded_and_continuous_arm_remains_active(client, app):
    login(client)
    reader = FakeRawInputListener()
    app.extensions["rfid_listener"] = reader
    token = client.post("/api/simulator/box-scan/arm", json={}).get_json()["scan_token"]

    capture_id = reader.capture(
        event_type="scan_error",
        message="Incomplete or invalid RFID UID rejected",
    )
    rejected = client.post(
        "/api/simulator/boxes/from-scan",
        json={"capture_id": capture_id, "scan_token": token},
    )
    assert rejected.status_code == 400
    assert reader.armed_token == token
    history = client.get("/api/simulator/scans").get_json()
    assert history["rejected_count"] == 1
    assert history["events"][0]["reason"] == "Incomplete or invalid RFID UID rejected"


def test_completed_uid_can_be_reused_after_short_duplicate_cooldown(client, app):
    login(client)
    app.config["RFID_DUPLICATE_SCAN_COOLDOWN_SECONDS"] = 0.05
    reader = FakeRawInputListener()
    app.extensions["rfid_listener"] = reader
    token = client.post("/api/simulator/box-scan/arm", json={}).get_json()["scan_token"]

    first_capture = reader.capture("04A1B2C3")
    first_box = client.post(
        "/api/simulator/boxes/from-scan",
        json={"capture_id": first_capture, "scan_token": token},
    ).get_json()
    cycle_id = str(uuid.uuid4())
    assert client.post(
        "/api/simulator/cycles/start",
        json={"cycle_id": cycle_id, "box_id": first_box["id"]},
    ).status_code == 201
    elapse_visual_cycle(app)
    assert client.post(
        "/api/simulator/cycles/finish",
        json={
            "cycle_id": cycle_id,
            "box_id": first_box["id"],
            "animation_completed": True,
        },
    ).status_code == 201
    with app.app_context():
        accepted_event = SimulatorScanEvent.query.filter_by(uid="04A1B2C3").first()
        accepted_capture_id = accepted_event.capture_id
        accepted_event.created_at = datetime.now(timezone.utc)
        db.session.commit()

    duplicate_capture = reader.capture("04A1B2C3")
    duplicate = client.post(
        "/api/simulator/boxes/from-scan",
        json={"capture_id": duplicate_capture, "scan_token": token},
    )
    assert duplicate.status_code == 409
    with app.app_context():
        accepted_event = db.session.get(SimulatorScanEvent, accepted_capture_id)
        accepted_event.created_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.session.commit()

    later_capture = reader.capture("04A1B2C3")
    later = client.post(
        "/api/simulator/boxes/from-scan",
        json={"capture_id": later_capture, "scan_token": token},
    )
    assert later.status_code == 201


@pytest.mark.parametrize(
    ("uid", "category", "destination"),
    [
        ("04A1B2C3", "VIP", "RIGHT"),
        ("04D4E5F6", "STANDARD", "LEFT"),
    ],
)
def test_queued_box_sorts_from_its_server_verified_registry_scan(
    client, app, uid, category, destination
):
    login(client)
    reader = FakeRawInputListener()
    app.extensions["rfid_listener"] = reader

    invalid_start = client.post(
        "/api/simulator/cycles/start",
        json={"cycle_id": str(uuid.uuid4()), "box_id": "BOX-FORGED"},
    )
    assert invalid_start.status_code == 409

    arm = client.post("/api/simulator/box-scan/arm", json={})
    capture_id = reader.capture(uid)
    created = client.post(
        "/api/simulator/boxes/from-scan",
        json={"capture_id": capture_id, "scan_token": arm.get_json()["scan_token"]},
    )
    assert created.status_code == 201
    box = created.get_json()

    cycle_id = str(uuid.uuid4())
    started = client.post(
        "/api/simulator/cycles/start",
        json={"cycle_id": cycle_id, "box_id": box["id"]},
    )
    assert started.status_code == 201

    elapse_visual_cycle(app)
    finished = client.post(
        "/api/simulator/cycles/finish",
        json={
            "cycle_id": cycle_id,
            "box_id": box["id"],
            "uid": "DEADBEEF",
            "scan_source": "WINDOWS_RAW_INPUT",
            "animation_completed": True,
        },
    )
    assert finished.status_code == 201
    event = finished.get_json()
    assert event["uid"] == uid
    assert event["category"] == category
    assert event["destination"] == destination
    assert event["scan_source"] == "WINDOWS_RAW_INPUT"
    assert client.get("/api/simulator/boxes").get_json()["boxes"] == []


def test_continuous_box_scanning_accepts_new_box_during_active_cycle(client, app):
    login(client)
    reader = FakeRawInputListener()
    app.extensions["rfid_listener"] = reader
    armed = client.post("/api/simulator/box-scan/arm", json={})
    token = armed.get_json()["scan_token"]

    vip_capture = reader.capture("04A1B2C3")
    vip_response = client.post(
        "/api/simulator/boxes/from-scan",
        json={"capture_id": vip_capture, "scan_token": token},
    )
    assert vip_response.status_code == 201
    vip_box = vip_response.get_json()

    cycle_id = str(uuid.uuid4())
    assert client.post(
        "/api/simulator/cycles/start",
        json={"cycle_id": cycle_id, "box_id": vip_box["id"]},
    ).status_code == 201

    standard_capture = reader.capture("04D4E5F6")
    standard_response = client.post(
        "/api/simulator/boxes/from-scan",
        json={"capture_id": standard_capture, "scan_token": token},
    )
    assert standard_response.status_code == 201
    assert standard_response.get_json()["category"] == "STANDARD"
    assert reader.armed_token == token

    elapse_visual_cycle(app)
    finished = client.post(
        "/api/simulator/cycles/finish",
        json={
            "cycle_id": cycle_id,
            "box_id": vip_box["id"],
            "animation_completed": True,
        },
    )
    assert finished.status_code == 201
    boxes = client.get("/api/simulator/boxes").get_json()["boxes"]
    assert len(boxes) == 1
    assert boxes[0]["category"] == "STANDARD"
    history = client.get("/api/simulator/scans").get_json()
    assert history["successful_count"] == 2
    assert history["rejected_count"] == 0


def test_failed_queued_box_cycle_keeps_registry_classification(client, app):
    login(client)
    reader = FakeRawInputListener()
    app.extensions["rfid_listener"] = reader

    arm = client.post("/api/simulator/box-scan/arm", json={})
    capture_id = reader.capture("04A1B2C3")
    created = client.post(
        "/api/simulator/boxes/from-scan",
        json={"capture_id": capture_id, "scan_token": arm.get_json()["scan_token"]},
    )
    assert created.status_code == 201
    box = created.get_json()

    cycle_id = str(uuid.uuid4())
    started = client.post(
        "/api/simulator/cycles/start",
        json={"cycle_id": cycle_id, "box_id": box["id"]},
    )
    assert started.status_code == 201

    stopped = client.post(
        "/api/simulator/cycles/finish",
        json={
            "cycle_id": cycle_id,
            "box_id": box["id"],
            "uid": "DEADBEEF",
            "scan_error": "Simulation stopped",
        },
    )
    assert stopped.status_code == 201
    event = stopped.get_json()
    assert event["uid"] == "04A1B2C3"
    assert event["category"] == "VIP"
    assert event["destination"] == "SAFE"
    assert event["outcome"] == "failed"


def test_raw_input_scan_consumption_uses_registry_and_rejects_replay(client, app):
    login(client)
    reader = FakeRawInputListener()
    app.extensions["rfid_listener"] = reader

    def consume_scan(uid):
        cycle_id = str(uuid.uuid4())
        assert client.post(
            "/api/simulator/cycles/start",
            json={"cycle_id": cycle_id},
        ).status_code == 201
        arm = client.post("/api/simulator/scan-arm", json={})
        assert arm.status_code == 201
        token = arm.get_json()["scan_token"]
        capture_id = reader.capture(uid)
        response = client.post(
            "/api/simulator/scan/consume",
            json={"capture_id": capture_id, "scan_token": token},
        )
        return cycle_id, token, capture_id, response

    vip_cycle, vip_token, vip_capture, vip = consume_scan("04A1B2C3")
    assert vip.status_code == 200
    assert vip.get_json()["category"] == "VIP"
    assert vip.get_json()["scan_source"] == "WINDOWS_RAW_INPUT"

    replay = client.post(
        "/api/simulator/scan/consume",
        json={"capture_id": vip_capture, "scan_token": vip_token},
    )
    assert replay.status_code == 409
    assert client.post(
        "/api/simulator/cycles/cancel",
        json={"cycle_id": vip_cycle},
    ).status_code == 200

    standard_cycle, _, _, standard = consume_scan("04D4E5F6")
    assert standard.get_json()["category"] == "STANDARD"
    assert client.post(
        "/api/simulator/cycles/cancel",
        json={"cycle_id": standard_cycle},
    ).status_code == 200

    unknown_cycle, _, _, unknown = consume_scan("DEADBEEF")
    assert unknown.status_code == 200
    assert unknown.get_json()["registered"] is False
    assert unknown.get_json()["category"] is None
    assert client.post(
        "/api/simulator/cycles/cancel",
        json={"cycle_id": unknown_cycle},
    ).status_code == 200


def test_box_scan_rejects_disconnected_or_disarmed_reader(client, app):
    login(client)
    reader = FakeRawInputListener()
    app.extensions["rfid_listener"] = reader

    token = client.post("/api/simulator/box-scan/arm", json={}).get_json()["scan_token"]
    disarm = client.post(
        "/api/simulator/box-scan/disarm",
        json={"scan_token": token},
    )
    assert disarm.status_code == 200
    disarmed_scan = client.post(
        "/api/simulator/boxes/from-scan",
        json={"capture_id": str(uuid.uuid4()), "scan_token": token},
    )
    assert disarmed_scan.status_code == 409

    reader.connected = False
    assert client.post("/api/simulator/box-scan/arm", json={}).status_code == 409
    assert client.get("/api/simulator/boxes").get_json()["boxes"] == []


def test_virtual_box_rejects_invalid_registered_classification(client, app):
    login(client)
    with app.app_context():
        db.session.add(RfidTag(
            uid="11223344",
            normalized_uid="11223344",
            category="GUEST",
            label="Invalid category test",
            status="active",
        ))
        db.session.commit()
    reader = FakeRawInputListener()
    app.extensions["rfid_listener"] = reader

    token = client.post("/api/simulator/box-scan/arm", json={}).get_json()["scan_token"]
    capture_id = reader.capture("11223344")
    response = client.post(
        "/api/simulator/boxes/from-scan",
        json={"capture_id": capture_id, "scan_token": token},
    )
    assert response.status_code == 409
    assert client.get("/api/simulator/boxes").get_json()["boxes"] == []


def test_virtual_cycle_prevents_deployment_switch_and_auto_sort_duplication(client, app):
    login(client)
    cycle_id = str(uuid.uuid4())
    assert client.post("/api/simulator/cycles/start", json={"cycle_id": cycle_id}).status_code == 201

    switch = client.post(
        "/api/deployment/switch",
        json={"mode": PC_RASPBERRY, "confirmed": True},
    )
    assert switch.status_code == 409

    with app.app_context():
        manager = app.extensions["virtual_cycle_manager"]
        processed = []
        assert manager.run_if_inactive(lambda: processed.append("auto-sort")) is False
        assert processed == []
        scan_timestamp = time.time()
        assert manager.abort(cycle_id) is True
        assert manager.run_if_inactive(
            lambda: processed.append("queued-scan"),
            scan_timestamp,
        ) is False
        assert processed == []


def test_simulator_box_id_is_in_csv_and_module_is_served(client, app):
    login(client)
    with app.app_context():
        db.session.add(SortingEvent(
            event_uuid="box-csv-event",
            box_id="BOX-CSV-001",
            uid="04A1B2C3",
            category="VIP",
            destination="RIGHT",
            outcome="success",
            data_source="simulation",
            deployment_mode=PC_ONLY,
            robot_operation_type="SIMULATED",
        ))
        db.session.commit()
    response = client.get("/export/csv")
    assert response.status_code == 200
    assert b"box_id" in response.data
    assert b"BOX-CSV-001" in response.data

    module = client.get("/static/virtual_sorting.js")
    assert module.status_code == 200
    assert b"async function startQueue" in module.data
    assert b"automaticQueueRun" in module.data
    assert b"animateBoxSpawn" in module.data
    assert b"Move to Ready / Standby" in module.data


def test_pi_status_monitor_starts_and_stays_subscribable(app):
    monitor = app.extensions["pi_status_monitor"]
    subscriber = monitor.subscribe()
    initial = subscriber.get(timeout=1)
    assert "connected" in initial
    monitor.unsubscribe(subscriber)


def test_pc_raspberry_switch_requires_confirmed_ready_hardware(client, app, monkeypatch):
    login(client)
    import app.routes as routes_module

    monkeypatch.setattr(
        routes_module,
        "check_hardware_prerequisites",
        lambda: {
            "ready": False,
            "controller_connected": False,
            "rfid_connected": False,
            "dobot_connected": False,
            "coordinates_calibrated": False,
            "emergency_stop_reset": False,
            "error": "offline",
        },
    )
    response = client.post(
        "/api/deployment/switch",
        json={"mode": "PC_RASPBERRY", "confirmed": True},
    )
    assert response.status_code == 409
    with app.app_context():
        assert get_deployment_mode() == PC_ONLY

