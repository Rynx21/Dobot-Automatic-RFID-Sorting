from datetime import datetime, timezone

from flask import current_app
import requests

from . import db
from .models import Configuration


PC_ONLY = "PC_ONLY"
PC_RASPBERRY = "PC_RASPBERRY"
VALID_MODES = (PC_ONLY, PC_RASPBERRY)


def get_deployment_mode():
    row = Configuration.query.filter_by(key="deployment_mode").first()
    if not row:
        return PC_ONLY
    return row.value if row.value in VALID_MODES else PC_ONLY


def set_deployment_mode(mode):
    if mode not in VALID_MODES:
        raise ValueError("Unsupported deployment mode")
    row = Configuration.query.filter_by(key="deployment_mode").first()
    if not row:
        row = Configuration(key="deployment_mode", value=mode)
        db.session.add(row)
    else:
        row.value = mode
        row.updated_at = datetime.now(timezone.utc)
    db.session.commit()
    return mode


def check_hardware_prerequisites():
    base_url = current_app.config["RASPBERRY_PI_URL"].rstrip("/")
    headers = {}
    if current_app.config["API_TOKEN"]:
        headers["Authorization"] = "Bearer {}".format(current_app.config["API_TOKEN"])
    try:
        response = requests.get(
            "{}/api/status".format(base_url),
            headers=headers,
            timeout=current_app.config["NETWORK_TIMEOUT"],
        )
        response.raise_for_status()
        status = response.json()
        rfid = status.get("rfid", {})
        dobot = status.get("dobot", {})
        connected = bool(status.get("connected"))
        coordinates = status.get("missing_coordinates", [])
        estop = bool(status.get("emergency_stopped"))
        checks = {
            "controller_connected": connected,
            "rfid_connected": bool(rfid.get("connected")),
            "dobot_connected": bool(dobot.get("connected")),
            "coordinates_calibrated": not coordinates,
            "emergency_stop_reset": not estop,
            "status": status,
        }
        checks["ready"] = all((
            checks["controller_connected"],
            checks["rfid_connected"],
            checks["dobot_connected"],
            checks["coordinates_calibrated"],
            checks["emergency_stop_reset"],
        ))
        return checks
    except requests.RequestException as exc:
        return {
            "ready": False,
            "controller_connected": False,
            "rfid_connected": False,
            "dobot_connected": False,
            "coordinates_calibrated": False,
            "emergency_stop_reset": False,
            "error": "Raspberry Pi unavailable: {}".format(type(exc).__name__),
        }
