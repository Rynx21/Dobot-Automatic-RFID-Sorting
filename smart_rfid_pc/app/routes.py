import csv
import hmac
import io
import secrets
import uuid
import json
import queue
from datetime import datetime, timedelta, timezone

from flask import Blueprint, Response, current_app, flash, jsonify, redirect, render_template, request, session, url_for, stream_with_context
from flask_login import current_user, login_required
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from . import csrf, db
from .analytics import get_research_summary
from .backup import create_backup
from .database import normalize_uid, parse_uid_input
from .models import RfidTag, SimulatorBox, SimulatorScanEvent, SortingEvent, SystemStatus, User
from .network_client import RaspberryClient
from .models import TrialSession
from .analytics import get_physical_research_metrics, calculate_percentage_difference
from .research_reports import csv_export, summary_csv, create_charts
from .deployment import (
    PC_ONLY,
    PC_RASPBERRY,
    PC_PI_SIMULATION,
    SIMULATOR_MODES,
    get_deployment_mode,
    set_deployment_mode,
    check_hardware_prerequisites,
    check_pi_simulation_prerequisites,
)
from .windows_raw_input import is_reader_device_path

main_bp = Blueprint("main", __name__)


def create_simulation_event(uid=None, cycle_time_ms=None):
    uid_normalized = normalize_uid(uid) if uid else None
    tag = RfidTag.query.filter_by(normalized_uid=uid_normalized, status="active").first() if uid_normalized else None

    if not uid_normalized:
        outcome = "failed"
        category = None
        destination = None
        error_reason = "RFID read timeout"
    elif not tag:
        outcome = "fallback"
        category = None
        destination = "SAFE"
        error_reason = "Unregistered RFID UID"
    else:
        outcome = "success"
        category = tag.category
        destination = "RIGHT" if tag.category == "VIP" else "LEFT"
        error_reason = None

    if cycle_time_ms is None:
        cycle_time_ms = 1200 if outcome == "success" else 650

    event = SortingEvent(
        event_uuid=str(uuid.uuid4()),
        uid=uid_normalized,
        category=category,
        destination=destination,
        outcome=outcome,
        error_reason=error_reason,
        data_source="simulation",
        scan_source="SIMULATED_UID_ENTRY",
        cycle_time_ms=int(cycle_time_ms),
        scan_timestamp=datetime.now(timezone.utc),
        deployment_mode=get_deployment_mode(),
        robot_operation_type="SIMULATED",
        completed_at=datetime.now(timezone.utc),
    )
    db.session.add(event)
    db.session.commit()
    return event


@main_bp.route("/")
@login_required
def dashboard():
    events = SortingEvent.query.order_by(SortingEvent.created_at.desc()).limit(10).all()
    statuses = {s.component: s for s in SystemStatus.query.all()}
    counts = get_research_summary()
    return render_template(
        "dashboard.html",
        events=events,
        statuses=statuses,
        counts=counts,
        deployment_mode=get_deployment_mode(),
    )


@main_bp.route("/simulator/3d")
@login_required
def simulator_3d():
    return render_template(
        "simulator_3d.html",
        deployment_mode=get_deployment_mode(),
    )


def virtual_cycle_manager():
    return current_app.extensions["virtual_cycle_manager"]


def normalize_rfid_category(value):
    """Return a canonical registry class without treating unknown values as Standard."""
    normalized = str(value or "").strip().upper().replace("_", " ").replace("-", " ")
    aliases = {
        "VIP": "VIP",
        "VIP TAG": "VIP",
        "STANDARD": "STANDARD",
        "STANDARD TAG": "STANDARD",
    }
    return aliases.get(normalized)


def is_active_rfid_tag(tag):
    return bool(tag and str(tag.status or "").strip().lower() == "active")


def simulator_box_payload(box):
    category = normalize_rfid_category(box.category)
    return {
        "id": box.id,
        "uid": box.uid,
        "category": category,
        "destination": "RIGHT" if category == "VIP" else "LEFT" if category == "STANDARD" else None,
        "label": box.label,
        "status": box.status,
        "scan_source": box.scan_source,
        "scan_timestamp": box.scan_timestamp.isoformat() if box.scan_timestamp else None,
    }


def simulator_scan_payload(event):
    return {
        "capture_id": event.capture_id,
        "uid": event.uid,
        "category": event.category,
        "outcome": event.outcome,
        "reason": event.reason,
        "scan_source": event.scan_source,
        "box_id": event.box_id,
        "scan_timestamp": event.scan_timestamp.isoformat() if event.scan_timestamp else None,
        "created_at": event.created_at.isoformat() if event.created_at else None,
    }


def simulator_event_payload(event):
    return {
        "event_uuid": event.event_uuid,
        "box_id": event.box_id,
        "uid": event.uid,
        "category": event.category,
        "destination": event.destination,
        "outcome": event.outcome,
        "error_reason": event.error_reason,
        "data_source": event.data_source,
        "deployment_mode": event.deployment_mode,
        "robot_operation_type": event.robot_operation_type,
        "cycle_time_ms": event.cycle_time_ms,
        "started_at": event.started_at.isoformat() if event.started_at else None,
        "completed_at": event.completed_at.isoformat() if event.completed_at else None,
        "scan_timestamp": event.scan_timestamp.isoformat() if event.scan_timestamp else None,
        "scan_source": event.scan_source,
    }


@main_bp.route("/api/simulator/registry")
@login_required
def api_simulator_registry():
    tags = RfidTag.query.order_by(RfidTag.category, RfidTag.normalized_uid).all()
    return jsonify({
        "deployment_mode": get_deployment_mode(),
        "tags": [{
            "uid": tag.normalized_uid,
            "category": normalize_rfid_category(tag.category),
            "label": tag.label,
        } for tag in tags if is_active_rfid_tag(tag) and normalize_rfid_category(tag.category)],
    })


@main_bp.route("/api/simulator/uid", methods=["POST"])
@login_required
def api_simulator_uid():
    data = request.get_json(silent=True) or {}
    uid, detected_format = parse_uid_input(data.get("uid"))
    if not uid or len(uid) not in (8, 14):
        return jsonify({"error": "UID must be valid 4-byte or 7-byte RFID data"}), 400
    tag = RfidTag.query.filter_by(normalized_uid=uid).first()
    category = normalize_rfid_category(tag.category) if is_active_rfid_tag(tag) else None
    return jsonify({
        "uid": uid,
        "detected_format": detected_format,
        "registered": category in ("VIP", "STANDARD"),
        "category": category,
        "label": tag.label if tag else "",
    })


@main_bp.route("/api/simulator/boxes", methods=["GET"])
@login_required
def api_simulator_boxes():
    if get_deployment_mode() not in SIMULATOR_MODES:
        return jsonify({"error": "Virtual boxes are unavailable outside a simulation mode"}), 409
    legacy_boxes = session.get("simulator_boxes", [])
    migrated = False
    for legacy_box in legacy_boxes:
        if (
            not isinstance(legacy_box, dict)
            or legacy_box.get("scan_source") != "WINDOWS_RAW_INPUT"
            or legacy_box.get("category") not in ("VIP", "STANDARD")
            or SimulatorBox.query.filter_by(id=legacy_box.get("id")).first()
        ):
            continue
        uid, _ = parse_uid_input(legacy_box.get("uid"))
        tag = RfidTag.query.filter_by(normalized_uid=uid, status="active").first()
        if not tag or tag.category != legacy_box.get("category"):
            continue
        try:
            scan_timestamp = datetime.fromisoformat(legacy_box["scan_timestamp"])
            if scan_timestamp.tzinfo is None:
                scan_timestamp = scan_timestamp.replace(tzinfo=timezone.utc)
        except (KeyError, TypeError, ValueError):
            scan_timestamp = datetime.now(timezone.utc)
        status = legacy_box.get("status", "WAITING")
        db.session.add(SimulatorBox(
            id=str(legacy_box["id"]),
            user_id=current_user.id,
            uid=uid,
            active_uid=None if status == "SORTED" else uid,
            category=tag.category,
            label=tag.label,
            status=status,
            scan_source="WINDOWS_RAW_INPUT",
            scan_timestamp=scan_timestamp,
        ))
        migrated = True
    if migrated:
        db.session.commit()
        session.pop("simulator_boxes", None)
    boxes = SimulatorBox.query.filter(
        SimulatorBox.user_id == current_user.id,
        SimulatorBox.status != "SORTED",
    ).order_by(SimulatorBox.created_at).all()
    return jsonify({"boxes": [simulator_box_payload(box) for box in boxes]})


@main_bp.route("/api/simulator/scans", methods=["GET"])
@login_required
def api_simulator_scans():
    if get_deployment_mode() not in SIMULATOR_MODES:
        return jsonify({"error": "Virtual RFID scan history is unavailable outside a simulation mode"}), 409
    user_scans = SimulatorScanEvent.query.filter_by(user_id=current_user.id)
    successful_count = user_scans.filter_by(outcome="ACCEPTED").count()
    rejected_count = user_scans.filter_by(outcome="REJECTED").count()
    recent = user_scans.order_by(
        SimulatorScanEvent.created_at.desc()
    ).limit(20).all()
    return jsonify({
        "successful_count": successful_count,
        "rejected_count": rejected_count,
        "events": [simulator_scan_payload(event) for event in recent],
    })


@main_bp.route("/api/simulator/pi-scan", methods=["POST"])
@csrf.exempt
def api_simulator_pi_scan():
    expected = current_app.config["PC_INGEST_TOKEN"]
    authorization = request.headers.get("Authorization", "")
    if not expected or not hmac.compare_digest(
        authorization,
        "Bearer {}".format(expected),
    ):
        return jsonify({"error": "Unauthorized"}), 401
    if get_deployment_mode() != PC_PI_SIMULATION:
        return jsonify({"error": "Pi RFID forwarding is available only in PC + Pi 3D simulation mode"}), 409

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "JSON scan payload required"}), 400
    try:
        scan_id = str(uuid.UUID(str(data.get("scan_id", ""))))
    except (ValueError, AttributeError):
        return jsonify({"error": "A valid scan_id is required"}), 400

    existing_event = db.session.get(SimulatorScanEvent, scan_id)
    if existing_event:
        return jsonify({
            "accepted": existing_event.outcome == "ACCEPTED",
            "duplicate": True,
            "scan_event": simulator_scan_payload(existing_event),
        }), 200

    owner = User.query.filter_by(
        username=current_app.config["DEFAULT_ADMIN_USER"]
    ).first()
    if not owner:
        return jsonify({"error": "Default application user is unavailable"}), 503

    now = datetime.now(timezone.utc)
    try:
        scan_timestamp = datetime.fromisoformat(
            str(data.get("scan_timestamp", "")).replace("Z", "+00:00")
        )
        if scan_timestamp.tzinfo is None:
            scan_timestamp = scan_timestamp.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        scan_timestamp = now

    def reject_scan(reason, uid=None, category=None):
        event = SimulatorScanEvent(
            capture_id=scan_id,
            user_id=owner.id,
            uid=uid,
            category=category,
            outcome="REJECTED",
            reason=reason,
            scan_source="RASPBERRY_PI_HID",
            scan_timestamp=scan_timestamp,
        )
        db.session.add(event)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            duplicate = db.session.get(SimulatorScanEvent, scan_id)
            if duplicate:
                return jsonify({
                    "accepted": duplicate.outcome == "ACCEPTED",
                    "duplicate": True,
                    "scan_event": simulator_scan_payload(duplicate),
                }), 200
            current_app.logger.exception("Unable to save rejected Raspberry Pi scan %s", scan_id)
            return jsonify({"error": "Unable to save rejected RFID scan"}), 500
        return jsonify({
            "accepted": False,
            "scan_id": scan_id,
            "reason": reason,
        }), 200

    uid, _ = parse_uid_input(data.get("uid"))
    if not uid or len(uid) not in (8, 14):
        return reject_scan("Incomplete or invalid RFID UID", uid or None)

    tag = RfidTag.query.filter_by(normalized_uid=uid).first()
    if not is_active_rfid_tag(tag):
        return reject_scan(
            "UID is not registered as an active VIP or Standard tag",
            uid,
        )
    category = normalize_rfid_category(tag.category)
    if category not in ("VIP", "STANDARD"):
        return reject_scan(
            "Registered UID has no valid VIP or Standard classification",
            uid,
            str(tag.category),
        )

    active_box = SimulatorBox.query.filter_by(
        user_id=owner.id,
        active_uid=uid,
    ).first()
    if active_box:
        return reject_scan("UID is already assigned to an active virtual box", uid, category)

    cooldown = max(
        0.0,
        float(current_app.config.get("RFID_DUPLICATE_SCAN_COOLDOWN_SECONDS", 0.75)),
    )
    if cooldown:
        cutoff = now - timedelta(seconds=cooldown)
        recent_scan = SimulatorScanEvent.query.filter(
            SimulatorScanEvent.user_id == owner.id,
            SimulatorScanEvent.uid == uid,
            SimulatorScanEvent.outcome == "ACCEPTED",
            SimulatorScanEvent.created_at >= cutoff,
        ).order_by(SimulatorScanEvent.created_at.desc()).first()
        if recent_scan:
            return reject_scan("Duplicate scan suppressed by the short reader cooldown", uid, category)

    active_count = SimulatorBox.query.filter(
        SimulatorBox.user_id == owner.id,
        SimulatorBox.status != "SORTED",
    ).count()
    if active_count >= 5:
        return reject_scan("The virtual loading area already has five active boxes", uid, category)

    box_id = "BOX-{}".format(uuid.uuid4())
    box = SimulatorBox(
        id=box_id,
        user_id=owner.id,
        uid=uid,
        active_uid=uid,
        category=category,
        label=tag.label,
        status="WAITING",
        scan_source="RASPBERRY_PI_HID",
        scan_timestamp=scan_timestamp,
    )
    scan_event = SimulatorScanEvent(
        capture_id=scan_id,
        user_id=owner.id,
        uid=uid,
        category=category,
        outcome="ACCEPTED",
        scan_source="RASPBERRY_PI_HID",
        box_id=box_id,
        scan_timestamp=scan_timestamp,
    )
    db.session.add_all((box, scan_event))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        duplicate = db.session.get(SimulatorScanEvent, scan_id)
        if duplicate:
            return jsonify({
                "accepted": duplicate.outcome == "ACCEPTED",
                "duplicate": True,
                "scan_event": simulator_scan_payload(duplicate),
            }), 200
        current_app.logger.exception("Unable to save Raspberry Pi scan %s", scan_id)
        return jsonify({"error": "Unable to save Raspberry Pi RFID scan"}), 500

    return jsonify({
        "accepted": True,
        **simulator_box_payload(box),
        "scan_event": simulator_scan_payload(scan_event),
    }), 201


@main_bp.route("/api/simulator/boxes/<box_id>", methods=["DELETE"])
@login_required
def api_simulator_box_remove(box_id):
    if get_deployment_mode() not in SIMULATOR_MODES:
        return jsonify({"error": "Virtual boxes cannot be removed outside a simulation mode"}), 409
    box = SimulatorBox.query.filter_by(
        id=box_id,
        user_id=current_user.id,
    ).first()
    if not box:
        return jsonify({"error": "Virtual box was not found"}), 404
    if box.status != "WAITING" or box.cycle_id:
        return jsonify({"error": "Only a waiting box can be removed from the queue"}), 409
    try:
        db.session.delete(box)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to remove queued virtual box %s", box_id)
        return jsonify({"error": "Unable to remove the virtual box"}), 500
    return jsonify({"removed": True, "box_id": box_id})


@main_bp.route("/api/simulator/boxes/reset", methods=["POST"])
@login_required
def api_simulator_boxes_reset():
    if get_deployment_mode() not in SIMULATOR_MODES:
        return jsonify({"error": "Virtual boxes cannot be reset outside a simulation mode"}), 409
    if virtual_cycle_manager().is_active():
        return jsonify({"error": "Stop the active virtual cycle before resetting boxes"}), 409
    boxes = SimulatorBox.query.filter(
        SimulatorBox.user_id == current_user.id,
        SimulatorBox.status.in_(("FAILED", "STOPPED")),
    ).all()
    for box in boxes:
        box.status = "WAITING"
        box.cycle_id = None
    db.session.commit()
    return jsonify({"reset_count": len(boxes)})


@main_bp.route("/api/simulator/box-scan/arm", methods=["POST"])
@login_required
def api_simulator_box_scan_arm():
    if get_deployment_mode() != PC_ONLY:
        return jsonify({"error": "Virtual box scanning is available only in PC-only mode"}), 409
    listener = current_app_listener()
    if not listener:
        return jsonify({"error": "Windows RFID listener is not initialized"}), 503
    reader = listener.status()
    if not reader.get("running"):
        listener.start()
        reader = listener.status()
    if not reader.get("connected"):
        return jsonify({
            "error": reader.get("error")
            or "Windows Raw Input does not enumerate the configured RFID keyboard"
        }), 409

    existing_arm = session.get("simulator_box_scan_arm")
    if existing_arm and listener.arm(
        existing_arm.get("token"),
        "BOX_CREATION",
        None,
    ):
        return jsonify({
            "scan_token": existing_arm["token"],
            "continuous": True,
            "reader_present": True,
            "capture_method": "WINDOWS_RAW_INPUT",
            "capture_status": "ARMED_FOREGROUND_ONLY",
        }), 200
    if existing_arm:
        listener.disarm(existing_arm.get("token"))

    scan_token = secrets.token_urlsafe(32)
    if not listener.arm(scan_token, "BOX_CREATION", None):
        return jsonify({"error": "Unable to arm the foreground Raw Input capture window"}), 409
    session["simulator_box_scan_arm"] = {"token": scan_token}
    return jsonify({
        "scan_token": scan_token,
        "continuous": True,
        "reader_present": True,
        "capture_method": "WINDOWS_RAW_INPUT",
        "capture_status": "ARMED_FOREGROUND_ONLY",
    }), 201


@main_bp.route("/api/simulator/scan-arm", methods=["POST"])
@login_required
def api_simulator_scan_arm():
    if get_deployment_mode() != PC_ONLY:
        return jsonify({"error": "Windows RFID scanning is available only in PC-only mode"}), 409
    cycle_id = session.get("simulator_active_cycle_id")
    if not cycle_id:
        return jsonify({"error": "Start a virtual sorting cycle before arming RFID capture"}), 409
    listener = current_app_listener()
    if not listener:
        return jsonify({"error": "Windows RFID listener is not initialized"}), 503
    reader = listener.status()
    if not reader.get("running"):
        listener.start()
        reader = listener.status()
    if not reader.get("connected"):
        return jsonify({
            "error": reader.get("error")
            or "Windows Raw Input does not enumerate the configured RFID keyboard"
        }), 409

    old_arm = session.pop("simulator_sort_scan_arm", None)
    if old_arm:
        listener.disarm(old_arm.get("token"))
    scan_token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc).timestamp() + 30
    if not listener.arm(scan_token, "SORTING", expires_at):
        return jsonify({"error": "Unable to arm the foreground Raw Input capture window"}), 409
    session["simulator_sort_scan_arm"] = {
        "token": scan_token,
        "expires_at": expires_at,
        "cycle_id": cycle_id,
    }
    return jsonify({
        "scan_token": scan_token,
        "expires_in": 30,
        "capture_method": "WINDOWS_RAW_INPUT",
        "capture_status": "FOREGROUND_ONLY",
    }), 201


@main_bp.route("/api/simulator/box-scan/disarm", methods=["POST"])
@login_required
def api_simulator_box_scan_disarm():
    data = request.get_json(silent=True) or {}
    scan_token = str(data.get("scan_token", ""))
    disarmed = False
    listener = current_app_listener()
    for session_key in ("simulator_box_scan_arm", "simulator_sort_scan_arm"):
        arm = session.get(session_key, {})
        if arm and scan_token and hmac.compare_digest(
            str(arm.get("token", "")), scan_token
        ):
            session.pop(session_key, None)
            if listener:
                listener.disarm(scan_token)
            disarmed = True
    return jsonify({"armed": False, "disarmed": disarmed})


@main_bp.route("/api/simulator/boxes/from-scan", methods=["POST"])
@login_required
def api_simulator_box_from_scan():
    if get_deployment_mode() != PC_ONLY:
        return jsonify({"error": "Virtual box creation is available only in PC-only mode"}), 409

    data = request.get_json(silent=True) or {}
    arm = session.get("simulator_box_scan_arm")
    scan_token = str(data.get("scan_token", ""))
    if (
        not arm
        or not scan_token
        or not hmac.compare_digest(str(arm.get("token", "")), scan_token)
    ):
        return jsonify({"error": "Arm continuous Raw Input capture before scanning a box"}), 409

    listener = current_app_listener()
    if not listener:
        return jsonify({"error": "Windows RFID listener is not initialized"}), 503
    reader_status = listener.status()
    if (
        not reader_status.get("connected")
        or reader_status.get("capture_status") != "ARMED_FOREGROUND_ONLY"
        or reader_status.get("capture_purpose") != "BOX_CREATION"
    ):
        return jsonify({
            "error": "The RFID reader must be connected and continuous capture armed; no box was created"
        }), 409
    capture = listener.consume_scan(data.get("capture_id"), scan_token)
    if not capture:
        return jsonify({"error": "No verified Raw Input scan is available; no box was created"}), 409
    if (
        capture.get("scan_source") != "WINDOWS_RAW_INPUT"
        or capture.get("vid") != "34BF"
        or capture.get("pid") != "FF03"
        or not is_reader_device_path(capture.get("device_path"))
    ):
        return jsonify({"error": "Scan did not originate from the configured RFID reader"}), 403

    capture_id = str(capture["capture_id"])
    existing_event = db.session.get(SimulatorScanEvent, capture_id)
    if existing_event:
        return jsonify({
            "error": "This RFID scan was already processed",
            "duplicate": True,
            "scan_event": simulator_scan_payload(existing_event),
        }), 409

    try:
        scan_timestamp = datetime.fromtimestamp(
            float(capture.get("scan_timestamp")),
            timezone.utc,
        )
    except (TypeError, ValueError, OverflowError):
        scan_timestamp = datetime.now(timezone.utc)
        capture_error = "Raw Input scan timestamp was invalid"
    else:
        capture_error = capture.get("message") if capture.get("event_type") == "scan_error" else None

    def reject_scan(message, status_code, uid=None, category=None):
        event = SimulatorScanEvent(
            capture_id=capture_id,
            user_id=current_user.id,
            uid=uid,
            category=category,
            outcome="REJECTED",
            reason=message,
            scan_source="WINDOWS_RAW_INPUT",
            scan_timestamp=scan_timestamp,
        )
        db.session.add(event)
        db.session.commit()
        return jsonify({
            "error": message,
            "uid": uid,
            "category": category,
            "scan_event": simulator_scan_payload(event),
        }), status_code

    if capture_error:
        return reject_scan(capture_error, 400)

    uid, _ = parse_uid_input(capture.get("uid"))
    if not uid or len(uid) not in (8, 14):
        return reject_scan("Incomplete or invalid RFID UID; no box was created", 400, uid)
    tag = RfidTag.query.filter_by(normalized_uid=uid).first()
    if not is_active_rfid_tag(tag):
        return reject_scan(
            "UID is not registered as an active VIP or Standard tag; no box was created",
            404,
            uid,
        )
    category = normalize_rfid_category(tag.category)
    if category not in ("VIP", "STANDARD"):
        return reject_scan(
            "Registered UID has no valid VIP or Standard classification; no box was created",
            409,
            uid,
            str(tag.category),
        )

    active_box = SimulatorBox.query.filter_by(
        user_id=current_user.id,
        active_uid=uid,
    ).first()
    if active_box:
        return reject_scan("UID is already assigned to an active virtual box", 409, uid, category)

    cooldown = max(
        0.0,
        float(current_app.config.get("RFID_DUPLICATE_SCAN_COOLDOWN_SECONDS", 0.75)),
    )
    if cooldown:
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=cooldown)
        recent_scan = SimulatorScanEvent.query.filter(
            SimulatorScanEvent.user_id == current_user.id,
            SimulatorScanEvent.uid == uid,
            SimulatorScanEvent.outcome == "ACCEPTED",
            SimulatorScanEvent.created_at >= cutoff,
        ).order_by(SimulatorScanEvent.created_at.desc()).first()
        if recent_scan:
            return reject_scan(
                "Duplicate scan suppressed by the short reader cooldown",
                409,
                uid,
                tag.category,
            )

    active_count = SimulatorBox.query.filter(
        SimulatorBox.user_id == current_user.id,
        SimulatorBox.status != "SORTED",
    ).count()
    if active_count >= 5:
        return reject_scan(
            "The virtual loading area already has five active boxes",
            409,
            uid,
            tag.category,
        )

    box_id = "BOX-{}".format(uuid.uuid4())
    box = SimulatorBox(
        id=box_id,
        user_id=current_user.id,
        uid=uid,
        active_uid=uid,
        category=category,
        label=tag.label,
        status="WAITING",
        scan_source="WINDOWS_RAW_INPUT",
        scan_timestamp=scan_timestamp,
    )
    scan_event = SimulatorScanEvent(
        capture_id=capture_id,
        user_id=current_user.id,
        uid=uid,
        category=category,
        outcome="ACCEPTED",
        scan_source="WINDOWS_RAW_INPUT",
        box_id=box_id,
        scan_timestamp=scan_timestamp,
    )
    db.session.add_all((box, scan_event))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        if SimulatorScanEvent.query.filter_by(capture_id=capture_id).first():
            return jsonify({"error": "This RFID scan was already processed", "duplicate": True}), 409
        if SimulatorBox.query.filter_by(
            user_id=current_user.id,
            active_uid=uid,
        ).first():
            return reject_scan("UID is already assigned to an active virtual box", 409, uid, category)
        current_app.logger.exception("Unable to create virtual box from Raw Input scan %s", capture_id)
        return jsonify({"error": "Unable to save the validated RFID scan"}), 500

    return jsonify({
        **simulator_box_payload(box),
        "registered": True,
        "reader_present": True,
        "scan_event": simulator_scan_payload(scan_event),
    }), 201


@main_bp.route("/api/simulator/scan/consume", methods=["POST"])
@login_required
def api_simulator_scan_consume():
    if get_deployment_mode() != PC_ONLY:
        return jsonify({"error": "Windows RFID scanning is available only in PC-only mode"}), 409
    data = request.get_json(silent=True) or {}
    arm = session.get("simulator_sort_scan_arm")
    scan_token = str(data.get("scan_token", ""))
    if (
        not arm
        or not scan_token
        or not hmac.compare_digest(str(arm.get("token", "")), scan_token)
        or datetime.now(timezone.utc).timestamp() > float(arm.get("expires_at", 0))
    ):
        session.pop("simulator_sort_scan_arm", None)
        if arm and scan_token and hmac.compare_digest(
            str(arm.get("token", "")), scan_token
        ):
            listener = current_app_listener()
            if listener:
                listener.disarm(scan_token)
        return jsonify({"error": "Arm the Raw Input capture window before scanning"}), 409
    if arm.get("cycle_id") != session.get("simulator_active_cycle_id"):
        session.pop("simulator_sort_scan_arm", None)
        listener = current_app_listener()
        if listener:
            listener.disarm(arm.get("token"))
        return jsonify({"error": "Raw Input arm does not belong to the active cycle"}), 409
    session.pop("simulator_sort_scan_arm", None)

    listener = current_app_listener()
    capture = listener.consume_scan(data.get("capture_id"), scan_token) if listener else None
    if not capture:
        if listener:
            listener.disarm(scan_token)
        return jsonify({"error": "No verified Raw Input scan is available"}), 409
    if (
        capture.get("scan_source") != "WINDOWS_RAW_INPUT"
        or capture.get("vid") != "34BF"
        or capture.get("pid") != "FF03"
        or not is_reader_device_path(capture.get("device_path"))
    ):
        return jsonify({"error": "Scan did not originate from the configured RFID reader"}), 403

    uid, detected_format = parse_uid_input(capture.get("uid"))
    if not uid or len(uid) not in (8, 14):
        return jsonify({"error": "Invalid RFID UID received from Raw Input"}), 400
    tag = RfidTag.query.filter_by(normalized_uid=uid, status="active").first()
    session["simulator_consumed_raw_scan"] = {
        "cycle_id": arm["cycle_id"],
        "uid": uid,
        "scan_timestamp": capture.get("scan_timestamp"),
        "scan_source": "WINDOWS_RAW_INPUT",
    }
    return jsonify({
        "uid": uid,
        "detected_format": detected_format,
        "registered": bool(tag),
        "category": tag.category if tag else None,
        "label": tag.label if tag else "",
        "scan_timestamp": capture.get("scan_timestamp"),
        "scan_source": "WINDOWS_RAW_INPUT",
    })


@main_bp.route("/api/simulator/events")
@login_required
def api_simulator_events():
    mode = get_deployment_mode()
    query = SortingEvent.query.filter_by(deployment_mode=mode)
    if mode in SIMULATOR_MODES:
        query = query.filter_by(data_source="simulation", robot_operation_type="SIMULATED")
    else:
        query = query.filter_by(data_source="physical", robot_operation_type="PHYSICAL")
    events = query.order_by(SortingEvent.created_at.desc()).limit(50).all()
    return jsonify({
        "deployment_mode": mode,
        "events": [simulator_event_payload(event) for event in events],
    })


@main_bp.route("/api/simulator/cycles/start", methods=["POST"])
@login_required
def api_simulator_cycle_start():
    if get_deployment_mode() not in SIMULATOR_MODES:
        return jsonify({"error": "Virtual sorting is disabled outside a simulation mode"}), 409
    data = request.get_json(silent=True) or {}
    try:
        cycle_id = str(uuid.UUID(str(data.get("cycle_id", ""))))
    except (ValueError, AttributeError):
        return jsonify({"error": "A valid cycle_id is required"}), 400
    box_id = str(data.get("box_id", "")).strip()
    box_record = None
    if box_id:
        box_record = SimulatorBox.query.filter_by(
            id=box_id,
            user_id=current_user.id,
        ).first()
        if not box_record or box_record.status != "WAITING":
            return jsonify({"error": "Box is not available in the server-side sorting queue"}), 409
        uid, _ = parse_uid_input(box_record.uid)
        tag = RfidTag.query.filter_by(normalized_uid=uid).first()
        category = normalize_rfid_category(tag.category) if is_active_rfid_tag(tag) else None
        if (
            category not in ("VIP", "STANDARD")
            or category != normalize_rfid_category(box_record.category)
            or box_record.scan_source not in ("WINDOWS_RAW_INPUT", "RASPBERRY_PI_HID")
        ):
            return jsonify({"error": "Box no longer matches an active registry classification"}), 409
    if SortingEvent.query.filter_by(event_uuid=cycle_id).first():
        return jsonify({"error": "This sorting cycle has already been recorded"}), 409
    try:
        started_at = virtual_cycle_manager().start(cycle_id)
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 409
    if box_record:
        box_record.status = "PROCESSING"
        box_record.cycle_id = cycle_id
        try:
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            virtual_cycle_manager().abort(cycle_id)
            current_app.logger.exception("Unable to mark virtual box %s as processing", box_id)
            return jsonify({"error": "Unable to update the virtual sorting queue"}), 500
    old_arm = session.pop("simulator_sort_scan_arm", None)
    if old_arm:
        listener = current_app_listener()
        if listener:
            listener.disarm(old_arm.get("token"))
    session["simulator_active_cycle_id"] = cycle_id
    if box_record:
        session["simulator_active_cycle_box"] = {
            "cycle_id": cycle_id,
            "box_id": box_id,
        }
    else:
        session.pop("simulator_active_cycle_box", None)
    session.pop("simulator_consumed_raw_scan", None)
    session.pop("simulator_sort_scan_arm", None)
    return jsonify({"cycle_id": cycle_id, "started_at": started_at.isoformat()}), 201


@main_bp.route("/api/simulator/cycles/finish", methods=["POST"])
@login_required
def api_simulator_cycle_finish():
    if get_deployment_mode() not in SIMULATOR_MODES:
        return jsonify({"error": "Virtual sorting is disabled outside a simulation mode"}), 409
    data = request.get_json(silent=True) or request.form.to_dict()
    try:
        cycle_id = str(uuid.UUID(str(data.get("cycle_id", ""))))
    except (ValueError, AttributeError):
        return jsonify({"error": "A valid cycle_id is required"}), 400
    box_id = str(data.get("box_id", "")).strip()
    if not box_id or len(box_id) > 50:
        return jsonify({"error": "A valid box_id is required"}), 400

    requested_scan_source = data.get("scan_source") or None
    if requested_scan_source not in (
        None,
        "WINDOWS_RAW_INPUT",
        "RASPBERRY_PI_HID",
        "SIMULATED_UID_ENTRY",
    ):
        return jsonify({"error": "Invalid RFID scan source"}), 400

    manager = virtual_cycle_manager()
    existing = SortingEvent.query.filter_by(event_uuid=cycle_id).first()
    if existing:
        manager.abort(cycle_id)
        if session.get("simulator_active_cycle_id") == cycle_id:
            session.pop("simulator_active_cycle_id", None)
            session.pop("simulator_consumed_raw_scan", None)
            session.pop("simulator_active_cycle_box", None)
        active_arm = session.pop("simulator_sort_scan_arm", None)
        if active_arm:
            listener = current_app_listener()
            if listener:
                listener.disarm(active_arm.get("token"))
        return jsonify({**simulator_event_payload(existing), "duplicate": True}), 200
    try:
        started_at, cycle_time_ms = manager.snapshot(cycle_id)
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 409

    trusted_box = SimulatorBox.query.filter_by(
        id=box_id,
        user_id=current_user.id,
        cycle_id=cycle_id,
    ).first()
    if trusted_box:
        if (
            trusted_box.scan_source not in ("WINDOWS_RAW_INPUT", "RASPBERRY_PI_HID")
            or requested_scan_source == "SIMULATED_UID_ENTRY"
        ):
            return jsonify({"error": "Queued box no longer has a trusted physical scan"}), 409
        scan_source = trusted_box.scan_source
        uid_input = trusted_box.uid
        raw_scan_timestamp = trusted_box.scan_timestamp.isoformat()
    else:
        if SimulatorBox.query.filter_by(
            id=box_id,
            user_id=current_user.id,
        ).first():
            return jsonify({"error": "Sorting cycle does not match its queued box"}), 409
    trusted_scan = session.get("simulator_consumed_raw_scan")
    if not trusted_box and trusted_scan and trusted_scan.get("cycle_id") == cycle_id:
        scan_source = "WINDOWS_RAW_INPUT"
        uid_input = trusted_scan.get("uid")
        raw_scan_timestamp = trusted_scan.get("scan_timestamp")
    elif not trusted_box:
        if requested_scan_source == "WINDOWS_RAW_INPUT":
            return jsonify({"error": "No consumed Raw Input scan is associated with this cycle"}), 403
        scan_source = requested_scan_source
        uid_input = data.get("uid")
        raw_scan_timestamp = data.get("scan_timestamp")
    uid, _ = parse_uid_input(uid_input)
    scan_error = str(data.get("scan_error", "")).strip()[:255]
    category = None
    destination = "SAFE"
    outcome = "failed"
    error_reason = scan_error or None

    if trusted_box:
        tag = RfidTag.query.filter_by(normalized_uid=uid).first()
        registered_category = normalize_rfid_category(tag.category) if is_active_rfid_tag(tag) else None
        if registered_category not in ("VIP", "STANDARD"):
            outcome = "fallback"
            destination = "SAFE"
            error_reason = scan_error or "Queued box UID is no longer a registered VIP or Standard tag"
        else:
            category = registered_category
            if registered_category != normalize_rfid_category(trusted_box.category):
                destination = "SAFE"
                error_reason = "Queued box classification changed in the RFID registry"
            elif scan_error:
                destination = "SAFE"
            else:
                destination = "RIGHT" if category == "VIP" else "LEFT"
                outcome = "success"
    elif scan_error:
        destination = "SAFE"
    elif not uid:
        destination = "SAFE"
        error_reason = "RFID read timeout" if not data.get("uid") else "Invalid RFID UID"
    else:
        tag = RfidTag.query.filter_by(normalized_uid=uid).first()
        registered_category = normalize_rfid_category(tag.category) if is_active_rfid_tag(tag) else None
        if not tag or not is_active_rfid_tag(tag):
            outcome = "fallback"
            error_reason = "Unregistered RFID UID"
        elif registered_category == "VIP":
            category = registered_category
            destination = "RIGHT"
            outcome = "success"
        elif registered_category == "STANDARD":
            category = registered_category
            destination = "LEFT"
            outcome = "success"
        else:
            destination = "SAFE"
            error_reason = "Invalid registered category"

    scan_timestamp = datetime.now(timezone.utc)
    if trusted_box and raw_scan_timestamp:
        try:
            scan_timestamp = datetime.fromisoformat(str(raw_scan_timestamp))
            if scan_timestamp.tzinfo is None:
                scan_timestamp = scan_timestamp.replace(tzinfo=timezone.utc)
            else:
                scan_timestamp = scan_timestamp.astimezone(timezone.utc)
        except (TypeError, ValueError, OverflowError):
            return jsonify({"error": "Queued box has an invalid scan timestamp"}), 400
    else:
        try:
            if raw_scan_timestamp is not None:
                scan_timestamp = datetime.fromtimestamp(float(raw_scan_timestamp), timezone.utc)
        except (TypeError, ValueError, OverflowError):
            return jsonify({"error": "scan_timestamp must be a valid Unix timestamp"}), 400

    if outcome == "success":
        if not trusted_box:
            return jsonify({
            "error": "A registry-verified virtual box is required to record a successful virtual sort"
            }), 409
        if data.get("animation_completed") is not True:
            return jsonify({
                "error": "The Three.js sorting animation has not confirmed completion"
            }), 409
        minimum_duration = int(current_app.config["SIMULATOR_MIN_SUCCESS_CYCLE_MS"])
        if cycle_time_ms < minimum_duration:
            return jsonify({
                "error": (
                    "The virtual sorting cycle ended before its required animation "
                    "duration ({} ms minimum)".format(minimum_duration)
                )
            }), 409

    event = SortingEvent(
        event_uuid=cycle_id,
        box_id=box_id,
        uid=uid or None,
        category=category,
        destination=destination,
        outcome=outcome,
        error_reason=error_reason,
        data_source="simulation",
        cycle_time_ms=cycle_time_ms,
        started_at=started_at,
        completed_at=datetime.now(timezone.utc),
        scan_timestamp=scan_timestamp,
        scan_source=scan_source,
        deployment_mode=get_deployment_mode(),
        robot_operation_type="SIMULATED",
    )
    db.session.add(event)
    if trusted_box:
        trusted_box.status = "SORTED" if outcome == "success" else "FAILED"
        trusted_box.active_uid = None if outcome == "success" else trusted_box.uid
        trusted_box.cycle_id = None
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to persist virtual sorting cycle %s", cycle_id)
        manager.abort(cycle_id)
        return jsonify({"error": "Unable to save the virtual sorting record"}), 500

    manager.finish(cycle_id)
    if session.get("simulator_active_cycle_id") == cycle_id:
        session.pop("simulator_active_cycle_id", None)
    session.pop("simulator_active_cycle_box", None)
    active_arm = session.pop("simulator_sort_scan_arm", None)
    if active_arm:
        listener = current_app_listener()
        if listener:
            listener.disarm(active_arm.get("token"))
    session.pop("simulator_consumed_raw_scan", None)
    return jsonify({**simulator_event_payload(event), "duplicate": False}), 201


@main_bp.route("/api/simulator/cycles/cancel", methods=["POST"])
@login_required
def api_simulator_cycle_cancel():
    if get_deployment_mode() not in SIMULATOR_MODES:
        return jsonify({"error": "Virtual sorting is disabled outside a simulation mode"}), 409
    data = request.get_json(silent=True) or request.form.to_dict()
    try:
        cycle_id = str(uuid.UUID(str(data.get("cycle_id", ""))))
    except (ValueError, AttributeError):
        return jsonify({"error": "A valid cycle_id is required"}), 400
    if not virtual_cycle_manager().abort(cycle_id):
        return jsonify({"error": "Virtual sorting cycle is not active"}), 409
    active_box = SimulatorBox.query.filter_by(
        user_id=current_user.id,
        cycle_id=cycle_id,
    ).first()
    if active_box:
        active_box.status = "WAITING"
        active_box.cycle_id = None
        db.session.commit()
    if session.get("simulator_active_cycle_id") == cycle_id:
        session.pop("simulator_active_cycle_id", None)
        session.pop("simulator_consumed_raw_scan", None)
        session.pop("simulator_active_cycle_box", None)
    active_arm = session.pop("simulator_sort_scan_arm", None)
    if active_arm:
        listener = current_app_listener()
        if listener:
            listener.disarm(active_arm.get("token"))
    return jsonify({"cancelled": True, "cycle_id": cycle_id})


@main_bp.route("/deployment", methods=["GET", "POST"])
@login_required
def deployment():
    if request.method == "POST":
        target = request.form.get("mode", "").upper()
        confirmed = request.form.get("confirmed") == "true"
        if not confirmed:
            flash("Deployment mode switching requires confirmation.", "danger")
        elif target not in (PC_ONLY, PC_RASPBERRY, PC_PI_SIMULATION):
            flash("Invalid deployment mode.", "danger")
        elif target != get_deployment_mode() and virtual_cycle_manager().is_active():
            flash("Finish or stop the active virtual sorting cycle before changing deployment mode.", "danger")
        elif target == PC_RASPBERRY:
            checks = check_hardware_prerequisites()
            if not checks["ready"]:
                flash(
                    "PC + Raspberry Pi mode was not activated. "
                    "Controller, RFID, Dobot, coordinates, and E-stop checks must pass.",
                    "danger",
                )
                return render_template(
                    "deployment.html",
                    deployment_mode=get_deployment_mode(),
                    hardware_checks=checks,
                )
            flash("PC + Raspberry Pi mode activated.", "success")
        elif target == PC_PI_SIMULATION:
            checks = check_pi_simulation_prerequisites()
            if not checks["ready"]:
                flash(
                    "PC + Raspberry Pi 3D simulation was not activated. "
                    "The Pi must have physical RFID connected, the scan bridge running, "
                    "and the Dobot explicitly simulated.",
                    "danger",
                )
                return render_template(
                    "deployment.html",
                    deployment_mode=get_deployment_mode(),
                    hardware_checks=None,
                    pi_simulation_checks=checks,
                )
            flash("PC + Raspberry Pi 3D simulation activated. No physical Dobot motion is enabled.", "success")
        else:
            flash("PC-only mode activated.", "success")

        set_deployment_mode(target)
        if target in (PC_RASPBERRY, PC_PI_SIMULATION):
            listener = current_app_listener()
            if listener:
                listener.stop()
            monitor = current_app_pi_status_monitor()
            if monitor:
                monitor.start()
        else:
            listener = current_app_listener()
            if listener:
                listener.start()
            monitor = current_app_pi_status_monitor()
            if monitor:
                monitor.stop()
        return redirect(url_for("main.deployment"))

    hardware_checks = None
    pi_simulation_checks = None
    if get_deployment_mode() == PC_RASPBERRY:
        hardware_checks = check_hardware_prerequisites()
    elif get_deployment_mode() == PC_PI_SIMULATION:
        pi_simulation_checks = check_pi_simulation_prerequisites()
    return render_template(
        "deployment.html",
        deployment_mode=get_deployment_mode(),
        hardware_checks=hardware_checks,
        pi_simulation_checks=pi_simulation_checks,
    )


def current_app_listener():
    from flask import current_app
    return current_app.extensions.get("rfid_listener")


def ensure_raw_input_listener_started(listener):
    if not listener or current_app.testing or get_deployment_mode() != PC_ONLY:
        return
    status = listener.status()
    if not status.get("running") and not status.get("manually_stopped"):
        listener.start()


def current_app_pi_status_monitor():
    return current_app.extensions.get("pi_status_monitor")


@main_bp.route("/api/deployment/status")
@login_required
def api_deployment_status():
    mode = get_deployment_mode()
    if mode == PC_RASPBERRY:
        hardware_checks = check_hardware_prerequisites()
    elif mode == PC_PI_SIMULATION:
        hardware_checks = check_pi_simulation_prerequisites()
    else:
        listener = current_app_listener()
        ensure_raw_input_listener_started(listener)
        rfid_status = listener.status() if listener else {"connected": False}
        hardware_checks = {
            "ready": bool(rfid_status.get("connected")),
            "reader_present": bool(rfid_status.get("windows_present")),
            "rfid": rfid_status,
        }
    return jsonify({
        "deployment_mode": mode,
        "hardware_checks": hardware_checks,
    })


@main_bp.route("/api/deployment/switch", methods=["POST"])
@login_required
def api_deployment_switch():
    data = request.get_json(silent=True) or {}
    target = str(data.get("mode", "")).upper()
    confirmed = data.get("confirmed") is True
    if not confirmed:
        return jsonify({"error": "Explicit confirmation is required"}), 400
    if target not in (PC_ONLY, PC_RASPBERRY, PC_PI_SIMULATION):
        return jsonify({"error": "Unsupported deployment mode"}), 400
    if target != get_deployment_mode() and virtual_cycle_manager().is_active():
        return jsonify({
            "error": "Finish or stop the active virtual sorting cycle before changing deployment mode"
        }), 409
    if target == PC_RASPBERRY:
        checks = check_hardware_prerequisites()
        if not checks["ready"]:
            return jsonify({
                "error": "Hardware prerequisites not ready",
                "checks": checks,
            }), 409
    elif target == PC_PI_SIMULATION:
        checks = check_pi_simulation_prerequisites()
        if not checks["ready"]:
            return jsonify({
                "error": "Raspberry Pi simulation prerequisites not ready",
                "checks": checks,
            }), 409

    if target in (PC_RASPBERRY, PC_PI_SIMULATION):
        listener = current_app_listener()
        if listener:
            listener.stop()
        monitor = current_app_pi_status_monitor()
        if monitor:
            monitor.start()
    else:
        listener = current_app_listener()
        if listener:
            listener.start()
        monitor = current_app_pi_status_monitor()
        if monitor:
            monitor.stop()
    set_deployment_mode(target)
    return jsonify({
        "deployment_mode": target,
        "activated": True,
    })


@main_bp.route("/tags")
@login_required
def tags():
    items = RfidTag.query.order_by(RfidTag.category, RfidTag.uid).all()
    return render_template("tags.html", tags=items)


@main_bp.route("/tags/add", methods=["POST"])
@login_required
def add_tag():
    uid_input = request.form.get("uid", "")
    uid, detected_format = parse_uid_input(uid_input)
    category = request.form.get("category", "").upper()
    label = request.form.get("label", "").strip()
    if not uid:
        flash("RFID UID is required.", "danger")
    elif len(uid) not in (8, 14):
        flash("UID must contain 4-byte (8 hex characters) or 7-byte (14 hex characters) data.", "danger")
    elif category not in ("VIP", "STANDARD"):
        flash("Category must be VIP or Standard.", "danger")
    elif RfidTag.query.filter_by(normalized_uid=uid).first():
        flash("This RFID UID is already registered.", "danger")
    else:
        db.session.add(RfidTag(uid=uid, normalized_uid=uid, category=category, label=label))
        db.session.commit()
        sync_result = RaspberryClient().sync_tags()
        if sync_result["connected"]:
            flash("RFID tag registered as {} UID {} and synchronized.".format(detected_format, uid), "success")
        else:
            flash("RFID tag registered locally as {} UID {}; Raspberry Pi synchronization is pending.".format(detected_format, uid), "warning")
    return redirect(url_for("main.tags"))


@main_bp.route("/tags/<int:tag_id>/toggle", methods=["POST"])
@login_required
def toggle_tag(tag_id):
    tag = db.session.get(RfidTag, tag_id)
    if tag:
        tag.status = "inactive" if tag.status == "active" else "active"
        db.session.commit()
        RaspberryClient().sync_tags()
    return redirect(url_for("main.tags"))


@main_bp.route("/tags/<int:tag_id>/delete", methods=["POST"])
@login_required
def delete_tag(tag_id):
    tag = db.session.get(RfidTag, tag_id)
    if tag:
        db.session.delete(tag)
        db.session.commit()
        RaspberryClient().sync_tags()
        flash("RFID tag deleted.", "success")
    return redirect(url_for("main.tags"))


@main_bp.route("/history")
@login_required
def history():
    page = request.args.get("page", 1, type=int)
    source = request.args.get("source", "")
    outcome = request.args.get("outcome", "")

    query = SortingEvent.query
    if source:
        query = query.filter_by(data_source=source)
    if outcome:
        query = query.filter_by(outcome=outcome)

    pagination = query.order_by(SortingEvent.created_at.desc()).paginate(
        page=page, per_page=20, error_out=False
    )
    return render_template("history.html", pagination=pagination, source=source, outcome=outcome)


@main_bp.route("/analytics")
@login_required
def analytics():
    summary = get_research_summary()
    physical = get_physical_research_metrics()
    category_rows = db.session.query(
        SortingEvent.category,
        func.count(SortingEvent.id),
    ).filter(SortingEvent.outcome == "success").group_by(SortingEvent.category).all()
    return render_template(
        "analytics.html",
        summary=summary,
        physical=physical,
        category_rows=category_rows,
    )


@main_bp.route("/simulation", methods=["GET", "POST"])
@login_required
def simulation():
    if request.method == "POST":
        scenario = request.form.get("scenario", "registered")
        cycle_time = request.form.get("cycle_time", type=int)
        if scenario == "vip":
            uid = "04A1B2C3"
        elif scenario == "standard":
            uid = "04D4E5F6"
        elif scenario == "unregistered":
            uid = "DEADBEEF"
        elif scenario == "failed":
            uid = None
        else:
            uid = request.form.get("uid", "").strip()
        event = create_simulation_event(uid, cycle_time)
        flash(
            "Simulation event created: {}".format(event.error_reason or event.destination),
            "info",
        )
        return redirect(url_for("main.simulation"))

    events = SortingEvent.query.filter_by(data_source="simulation").order_by(
        SortingEvent.created_at.desc()
    ).limit(20).all()
    return render_template("simulation.html", events=events)


@main_bp.route("/status")
@login_required
def status():
    statuses = SystemStatus.query.order_by(SystemStatus.component).all()
    return render_template("status.html", statuses=statuses)


@main_bp.route("/api/rfid/status")
@login_required
def api_rfid_status():
    listener = current_app_listener()
    ensure_raw_input_listener_started(listener)
    if not listener:
        return jsonify({
            "connected": False,
            "running": False,
            "error": "RFID listener is not initialized",
        })
    return jsonify(listener.status())


@main_bp.route("/api/rfid/start", methods=["POST"])
@login_required
def api_rfid_start():
    if get_deployment_mode() != PC_ONLY:
        return jsonify({
            "error": "Windows RFID listener is available only in PC-only mode"
        }), 409
    listener = current_app_listener()
    if not listener:
        return jsonify({"error": "RFID listener is not initialized"}), 503
    started = listener.start(force=True)
    status = listener.status()
    if not started:
        return jsonify(status), 503
    if not status.get("connected"):
        return jsonify(status), 409
    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc).timestamp() + 1800
    if not listener.arm(token, "DASHBOARD", expires_at):
        return jsonify({
            **listener.status(),
            "error": "Unable to arm foreground Raw Input capture",
        }), 409
    session["rfid_dashboard_arm"] = {
        "token": token,
        "expires_at": expires_at,
    }
    return jsonify(listener.status())


@main_bp.route("/api/rfid/stop", methods=["POST"])
@login_required
def api_rfid_stop():
    listener = current_app_listener()
    if listener:
        listener.stop()
        session.pop("rfid_dashboard_arm", None)
        session.pop("simulator_box_scan_arm", None)
        session.pop("simulator_sort_scan_arm", None)
        return jsonify(listener.status())
    return jsonify({"state": "STOPPED", "running": False, "connected": False})


@main_bp.route("/api/rfid/latest")
@login_required
def api_rfid_latest():
    listener = current_app_listener()
    if not listener:
        return jsonify({"uid": None})
    return jsonify({
        "uid": listener.latest_uid,
        "scan_timestamp": listener.latest_scan_at,
    })


@main_bp.route("/api/pi/status/stream")
@login_required
def api_pi_status_stream():
    monitor = current_app_pi_status_monitor()
    if not monitor:
        return Response(
            "event: status_error\ndata: {\"error\":\"Pi status monitor unavailable\"}\n\n",
            mimetype="text/event-stream",
        )
    subscriber = monitor.subscribe()

    def status_stream():
        try:
            yield "retry: 2000\n\n"
            while True:
                try:
                    payload = subscriber.get(timeout=15)
                    yield "event: pi_status\ndata: {}\n\n".format(
                        json.dumps(payload)
                    )
                except queue.Empty:
                    yield ": keepalive\n\n"
        finally:
            monitor.unsubscribe(subscriber)

    return Response(
        stream_with_context(status_stream()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@main_bp.route("/api/rfid/stream")
@login_required
def api_rfid_stream():
    if get_deployment_mode() != PC_ONLY:
        return jsonify({"error": "Laptop RFID stream is disabled outside PC-only mode"}), 409
    listener = current_app_listener()
    ensure_raw_input_listener_started(listener)
    if not listener:
        return Response(
            "event: rfid_error\ndata: {\"error\":\"RFID listener unavailable\"}\n\n",
            mimetype="text/event-stream",
        )

    subscriber = listener.subscribe()

    def event_stream():
        try:
            yield "retry: 1000\n\n"
            while True:
                try:
                    payload = subscriber.get(timeout=15)
                    yield "event: rfid_uid\ndata: {}\n\n".format(
                        json.dumps(payload)
                    )
                except queue.Empty:
                    yield ": keepalive\n\n"
        finally:
            listener.unsubscribe(subscriber)

    return Response(
        stream_with_context(event_stream()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@main_bp.route("/api/pc-only/cycle", methods=["POST"])
@login_required
def api_pc_only_cycle():
    if get_deployment_mode() != PC_ONLY:
        return jsonify({
            "error": "PC-only cycle is disabled outside PC-only mode"
        }), 409
    return jsonify({
        "error": (
            "Backend-only PC sorting is disabled because it cannot animate the "
            "Three.js robot. Start sorting from the 3D simulator instead."
        )
    }), 409


@main_bp.route("/api/status")
@login_required
def api_status():
    client = RaspberryClient()
    result = client.get_status()
    now = datetime.now(timezone.utc)
    status_values = {
        "raspberry_pi": (
            "online" if result["connected"] else "offline",
            result.get("status", {}).get("mode") if result["connected"] else result.get("message"),
        ),
    }
    if result["connected"]:
        pi_status = result["status"]
        rfid = pi_status.get("rfid", {})
        dobot = pi_status.get("dobot", {})
        status_values["rfid_reader"] = (
            "online" if rfid.get("connected") else "offline",
            rfid.get("error") or rfid.get("protocol"),
        )
        status_values["dobot"] = (
            "online" if dobot.get("connected") else "offline",
            dobot.get("error") or dobot.get("mode"),
        )
    else:
        status_values["rfid_reader"] = ("offline", "Raspberry Pi unavailable")
        status_values["dobot"] = ("offline", "Raspberry Pi unavailable")

    for component, (status_value, message) in status_values.items():
        status_row = SystemStatus.query.filter_by(component=component).first()
        if not status_row:
            status_row = SystemStatus(component=component)
            db.session.add(status_row)
        status_row.status = status_value
        status_row.message = message
        status_row.checked_at = now
    db.session.commit()
    return jsonify(result)


@main_bp.route("/api/cycle/start", methods=["POST"])
@login_required
def api_start_cycle():
    if get_deployment_mode() != PC_RASPBERRY:
        return jsonify({
            "error": "Raspberry Pi cycle commands are disabled in PC-only mode"
        }), 409
    data = request.get_json(silent=True) or {}
    result = RaspberryClient().start_cycle(
        uid=data.get("uid"),
        cycle_time_ms=data.get("cycle_time_ms"),
    )
    return jsonify(result), (201 if result["connected"] else 503)


@main_bp.route("/api/tags/sync", methods=["POST"])
@login_required
def api_sync_tags():
    result = RaspberryClient().sync_tags()
    return jsonify(result), (200 if result["connected"] else 503)


@main_bp.route("/api/coordinates")
@login_required
def api_coordinates():
    return jsonify(RaspberryClient().get_coordinates())


@main_bp.route("/api/emergency-stop", methods=["POST"])
@login_required
def api_emergency_stop():
    result = RaspberryClient().emergency_stop()
    if result["connected"]:
        flash("Emergency stop sent to the Raspberry Pi.", "danger")
        return jsonify(result), 200
    flash("Emergency stop could not reach the Raspberry Pi.", "danger")
    return jsonify(result), 503


@main_bp.route("/api/coordinates/save", methods=["POST"])
@login_required
def api_save_coordinate():
    data = request.get_json(silent=True) or request.form
    result = RaspberryClient().save_coordinate(
        position=data.get("position"),
        x=data.get("x"),
        y=data.get("y"),
        z=data.get("z"),
        r=data.get("r"),
        verified=str(data.get("verified", "false")).lower() in ("true", "1", "on"),
    )
    if result["connected"]:
        return jsonify(result), 200
    return jsonify(result), 503


@main_bp.route("/api/coordinates/test", methods=["POST"])
@login_required
def api_test_coordinate():
    data = request.get_json(silent=True) or request.form
    result = RaspberryClient().test_coordinate(data.get("position"))
    status_code = 200 if result["connected"] else 503
    return jsonify(result), status_code


@main_bp.route("/api/coordinates/confirm", methods=["POST"])
@login_required
def api_confirm_physical_test():
    result = RaspberryClient().confirm_physical_test()
    status_code = 200 if result["connected"] else 503
    return jsonify(result), status_code


@main_bp.route("/api/manual/jog", methods=["POST"])
@login_required
def api_manual_jog():
    data = request.get_json(silent=True) or request.form
    result = RaspberryClient().manual_jog(
        x=data.get("x"),
        y=data.get("y"),
        z=data.get("z"),
        r=data.get("r"),
    )
    status_code = 200 if result["connected"] else 503
    return jsonify(result), status_code


@main_bp.route("/research/trials", methods=["GET", "POST"])
@login_required
def research_trials():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        planned = request.form.get("planned_trials", type=int) or 0
        data_source = "physical"
        notes = request.form.get("notes", "").strip()
        if not name:
            flash("Trial session name is required.", "danger")
        elif planned < 1:
            flash("Planned trials must be at least one.", "danger")
        else:
            session = TrialSession(
                name=name,
                status="active",
                data_source=data_source,
                planned_trials=planned,
                notes=notes,
                started_at=datetime.now(timezone.utc),
            )
            db.session.add(session)
            db.session.commit()
            flash("Physical trial session started.", "success")

    sessions = TrialSession.query.order_by(TrialSession.created_at.desc()).all()
    physical = get_physical_research_metrics()
    return render_template(
        "research_trials.html",
        sessions=sessions,
        physical=physical,
    )


@main_bp.route("/research/trials/<int:session_id>/complete", methods=["POST"])
@login_required
def complete_research_trial(session_id):
    session = db.session.get(TrialSession, session_id)
    if session:
        session.status = "completed"
        session.completed_at = datetime.now(timezone.utc)
        db.session.commit()
        flash("Trial session completed.", "success")
    return redirect(url_for("main.research_trials"))


@main_bp.route("/research/export/physical.csv")
@login_required
def export_physical_csv():
    return Response(
        csv_export(),
        mimetype="text/csv",
        headers={
            "Content-Disposition":
            "attachment; filename=physical-research-events.csv"
        },
    )


@main_bp.route("/research/export/summary.csv")
@login_required
def export_research_summary():
    return Response(
        summary_csv(),
        mimetype="text/csv",
        headers={
            "Content-Disposition":
            "attachment; filename=physical-research-summary.csv"
        },
    )


@main_bp.route("/research/charts", methods=["POST"])
@login_required
def generate_research_charts():
    if get_physical_research_metrics()["trial_count"] == 0:
        flash("No physical trials are available for chart generation.", "danger")
        return redirect(url_for("main.research_trials"))
    paths = create_charts()
    flash(
        "Physical charts generated: {}, {}".format(
            paths["outcomes"].name,
            paths["cycle_times"].name,
        ),
        "success",
    )
    return redirect(url_for("main.research_trials"))


@main_bp.route("/api/tags/export", methods=["GET"])
@csrf.exempt
def api_export_tags():
    if not authorized_ingest():
        return jsonify({"error": "Unauthorized"}), 401
    tags = {}
    for tag in RfidTag.query.all():
        tags[tag.normalized_uid] = {
            "category": tag.category,
            "active": tag.status == "active",
        }
    return jsonify({"tags": tags})


def authorized_ingest():
    expected = current_app_configured_token()
    if not expected:
        return True
    return request.headers.get("Authorization") == "Bearer {}".format(expected)


def current_app_configured_token():
    from flask import current_app
    return current_app.config["PC_INGEST_TOKEN"]


@main_bp.route("/api/events/physical", methods=["POST"])
@csrf.exempt
def api_ingest_physical_event():
    if not authorized_ingest():
        return jsonify({"error": "Unauthorized"}), 401

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "JSON event payload required"}), 400

    event_uuid = str(data.get("event_uuid", "")).strip()
    if not event_uuid:
        return jsonify({"error": "event_uuid is required"}), 400

    existing = SortingEvent.query.filter_by(event_uuid=event_uuid).first()
    if existing:
        return jsonify({"accepted": True, "duplicate": True, "event_uuid": event_uuid}), 200

    outcome = str(data.get("outcome", "")).lower()
    if outcome not in ("success", "fallback", "failed"):
        return jsonify({"error": "Invalid outcome"}), 400

    uid = normalize_uid(data.get("uid")) if data.get("uid") else None
    category = str(data.get("category")).upper() if data.get("category") else None
    destination = str(data.get("destination")).upper() if data.get("destination") else None
    data_source = str(data.get("data_source", "physical")).lower()
    if data_source not in ("simulation", "physical"):
        return jsonify({"error": "Invalid data_source"}), 400

    cycle_time = data.get("cycle_time_ms")
    try:
        cycle_time = int(cycle_time) if cycle_time is not None else None
    except (TypeError, ValueError):
        cycle_time = None

    def parse_datetime(value):
        if not value:
            return None
        try:
            return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None

    event = SortingEvent(
        event_uuid=event_uuid,
        box_id=str(data.get("box_id", "")).strip()[:50] or None,
        uid=uid,
        category=category,
        destination=destination,
        outcome=outcome,
        error_reason=str(data.get("error_reason")) if data.get("error_reason") else None,
        data_source=data_source,
        scan_source="RASPBERRY_PI" if data_source == "physical" else "SIMULATED_UID_ENTRY",
        cycle_time_ms=cycle_time,
        scan_timestamp=parse_datetime(data.get("scan_timestamp")) or parse_datetime(data.get("started_at")) or datetime.now(timezone.utc),
        deployment_mode=str(data.get("deployment_mode", PC_RASPBERRY)).upper(),
        robot_operation_type="PHYSICAL" if data_source == "physical" else "SIMULATED",
        started_at=parse_datetime(data.get("started_at")) or datetime.now(timezone.utc),
        completed_at=parse_datetime(data.get("completed_at")),
    )
    db.session.add(event)
    db.session.commit()
    return jsonify({"accepted": True, "duplicate": False, "event_uuid": event_uuid}), 201


@main_bp.route("/api/events/simulate", methods=["POST"])
@login_required
def api_simulate():
    data = request.get_json(silent=True) or {}
    event = create_simulation_event(data.get("uid"), data.get("cycle_time_ms"))
    return jsonify({
        "event_uuid": event.event_uuid,
        "uid": event.uid,
        "category": event.category,
        "destination": event.destination,
        "outcome": event.outcome,
        "error_reason": event.error_reason,
        "data_source": event.data_source,
        "deployment_mode": event.deployment_mode,
        "robot_operation_type": event.robot_operation_type,
        "scan_source": event.scan_source,
        "scan_timestamp": event.scan_timestamp.isoformat() if event.scan_timestamp else None,
    }), 201


@main_bp.route("/export/csv")
@login_required
def export_csv():
    events = SortingEvent.query.order_by(SortingEvent.created_at.desc()).all()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "event_uuid", "uid", "category", "destination", "outcome",
        "error_reason", "data_source", "cycle_time_ms",
        "started_at", "completed_at", "created_at", "scan_source",
        "scan_timestamp", "deployment_mode", "robot_operation_type", "box_id",
    ])
    for event in events:
        writer.writerow([
            event.event_uuid, event.uid or "", event.category or "",
            event.destination or "", event.outcome, event.error_reason or "",
            event.data_source, event.cycle_time_ms or "",
            event.started_at.isoformat() if event.started_at else "",
            event.completed_at.isoformat() if event.completed_at else "",
            event.created_at.isoformat() if event.created_at else "",
            event.scan_source or "",
            event.scan_timestamp.isoformat() if event.scan_timestamp else "",
            event.deployment_mode or "",
            event.robot_operation_type or "",
            event.box_id or "",
        ])
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=sorting-events.csv"},
    )


@main_bp.route("/backup", methods=["POST"])
@login_required
def backup():
    path = create_backup()
    flash("Database backup created: {}".format(path.name), "success")
    return redirect(url_for("main.status"))
