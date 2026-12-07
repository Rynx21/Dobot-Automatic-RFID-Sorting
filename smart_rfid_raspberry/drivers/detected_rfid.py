import shutil
from .base_rfid import RfidReaderInterface
from .simulated_rfid import normalize_uid


class DetectedRfidReader(RfidReaderInterface):
    """Hardware boundary for a reader whose exact model and protocol are not assumed."""

    def __init__(self, model="", vid="", pid=""):
        self.model = model
        self.vid = vid
        self.pid = pid
        self.connected = False
        self.driver_error = None

    def connect(self):
        if not self.model:
            self.driver_error = "RFID_READER_MODEL is not configured"
            return False
        if not self.vid or not self.pid:
            self.driver_error = "Verified USB VID and PID are required"
            return False

        # A protocol-specific driver must be added only after USB identification.
        # This intentionally does not probe Serial, HID, or PC/SC as a guessed device.
        self.driver_error = (
            "RFID protocol not implemented: identify Serial/HID/CCID/PCSC/"
            "manufacturer protocol and install the verified driver"
        )
        return False

    def read_uid(self, timeout_seconds=2):
        raise RuntimeError(self.driver_error or "RFID reader is not connected")

    def status(self):
        return {
            "mode": "physical",
            "connected": self.connected,
            "protocol": "unverified",
            "model": self.model or "Not configured",
            "vid": self.vid or "Unknown",
            "pid": self.pid or "Unknown",
            "error": self.driver_error,
            "detection_tools": [
                "lsusb",
                "ls /dev/ttyUSB* /dev/ttyACM*",
                "udevadm info",
                "pcsc_scan",
            ],
        }

    def close(self):
        self.connected = False
