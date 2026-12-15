import json
import queue
import threading
import time
import uuid
from datetime import datetime, timezone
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

        default_mode = str(config["HARDWARE_MODE"]).lower()
        self.rfid_mode = str(config.get("RFID_MODE") or default_mode).lower()
        self.dobot_mode = str(config.get("DOBOT_MODE") or default_mode).lower()
        self.scan_bridge_enabled = bool(config.get("PI_TO_PC_SCAN_BRIDGE", False))
        if self.rfid_mode not in ("physical", "simulation"):
            raise ValueError("RFID_MODE must be 'physical' or 'simulation'")
        if self.dobot_mode not in ("physical", "simulation"):
            raise ValueError("DOBOT_MODE must be 'physical' or 'simulation'")
        if self.scan_bridge_enabled and (
            self.rfid_mode != "physical" or self.dobot_mode != "simulation"
        ):
            raise ValueError(
                "PI_TO_PC_SCAN_BRIDGE requires physical RFID and DOBOT_MODE=simulation"
            )

        if self.rfid_mode == "simulation":
            self.rfid = SimulatedRfidReader()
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
        if self.dobot_mode == "simulation":
            self.dobot = SimulatedDobot()
        else:
            self.dobot = DobotController(
                port=config["DOBOT_SERIAL_PORT"],
                baud=config["DOBOT_BAUD"],
                coordinates=self.coordinates,
            )
        self.mode = self.dobot_mode
        self.physical_motion_enabled = self.dobot_mode == "physical"

        self.rfid_connected = self.rfid.connect()
        self.dobot_connected = self.dobot.connect()
        self.connected = self.rfid_connected and self.dobot_connected
        self.state_machine = SortingStateMachine(
            rfid_reader=self.rfid,
            dobot=self.dobot,
            event_queue=self.event_queue,
            safety=self.safety,
            tag_registry=self.tag_registry,
        )
        self.sync_lock = threading.Lock()
        self.scan_bridge_queue = queue.Queue(maxsize=100)
        self.scan_bridge_lock = threading.Lock()
        self.scan_bridge_status = {
            "enabled": self.scan_bridge_enabled,
            "running": False,
            "pending_scans": 0,
            "last_scan_at": None,
            "last_result": None,
            "last_error": None,
        }
        self.scan_bridge_stop = threading.Event()
        self.scan_bridge_threads = []
        if self.scan_bridge_enabled:
            self._start_scan_bridge()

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
        with self.scan_bridge_lock:
            scan_bridge = dict(self.scan_bridge_status)
        scan_bridge["pending_scans"] = self.scan_bridge_queue.qsize()
        return {
            "mode": self.mode,
            "rfid_mode": self.rfid_mode,
            "dobot_mode": self.dobot_mode,
            "physical_motion_enabled": self.physical_motion_enabled,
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
            "scan_bridge": scan_bridge,
        }

    def emergency_stop(self):
        self.safety.emergency_stop()
        return self.dobot.emergency_stop()

    def run_cycle(self, uid_override=None, cycle_time_ms=None):
        if self.scan_bridge_enabled:
            raise RuntimeError(
                "Pi sorting cycles are disabled while scans are sent to the laptop simulator"
            )
        if self.dobot_mode == "physical":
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

    def _start_scan_bridge(self):
        if self.rfid_mode != "physical" or self.dobot_mode != "simulation":
            self._set_scan_bridge_status(
                last_error="Pi scan bridge requires physical RFID and a simulated Dobot"
            )
            return
        if not self.config.get("PC_API_URL") or not self.config.get("PC_API_TOKEN"):
            self._set_scan_bridge_status(
                last_error="PC_API_URL and PC_API_TOKEN are required for scan forwarding"
            )
            return
        if not self.rfid_connected:
            self._set_scan_bridge_status(
                last_error="Physical RFID reader is not connected"
            )
            return
        if self.config.get("TESTING", False):
            return

        self._set_scan_bridge_status(running=True, last_error=None)
        for target in (self._read_and_queue_scans, self._deliver_queued_scans):
            thread = threading.Thread(
                target=target,
                name="pi-rfid-scan-bridge",
                daemon=True,
            )
            self.scan_bridge_threads.append(thread)
            thread.start()

    def _set_scan_bridge_status(self, **values):
        with self.scan_bridge_lock:
            self.scan_bridge_status.update(values)

    def _read_and_queue_scans(self):
        while not self.scan_bridge_stop.is_set():
            try:
                uid = self.rfid.read_uid(timeout_seconds=1)
            except TimeoutError:
                continue
            except (OSError, RuntimeError) as exc:
                self._set_scan_bridge_status(
                    last_error="RFID scan failed: {}".format(type(exc).__name__)
                )
                self.scan_bridge_stop.wait(1)
                continue

            scan = {
                "scan_id": str(uuid.uuid4()),
                "uid": uid,
                "scan_timestamp": datetime.now(timezone.utc).isoformat(),
            }
            try:
                self.scan_bridge_queue.put_nowait(scan)
            except queue.Full:
                self._set_scan_bridge_status(
                    last_error="Pi-to-PC scan queue is full; this scan was not forwarded"
                )

    def _deliver_queued_scans(self):
        headers = {
            "Authorization": "Bearer {}".format(self.config["PC_API_TOKEN"]),
        }
        endpoint = "{}/api/simulator/pi-scan".format(
            self.config["PC_API_URL"].rstrip("/")
        )
        while not self.scan_bridge_stop.is_set():
            try:
                scan = self.scan_bridge_queue.get(timeout=0.25)
            except queue.Empty:
                continue

            while not self.scan_bridge_stop.is_set():
                try:
                    response = requests.post(
                        endpoint,
                        json=scan,
                        headers=headers,
                        timeout=self.config["NETWORK_TIMEOUT"],
                    )
                    response.raise_for_status()
                    result = response.json()
                    self._set_scan_bridge_status(
                        last_scan_at=scan["scan_timestamp"],
                        last_result="accepted" if result.get("accepted") else "rejected",
                        last_error=None,
                    )
                    break
                except (requests.RequestException, ValueError) as exc:
                    self._set_scan_bridge_status(
                        last_error="PC scan delivery failed: {}".format(type(exc).__name__)
                    )
                    self.scan_bridge_stop.wait(1)
            self.scan_bridge_queue.task_done()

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
