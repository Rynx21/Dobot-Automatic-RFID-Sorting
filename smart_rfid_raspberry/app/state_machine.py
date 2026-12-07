import time
import uuid
from datetime import datetime, timezone


def utc_now():
    return datetime.now(timezone.utc).isoformat()


class SortingStateMachine:
    def __init__(self, rfid_reader, dobot, event_queue, safety, tag_registry=None):
        self.rfid_reader = rfid_reader
        self.dobot = dobot
        self.event_queue = event_queue
        self.safety = safety
        self.tag_registry = tag_registry or {}

    def set_tag_registry(self, registry):
        self.tag_registry = registry

    def run_cycle(self, uid_override=None, cycle_time_ms=None):
        started = time.monotonic()
        started_at = utc_now()
        event_uuid = str(uuid.uuid4())
        self.safety.start_cycle()

        uid = None
        category = None
        destination = None
        outcome = "failed"
        error_reason = None

        try:
            if uid_override is not None:
                uid = str(uid_override).upper()
                uid = "".join(ch for ch in uid if ch in "0123456789ABCDEF")
            else:
                uid = self.rfid_reader.read_uid(timeout_seconds=2)

            if not uid:
                error_reason = "RFID read failed"
            else:
                tag = self.tag_registry.get(uid)
                if not tag or not tag.get("active", True):
                    outcome = "fallback"
                    destination = "SAFE"
                    error_reason = "Unregistered RFID UID"
                    self.dobot.move_to("SAFE")
                    self.dobot.suction(False)
                    self.dobot.move_to("READY")
                else:
                    category = str(tag["category"]).upper()
                    if category == "VIP":
                        destination = "RIGHT"
                    elif category == "STANDARD":
                        destination = "LEFT"
                    else:
                        outcome = "fallback"
                        destination = "SAFE"
                        error_reason = "Invalid registered category"
                        category = None

                    if outcome != "fallback":
                        self.dobot.move_to("PICKUP")
                        self.dobot.suction(True)
                        self.dobot.move_to("SCAN")
                        self.dobot.move_to(destination)
                        self.dobot.suction(False)
                        self.dobot.move_to("READY")
                        outcome = "success"
        except TimeoutError:
            outcome = "failed"
            destination = "SAFE"
            error_reason = "RFID read timeout"
            try:
                self.dobot.move_to("SAFE")
                self.dobot.suction(False)
                self.dobot.move_to("READY")
            except Exception:
                pass
        except (RuntimeError, ValueError) as exc:
            outcome = "failed"
            destination = "SAFE"
            error_reason = str(exc)
            try:
                self.dobot.move_to("SAFE")
                self.dobot.suction(False)
                self.dobot.move_to("READY")
            except Exception:
                pass
        finally:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            if cycle_time_ms is not None:
                elapsed_ms = int(cycle_time_ms)

            event = {
                "event_uuid": event_uuid,
                "uid": uid,
                "category": category,
                "destination": destination,
                "outcome": outcome,
                "error_reason": error_reason,
                "data_source": "simulation" if getattr(self.dobot, "position", None) is not None and hasattr(self.dobot, "position") and self.dobot.status().get("mode") == "simulation" else "physical",
                "cycle_time_ms": elapsed_ms,
                "started_at": started_at,
                "completed_at": utc_now(),
                "created_at": utc_now(),
            }
            self.event_queue.enqueue(event)
            self.safety.end_cycle()

        return event
