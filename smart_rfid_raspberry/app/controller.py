import json
import threading
from pathlib import Path

import requests

from drivers.detected_rfid import DetectedRfidReader
from drivers.hid_rfid import HidKeyboardRfidReader
from drivers.dobot_controller import DobotController
from drivers.simulated_dobot import SimulatedDobot
from drivers.simulated_rfid import SimulatedRfidReader
from .event_queue import EventQueue
from .coordinates import CoordinateManager
from .safety import SafetyManager
from .state_machine import SortingStateMachine


class Controller:
    def __init__(self, config):
        self.config = config
        self.safety = SafetyManager()
        self.event_queue = EventQueue(config["DATA_DIR"])
        self.tag_registry = self._load_tag_registry()
        self.coordinates = CoordinateManager(config["DATA_DIR"])
        self.first_physical_test_confirmed = False
        self.automatic_sorting_enabled = False

        if str(config["HARDWARE_MODE"]).lower() == "simulation":
            self.rfid = SimulatedRfidReader()
            self.dobot = SimulatedDobot()
            self.mode = "simulation"
        else:
            if str(config["RFID_READER_MODEL"]).lower() in ("vottan", "hid", "usb hid"):
                self.rfid = HidKeyboardRfidReader(
                    vid=config["RFID_VID"] or "34BF",
                    pid=config["RFID_PID"] or "FF03",
                )
            else:
                self.rfid = DetectedRfidReader(
                    model=config["RFID_READER_MODEL"],
                    vid=config["RFID_VID"],
                    pid=config["RFID_PID"],
                )
            self.dobot = DobotController(
                port=config["DOBOT_SERIAL_PORT"],
                baud=config["DOBOT_BAUD"],
                coordinates=self.coordinates,
            )
            self.mode = "physical"

        self.connected = self.rfid.connect() and self.dobot.connect()
        self.state_machine = SortingStateMachine(
            rfid_reader=self.rfid,
            dobot=self.dobot,
            event_queue=self.event_queue,
            safety=self.safety,
            tag_registry=self.tag_registry,
        )
        self.sync_lock = threading.Lock()

    def _load_tag_registry(self):
        path = Path(self.config["DATA_DIR"]) / "rfid-registry.json"
        if not path.exists():
            return {
                "04A1B2C3": {"category": "VIP", "active": True},
                "04D4E5F6": {"category": "STANDARD", "active": True},
            }
        try:
            with path.open("r", encoding="utf-8") as handle:
                return json.load(handle)
        except (json.JSONDecodeError, OSError):
            return {}

    def save_tag_registry(self, registry):
        path = Path(self.config["DATA_DIR"]) / "rfid-registry.json"
        with path.open("w", encoding="utf-8") as handle:
            json.dump(registry, handle, indent=2)
        self.tag_registry = registry
        self.state_machine.set_tag_registry(registry)

    def status(self):
        rfid_status = self.rfid.status()
        dobot_status = self.dobot.status()
        counts = self.event_queue.counts()
        return {
            "mode": self.mode,
            "connected": bool(
                rfid_status.get("connected") and dobot_status.get("connected")
            ),
            "cycle_active": self.safety.cycle_active,
            "emergency_stopped": self.safety.emergency_stopped,
            "rfid": rfid_status,
            "dobot": dobot_status,
            "event_queue": counts,
            "coordinates": self.coordinates.positions,
            "missing_coordinates": self.coordinates.missing(),
            "automatic_sorting_enabled": self.automatic_sorting_enabled,
            "first_physical_test_confirmed": self.first_physical_test_confirmed,
        }

    def emergency_stop(self):
        self.safety.emergency_stop()
        return self.dobot.emergency_stop()

    def run_cycle(self, uid_override=None, cycle_time_ms=None):
        if self.mode == "physical":
            if self.safety.emergency_stopped:
                raise RuntimeError("Emergency stop is active")
            missing = self.coordinates.missing()
            if missing:
                raise RuntimeError(
                    "Automatic sorting disabled; missing coordinates: {}".format(
                        ", ".join(missing)
                    )
                )
            if not self.first_physical_test_confirmed:
                raise RuntimeError(
                    "Operator confirmation is required before physical sorting"
                )
            if not self.automatic_sorting_enabled:
                raise RuntimeError("Automatic sorting is disabled")
        return self.state_machine.run_cycle(uid_override, cycle_time_ms)

    def sync_pending_events(self):
        if not self.config["PC_API_URL"]:
            return {"delivered": 0, "pending": self.event_queue.counts()["pending"]}

        delivered = 0
        headers = {}
        if self.config["PC_API_TOKEN"]:
            headers["Authorization"] = "Bearer {}".format(self.config["PC_API_TOKEN"])

        with self.sync_lock:
            for event_uuid, event in self.event_queue.pending():
                try:
                    response = requests.post(
                        "{}/api/events/physical".format(
                            self.config["PC_API_URL"].rstrip("/")
                        ),
                        json=event,
                        headers=headers,
                        timeout=self.config["NETWORK_TIMEOUT"],
                    )
                    response.raise_for_status()
                    from .state_machine import utc_now

                    self.event_queue.mark_delivered(event_uuid, utc_now())
                    delivered += 1
                except requests.RequestException:
                    break
        return {
            "delivered": delivered,
            "pending": self.event_queue.counts()["pending"],
        }

    def sync_tags_from_pc(self):
        if not self.config["PC_API_URL"]:
            return {"connected": False, "error": "PC_API_URL is not configured"}
        headers = {}
        if self.config["PC_API_TOKEN"]:
            headers["Authorization"] = "Bearer {}".format(self.config["PC_API_TOKEN"])
        try:
            response = requests.get(
                "{}/api/tags/export".format(self.config["PC_API_URL"].rstrip("/")),
                headers=headers,
                timeout=self.config["NETWORK_TIMEOUT"],
            )
            response.raise_for_status()
            registry = response.json().get("tags")
            if not isinstance(registry, dict):
                return {"connected": False, "error": "PC returned an invalid tag registry"}
            self.save_tag_registry(registry)
            return {"connected": True, "saved": len(registry)}
        except requests.RequestException as exc:
            return {
                "connected": False,
                "error": "PC unavailable: {}".format(type(exc).__name__),
            }
