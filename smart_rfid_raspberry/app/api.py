from flask import Blueprint, current_app, jsonify, request

api_bp = Blueprint("api", __name__)


def authorized():
    expected = current_app.config["API_TOKEN"]
    if not expected:
        return True
    header = request.headers.get("Authorization", "")
    return header == "Bearer {}".format(expected)


def controller():
    return current_app.extensions["controller"]


@api_bp.before_request
def require_token():
    if request.endpoint and request.path.startswith("/api/") and not authorized():
        return jsonify({"error": "Unauthorized"}), 401


@api_bp.route("/api/status", methods=["GET"])
def status():
    return jsonify(controller().status())


@api_bp.route("/api/cycle", methods=["POST"])
def cycle():
    if controller().scan_bridge_enabled:
        return jsonify({
            "error": "Pi sorting cycles are disabled in laptop 3D simulation mode"
        }), 409
    data = request.get_json(silent=True) or {}
    if controller().mode == "physical" and "uid" in data:
        return jsonify({
            "error": "Physical UID override is disabled"
        }), 400
    try:
        event = controller().run_cycle(
            uid_override=data.get("uid"),
            cycle_time_ms=data.get("cycle_time_ms"),
        )
        return jsonify(event), 201
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 409


@api_bp.route("/api/emergency-stop", methods=["POST"])
def emergency_stop():
    controller().emergency_stop()
    return jsonify({"emergency_stop": True})


@api_bp.route("/api/safety/reset", methods=["POST"])
def reset_safety():
    data = request.get_json(silent=True) or {}
    if data.get("physical_estop_released") is not True:
        return jsonify({
            "error": "Physical E-stop release and workspace inspection are required"
        }), 400
    try:
        controller().safety.reset(physical_estop_released=True)
        controller().automatic_sorting_enabled = False
        controller().first_physical_test_confirmed = False
        return jsonify({
            "reset": True,
            "automatic_sorting_enabled": False,
            "operator_action_required": "Operator must issue a new START command",
        })
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 409


@api_bp.route("/api/coordinates", methods=["GET"])
def coordinates():
    manager = controller().coordinates
    missing = manager.missing()
    if controller().mode == "physical":
        return jsonify({
            "configured": not missing,
            "coordinates": manager.positions,
            "missing": missing,
            "automatic_sorting_enabled": controller().automatic_sorting_enabled,
            "message": (
                "All required positions must be calibrated and verified."
                if missing
                else "Coordinates complete; operator confirmation still required."
            ),
        })
    return jsonify({
        "configured": True,
        "coordinates": {
            "READY": "simulated",
            "PICKUP": "simulated",
            "SCAN": "simulated",
            "LEFT": "simulated",
            "RIGHT": "simulated",
            "SAFE": "simulated",
        },
        "message": "Named simulated positions only.",
    })


@api_bp.route("/api/coordinates", methods=["POST"])
def save_coordinates():
    data = request.get_json(silent=True) or {}
    name = str(data.get("position", "")).upper()
    try:
        position = controller().coordinates.set_position(
            name=name,
            x=data.get("x"),
            y=data.get("y"),
            z=data.get("z"),
            r=data.get("r"),
            verified=bool(data.get("verified", False)),
        )
        return jsonify({
            "saved": True,
            "position": name,
            "coordinates": position,
            "missing": controller().coordinates.missing(),
        })
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/api/coordinates/test", methods=["POST"])
def test_coordinate():
    data = request.get_json(silent=True) or {}
    name = str(data.get("position", "")).upper()
    if controller().mode != "physical":
        return jsonify({
            "error": "Coordinate testing is available only in physical mode"
        }), 409
    if not controller().first_physical_test_confirmed:
        return jsonify({
            "error": "Operator confirmation is required before the first physical test"
        }), 409
    try:
        position = controller().coordinates.validate(name)
        controller().dobot.move_to(name)
        return jsonify({"tested": True, "position": name, "coordinates": position})
    except (ValueError, RuntimeError) as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/api/manual/jog", methods=["POST"])
def manual_jog():
    data = request.get_json(silent=True) or {}
    if controller().mode != "physical":
        return jsonify({"error": "Manual jog is disabled in simulation mode"}), 409
    if controller().safety.emergency_stopped:
        return jsonify({"error": "Emergency stop is active"}), 409
    if not controller().first_physical_test_confirmed:
        return jsonify({"error": "Operator confirmation is required before manual jog"}), 409
    try:
        controller().dobot.move_absolute(
            data.get("x"),
            data.get("y"),
            data.get("z"),
            data.get("r"),
        )
        return jsonify({
            "jog": True,
            "target": {
                "x": float(data.get("x")),
                "y": float(data.get("y")),
                "z": float(data.get("z")),
                "r": float(data.get("r")),
            },
        })
    except (ValueError, RuntimeError) as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/api/coordinates/confirm", methods=["POST"])
def confirm_physical_test():
    data = request.get_json(silent=True) or {}
    if data.get("operator_confirmed") is not True:
        return jsonify({"error": "Explicit operator confirmation required"}), 400
    if controller().coordinates.missing():
        return jsonify({
            "error": "Automatic sorting remains disabled: coordinates are incomplete",
            "missing": controller().coordinates.missing(),
        }), 400
    if controller().safety.emergency_stopped:
        return jsonify({"error": "Release and reset the physical emergency stop first"}), 409
    controller().first_physical_test_confirmed = True
    controller().automatic_sorting_enabled = True
    if hasattr(controller().dobot, "motion_enabled"):
        controller().dobot.motion_enabled = True
    return jsonify({
        "operator_confirmed": True,
        "automatic_sorting_enabled": True,
    })


@api_bp.route("/api/tags", methods=["POST"])
def update_tags():
    data = request.get_json(silent=True) or {}
    registry = data.get("tags")
    if not isinstance(registry, dict):
        return jsonify({"error": "tags must be a UID-keyed object"}), 400
    controller().save_tag_registry(registry)
    return jsonify({"saved": len(registry)})


@api_bp.route("/api/events/sync", methods=["POST"])
def sync_events():
    return jsonify(controller().sync_pending_events())


@api_bp.route("/api/tags/sync", methods=["POST"])
def sync_tags():
    return jsonify(controller().sync_tags_from_pc())


@api_bp.route("/api/events", methods=["GET"])
def events():
    pending = controller().event_queue.pending(limit=100)
    return jsonify({
        "events": [event for _, event in pending],
        "counts": controller().event_queue.counts(),
    })
