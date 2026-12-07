import queue
import threading
import time

from ctypes import byref, sizeof

from .database import parse_uid_input


VID = 0x34BF
PID = 0xFF03
RECONNECT_INTERVAL_SECONDS = 3

KEY_MAP = {
    0x04: "A", 0x05: "B", 0x06: "C", 0x07: "D",
    0x08: "E", 0x09: "F", 0x0A: "G", 0x0B: "H",
    0x0C: "I", 0x0D: "J", 0x0E: "K", 0x0F: "L",
    0x10: "M", 0x11: "N", 0x12: "O", 0x13: "P",
    0x14: "Q", 0x15: "R", 0x16: "S", 0x17: "T",
    0x18: "U", 0x19: "V", 0x1A: "W", 0x1B: "X",
    0x1C: "Y", 0x1D: "Z",
    0x1E: "1", 0x1F: "2", 0x20: "3", 0x21: "4",
    0x22: "5", 0x23: "6", 0x24: "7", 0x25: "8",
    0x26: "9", 0x27: "0",
}


def find_windows_reader_interface():
    try:
        from pywinusb.hid import winapi
    except Exception as exc:
        return None, "Unable to load Windows HID enumeration APIs: {}".format(exc)

    try:
        guid = winapi.GetHidGuid()
        with winapi.DeviceInterfaceSetInfo(guid) as info_set:
            for interface_data in winapi.enum_device_interfaces(info_set, guid):
                device_info = winapi.SP_DEVINFO_DATA()
                device_info.cb_size = sizeof(device_info)
                path = winapi.get_device_path(
                    info_set, interface_data, byref(device_info)
                )
                if "VID_{:04X}&PID_{:04X}".format(VID, PID) in path.upper():
                    return path, None
    except Exception as exc:
        return None, "Unable to enumerate Windows HID interfaces: {}".format(exc)
    return None, None


class WindowsHidRfidListener:
    def __init__(self):
        self.device = None
        self.running = False
        self.connected = False
        self.state = "STOPPED"
        self.error = None
        self.path = None
        self.product = None
        self.manufacturer = None
        self.usage_page = None
        self.usage = None
        self.latest_uid = None
        self.latest_scan_at = None
        self.last_scan_error = None
        self._buffer = []
        self._pressed = set()
        self._lock = threading.Lock()
        self._state_lock = threading.RLock()
        self._subscribers = set()
        self._last_seen = None
        self._last_seen_at = 0
        self._listener_enabled = False
        self._monitor_stop = threading.Event()
        self._monitor_thread = None

    def _close_device(self):
        device = self.device
        self.device = None
        self.running = False
        self.connected = False
        self._buffer = []
        self._pressed.clear()
        if device:
            try:
                device.close()
            except Exception:
                pass

    def _check_device_connection(self):
        if not self.device or not self.connected:
            return
        try:
            plugged = self.device.is_plugged()
            opened = self.device.is_opened()
        except Exception as exc:
            self._close_device()
            self.state = "DEVICE_ACCESS_ERROR"
            self.error = "Unable to check HID reader connection: {}".format(exc)
            return
        if not plugged:
            self._close_device()
            self.state = "DISCONNECTED"
            self.error = "HID reader disconnected; use Start Listener to reconnect"
        elif not opened:
            self._close_device()
            self.state = "DEVICE_ACCESS_ERROR"
            self.error = "HID reader is plugged in but its input handle is closed"

    def subscribe(self):
        subscriber = queue.Queue(maxsize=100)
        with self._lock:
            self._subscribers.add(subscriber)
        return subscriber

    def unsubscribe(self, subscriber):
        with self._lock:
            self._subscribers.discard(subscriber)

    def status(self):
        with self._state_lock:
            self._check_device_connection()
            windows_interface_path, windows_presence_error = (
                find_windows_reader_interface()
            )
            return {
                "mode": "PC_ONLY",
                "state": self.state,
                "connected": self.connected,
                "running": self.running,
                "windows_present": windows_interface_path is not None,
                "windows_interface_path": windows_interface_path,
                "windows_presence_error": windows_presence_error,
                "vid": "34BF",
                "pid": "FF03",
                "protocol": "USB HID keyboard emulation",
                "capture_scope": "selected HID device only",
                "device": self.path,
                "product": self.product,
                "manufacturer": self.manufacturer,
                "usage_page": self.usage_page,
                "usage": self.usage,
                "latest_uid": self.latest_uid,
                "latest_scan_at": self.latest_scan_at,
                "last_scan_error": self.last_scan_error,
                "error": self.error,
            }

    def _connect_locked(self):
        if self.device:
            self._close_device()
        self.path = None
        self.product = None
        self.manufacturer = None
        self.usage_page = None
        self.usage = None
        self.state = "INITIALIZING"
        self.error = None
        try:
            import pywinusb.hid as hid
        except ImportError:
            self.state = "MISSING_DEPENDENCY"
            self.error = (
                "pywinusb is unavailable in this Python environment; "
                "install the project's requirements.txt"
            )
            return False
        except Exception as exc:
            self.state = "DEPENDENCY_ERROR"
            self.error = "Unable to load pywinusb.hid: {}".format(exc)
            return False

        try:
            devices = hid.find_all_hid_devices()
        except Exception as exc:
            self.state = "ENUMERATION_ERROR"
            self.error = "Unable to enumerate HID devices: {}".format(exc)
            return False

        matching_devices = [
            device for device in devices
            if device.vendor_id == VID and device.product_id == PID
        ]
        if not matching_devices:
            self.state = "DEVICE_NOT_FOUND"
            self.error = (
                "PyWinUSB did not enumerate an HID collection for "
                "VID 34BF / PID FF03"
            )
            return False

        access_errors = []
        report_errors = []
        unsupported_collections = []
        for device in matching_devices:
            path = getattr(device, "device_path", None)
            try:
                device.open()
                if not device.is_opened():
                    raise RuntimeError("Windows did not open the HID interface")
            except Exception as exc:
                access_errors.append("{}: {}".format(path or "HID interface", exc))
                continue

            caps = getattr(device, "hid_caps", None)
            usage_page = getattr(caps, "usage_page", None)
            usage = getattr(caps, "usage", None)
            if usage_page != 0x01 or usage != 0x06:
                unsupported_collections.append(
                    "{} (usage page {}, usage {})".format(
                        path or "HID interface", usage_page, usage
                    )
                )
                device.close()
                continue

            try:
                reports = device.find_input_reports()
                if not reports:
                    report_errors.append(
                        "{}: keyboard collection has no input reports".format(
                            path or "HID interface"
                        )
                    )
                    device.close()
                    continue
                for report in reports:
                    report.set_raw_data_handler(self._raw_handler)
            except Exception as exc:
                access_errors.append(
                    "{}: unable to configure input reports: {}".format(
                        path or "HID interface", exc
                    )
                )
                device.close()
                continue

            self.device = device
            self.path = path
            self.product = getattr(device, "product_name", None)
            self.manufacturer = getattr(device, "vendor_name", None)
            self.usage_page = usage_page
            self.usage = usage
            self.running = True
            self.connected = True
            self.state = "CONNECTED"
            self.error = None
            return True

        if access_errors:
            self.state = "DEVICE_ACCESS_ERROR"
            self.error = "Unable to open the matching keyboard HID interface: {}".format(
                "; ".join(access_errors)
            )
        elif report_errors:
            self.state = "NO_INPUT_REPORTS"
            self.error = "; ".join(report_errors)
        else:
            self.state = "UNSUPPORTED_COLLECTION"
            self.error = (
                "Matching VID/PID was found, but no keyboard collection "
                "was available: {}".format("; ".join(unsupported_collections))
            )
        return False

    def _monitor_reconnection(self, stop_event):
        while not stop_event.wait(RECONNECT_INTERVAL_SECONDS):
            with self._state_lock:
                if not self._listener_enabled:
                    return
                self._check_device_connection()
                if not self.running:
                    self._connect_locked()

    def _ensure_monitor_locked(self):
        if self._monitor_thread and self._monitor_thread.is_alive():
            return
        self._monitor_stop = threading.Event()
        self._monitor_thread = threading.Thread(
            target=self._monitor_reconnection,
            args=(self._monitor_stop,),
            name="windows-hid-rfid-reconnect",
            daemon=True,
        )
        self._monitor_thread.start()

    def start(self, force=False):
        with self._state_lock:
            self._listener_enabled = True
            if force and self.device:
                self._close_device()
            if self.running and self.device:
                self._check_device_connection()
                if self.running:
                    self._ensure_monitor_locked()
                    return True
            started = self._connect_locked()
            self._ensure_monitor_locked()
            return started

    def stop(self):
        with self._state_lock:
            self._listener_enabled = False
            self._monitor_stop.set()
            self._close_device()
            self.state = "STOPPED"
            self.error = None
            self.path = None
            self.product = None
            self.manufacturer = None
            self.usage_page = None
            self.usage = None
            monitor_thread = self._monitor_thread
            self._monitor_thread = None
        if monitor_thread and monitor_thread is not threading.current_thread():
            monitor_thread.join(timeout=1)

    def _raw_handler(self, data):
        if not self.running:
            return
        if isinstance(data, list):
            report = bytes(data)
        else:
            report = bytes(data)
        if len(report) < 3:
            return

        keycodes = report[2:]
        keycodes = [value for value in keycodes if value]
        key_set = set(keycodes)
        newly_pressed = key_set - self._pressed
        self._pressed = key_set

        for keycode in newly_pressed:
            if keycode == 0x28:
                self._finish_scan()
            elif keycode in KEY_MAP:
                self._buffer.append(KEY_MAP[keycode])

    def _finish_scan(self):
        raw = "".join(self._buffer).strip()
        self._buffer = []
        if not raw:
            return
        uid, detected_format = parse_uid_input(raw)
        if not uid:
            self.last_scan_error = "Invalid or incomplete UID received from HID reader"
            return
        now = time.time()
        if self._last_seen == uid and now - self._last_seen_at < 1.0:
            return
        self._last_seen = uid
        self._last_seen_at = now
        self.last_scan_error = None
        payload = {
            "uid": uid,
            "detected_format": detected_format,
            "scan_timestamp": time.time(),
        }
        with self._lock:
            self.latest_uid = uid
            self.latest_scan_at = payload["scan_timestamp"]
            subscribers = list(self._subscribers)
        for subscriber in subscribers:
            try:
                subscriber.put_nowait(payload)
            except queue.Full:
                try:
                    subscriber.get_nowait()
                    subscriber.put_nowait(payload)
                except queue.Empty:
                    pass
