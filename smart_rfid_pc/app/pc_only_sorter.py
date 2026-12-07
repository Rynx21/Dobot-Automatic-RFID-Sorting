import time
import uuid
from datetime import datetime, timezone

from . import db
from .models import RfidTag, SortingEvent
from .database import parse_uid_input


class PcOnlySorter:
    def __init__(self, rfid_listener=None):
        self.rfid_listener = rfid_listener
        self.last_result = None

    def run_cycle(self, uid=None, cycle_time_ms=None, scan_source="SIMULATED_UID_ENTRY"):
        started = time.monotonic()
        scan_timestamp = datetime.now(timezone.utc)

        uid_normalized = None
        category = None
        destination = None
        outcome = "failed"
        error_reason = None

        if uid is not None:
            uid_normalized, _ = parse_uid_input(uid)
        else:
            uid_normalized = getattr(self.rfid_listener, "latest_uid", None)

        if not uid_normalized:
            destination = "SAFE"
            outcome = "failed"
            error_reason = "RFID read timeout"
        else:
            tag = RfidTag.query.filter_by(
                normalized_uid=uid_normalized,
                status="active",
            ).first()
            if not tag:
                destination = "SAFE"
                outcome = "fallback"
                error_reason = "Unregistered RFID UID"
            else:
                category = tag.category
                if category == "VIP":
                    destination = "RIGHT"
                elif category == "STANDARD":
                    destination = "LEFT"
                else:
                    destination = "SAFE"
                    outcome = "fallback"
                    error_reason = "Invalid registered category"
                    category = None

        if outcome != "fallback" and category is not None:
            sequence = (
                "SIMULATED:PICKUP",
                "SIMULATED:MOVE_SCAN",
                "SIMULATED:SCAN",
                "SIMULATED:MOVE_{}".format(destination),
                "SIMULATED:RELEASE",
                "SIMULATED:MOVE_READY",
            )
            outcome = "success"
        elif outcome == "fallback":
            sequence = (
                "SIMULATED:MOVE_SAFE",
                "SIMULATED:RELEASE",
                "SIMULATED:MOVE_READY",
            )
        else:
            sequence = (
                "SIMULATED:MOVE_SAFE",
                "SIMULATED:MOVE_READY",
            )

        elapsed_ms = int((time.monotonic() - started) * 1000)
        if cycle_time_ms is not None:
            elapsed_ms = int(cycle_time_ms)

        event = SortingEvent(
            event_uuid=str(uuid.uuid4()),
            uid=uid_normalized,
            category=category,
            destination=destination,
            outcome=outcome,
            error_reason=error_reason,
            data_source="simulation",
            scan_source=scan_source,
            cycle_time_ms=elapsed_ms,
            scan_timestamp=scan_timestamp,
            deployment_mode="PC_ONLY",
            robot_operation_type="SIMULATED",
            completed_at=datetime.now(timezone.utc),
        )
        db.session.add(event)
        db.session.commit()

        result = {
            "event_uuid": event.event_uuid,
            "uid": event.uid,
            "category": event.category,
            "destination": event.destination,
            "outcome": event.outcome,
            "error_reason": event.error_reason,
            "deployment_mode": "PC_ONLY",
            "robot_operation_type": "SIMULATED",
            "data_source": "simulation",
            "scan_timestamp": scan_timestamp.isoformat(),
            "cycle_time_ms": elapsed_ms,
            "sequence": list(sequence),
        }
        self.last_result = result
        return result
