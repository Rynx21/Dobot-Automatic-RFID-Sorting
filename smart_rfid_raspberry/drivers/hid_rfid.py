import threading

from .base_rfid import RfidReaderInterface


class HidKeyboardRfidReader(RfidReaderInterface):
    """USB HID keyboard-emulation reader (e.g. VOTTAN 34BF:FF03)."""

    VID = "34BF"
    PID = "FF03"

    def __init__(self, vid="34BF", pid="FF03"):
        self.vid = vid.upper()
        self.pid = pid.upper()
        self.connected = False
        self.error = None
        self._device = None
        self._candidate = None
        self._uid_queue = []
        self._lock = threading.Lock()

    def connect(self):
        try:
            import evdev
        except ImportError:
            self.error = "Python evdev is not installed"
            return False

        for path in evdev.list_devices():
            device = evdev.InputDevice(path)
            capabilities = device.info
            identifiers = getattr(device, "info", None)
            bus = getattr(identifiers, "bus", None)
            vendor = getattr(identifiers, "vendor", None)
            product = getattr(identifiers, "product", None)
            if (vendor and product and
                    "{:04X}".format(vendor) == self.vid and
                    "{:04X}".format(product) == self.pid):
                self._device = device
                self._candidate = path
                self.connected = True
                self.error = None
                return True
        self.error = (
            "USB HID reader not found for VID/PID "
            "{}:{}; verify /dev/input access and permissions".format(
                self.vid, self.pid
            )
        )
        return False

    def read_uid(self, timeout_seconds=2):
        if not self.connected or not self._device:
            raise RuntimeError(self.error or "HID RFID reader is not connected")

        try:
            import evdev
        except ImportError:
            raise RuntimeError("Python evdev is not installed")

        buffer = ""
        selector = evdev.util.SockSelector if hasattr(evdev.util, "SockSelector") else None
        try:
            import select
            readable = {}
            end = __import__("time").monotonic() + timeout_seconds
            while __import__("time").monotonic() < end:
                ready, _, _ = select.select([self._device.fd], [], [], 0.1)
                if not ready:
                    continue
                for event in self._device.read():
                    if event.type != evdev.ecodes.EV_KEY or event.value != 1:
                        continue
                    if event.code == evdev.ecodes.KEY_ENTER:
                        normalized = normalize_hid_uid(buffer)
                        buffer = ""
                        if normalized:
                            with self._lock:
                                self._uid_queue.append(normalized)
                            return normalized
                        continue
                    key = evdev.ecodes.KEY.get(event.code) if hasattr(evdev.ecodes.KEY, "get") else None
                    if key:
                        buffer = self._append_key(buffer, key)
            raise TimeoutError("HID RFID read timeout")
        except OSError as exc:
            raise RuntimeError("HID RFID read failed: {}".format(exc))

    def _append_key(self, buffer, key):
        mapping = {
            "KEY_0": "0", "KEY_1": "1", "KEY_2": "2", "KEY_3": "3",
            "KEY_4": "4", "KEY_5": "5", "KEY_6": "6", "KEY_7": "7",
            "KEY_8": "8", "KEY_9": "9",
            "KEY_A": "A", "KEY_B": "B", "KEY_C": "C", "KEY_D": "D",
            "KEY_E": "E", "KEY_F": "F",
        }
        return buffer + mapping.get(key, "")

    def status(self):
        return {
            "mode": "physical",
            "connected": self.connected,
            "protocol": "USB HID keyboard emulation",
            "model": "VOTTAN",
            "vid": self.vid,
            "pid": self.pid,
            "device": self._candidate,
            "error": self.error,
        }

    def close(self):
        if self._device:
            self._device.close()
        self._device = None
        self.connected = False


def normalize_hid_uid(raw):
    text = str(raw).strip().upper()
    if text.startswith(("DEC:", "DECIMAL:", "0X")):
        if text.startswith("0X"):
            return text[2:] if len(text[2:].strip()) in (8, 14) else None
        decimal_text = text.split(":", 1)[1].strip()
        if decimal_text.isdigit():
            return decimal_to_uid(decimal_text)

    normalized = "".join(
        ch for ch in str(raw).upper()
        if ch in "0123456789ABCDEF"
    )
    if len(normalized) in (8, 14) and any(ch in "ABCDEF" for ch in normalized):
        return normalized

    digits = "".join(ch for ch in text if ch.isdigit())
    if text.isdigit() and len(text) >= 9:
        return decimal_to_uid(digits)

    if len(normalized) in (8, 14):
        return normalized
    return None


def decimal_to_uid(value):
    number = int(value)
    if number <= 0xFFFFFFFF:
        return format(number, "08X")
    if number <= 0xFFFFFFFFFFFFFF:
        return format(number, "014X")
    return None
