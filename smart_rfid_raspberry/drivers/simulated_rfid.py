import time

from .base_rfid import RfidReaderInterface


class SimulatedRfidReader(RfidReaderInterface):
    def __init__(self, next_uid=None):
        self.next_uid = next_uid
        self.connected = False

    def connect(self):
        self.connected = True
        return True

    def read_uid(self, timeout_seconds=2):
        if not self.connected:
            raise RuntimeError("RFID reader is not connected")
        time.sleep(0.02)
        if self.next_uid is None:
            raise TimeoutError("Simulated RFID read timeout")
        uid = normalize_uid(self.next_uid)
        self.next_uid = None
        return uid

    def status(self):
        return {
            "mode": "simulation",
            "connected": self.connected,
            "protocol": "simulated",
            "model": "SimulatedRfidReader",
            "uid_supported": "4-byte and 7-byte values can be represented",
        }

    def close(self):
        self.connected = False


def normalize_uid(uid):
    if uid is None:
        return None
    normalized = "".join(ch for ch in str(uid).upper() if ch in "0123456789ABCDEF")
    if len(normalized) not in (8, 14):
        raise ValueError("RFID UID must contain 8 or 14 hexadecimal characters")
    return normalized
