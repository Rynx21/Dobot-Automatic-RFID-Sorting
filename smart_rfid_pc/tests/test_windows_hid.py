import queue
import time
from types import SimpleNamespace

import pywinusb.hid as hid

from app import windows_hid
from app.windows_hid import KEY_MAP, WindowsHidRfidListener


class FakeReport:
    def __init__(self):
        self.handler = None

    def set_raw_data_handler(self, handler):
        self.handler = handler


class FakeDevice:
    vendor_id = windows_hid.VID
    product_id = windows_hid.PID
    device_path = "fake-hid-path"
    product_name = "Test Keyboard RFID"
    vendor_name = "Test Vendor"

    def __init__(self, usage_page=0x01, usage=0x06, open_error=None):
        self.hid_caps = SimpleNamespace(usage_page=usage_page, usage=usage)
        self.report = FakeReport()
        self.open_error = open_error
        self.opened = False
        self.plugged = True

    def open(self):
        if self.open_error:
            raise OSError(self.open_error)
        self.opened = True

    def is_opened(self):
        return self.opened

    def is_plugged(self):
        return self.plugged

    def find_input_reports(self):
        return [self.report]

    def close(self):
        self.opened = False


def test_listener_reports_device_not_found(monkeypatch):
    monkeypatch.setattr(hid, "find_all_hid_devices", lambda: [])
    listener = WindowsHidRfidListener()
    try:
        assert listener.start() is False
        status = listener.status()
        assert status["state"] == "DEVICE_NOT_FOUND"
        assert "VID 34BF / PID FF03" in status["error"]
    finally:
        listener.stop()


def test_status_distinguishes_pnp_presence_from_direct_hid_access(monkeypatch):
    interface_path = r"\\?\HID#VID_34BF&PID_FF03#keyboard"
    monkeypatch.setattr(
        windows_hid,
        "find_windows_reader_interface",
        lambda: (interface_path, None),
    )
    listener = WindowsHidRfidListener()
    status = listener.status()
    assert status["windows_present"] is True
    assert status["windows_interface_path"] == interface_path
    assert status["connected"] is False


def test_listener_preserves_device_access_error(monkeypatch):
    device = FakeDevice(open_error="Access is denied")
    monkeypatch.setattr(hid, "find_all_hid_devices", lambda: [device])
    listener = WindowsHidRfidListener()
    try:
        assert listener.start() is False
        status = listener.status()
        assert status["state"] == "DEVICE_ACCESS_ERROR"
        assert "Access is denied" in status["error"]
    finally:
        listener.stop()


def test_listener_selects_keyboard_collection_and_installs_reports(monkeypatch):
    non_keyboard = FakeDevice(usage=0x02)
    keyboard = FakeDevice()
    monkeypatch.setattr(
        hid,
        "find_all_hid_devices",
        lambda: [non_keyboard, keyboard],
    )
    listener = WindowsHidRfidListener()
    try:
        assert listener.start() is True
        status = listener.status()
        assert status["state"] == "CONNECTED"
        assert status["device"] == keyboard.device_path
        assert status["product"] == keyboard.product_name
        assert status["usage_page"] == 0x01
        assert status["usage"] == 0x06
        assert keyboard.report.handler == listener._raw_handler
        assert non_keyboard.opened is False
    finally:
        listener.stop()


def test_listener_reconnects_when_device_becomes_available(monkeypatch):
    devices = []
    device = FakeDevice()
    monkeypatch.setattr(windows_hid, "RECONNECT_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(hid, "find_all_hid_devices", lambda: list(devices))
    listener = WindowsHidRfidListener()
    try:
        assert listener.start() is False
        devices.append(device)
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline and not listener.status()["connected"]:
            time.sleep(0.01)
        assert listener.status()["state"] == "CONNECTED"
    finally:
        listener.stop()


def test_listener_detects_disconnect_and_reconnects(monkeypatch):
    first_device = FakeDevice()
    replacement_device = FakeDevice()
    devices = [first_device]
    monkeypatch.setattr(windows_hid, "RECONNECT_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(hid, "find_all_hid_devices", lambda: list(devices))
    listener = WindowsHidRfidListener()
    try:
        assert listener.start() is True
        first_device.plugged = False
        assert listener.status()["state"] == "DISCONNECTED"
        devices[:] = [replacement_device]

        deadline = time.monotonic() + 1
        while time.monotonic() < deadline and not listener.status()["connected"]:
            time.sleep(0.01)
        status = listener.status()
        assert status["state"] == "CONNECTED"
        assert status["device"] == replacement_device.device_path
    finally:
        listener.stop()


def test_listener_decodes_uid_and_suppresses_duplicate_scan(monkeypatch):
    listener = WindowsHidRfidListener()
    listener.running = True
    subscriber = listener.subscribe()
    keycodes = {value: key for key, value in KEY_MAP.items()}

    def send_key(keycode):
        listener._raw_handler([0, 0, 0, keycode, 0, 0, 0, 0])
        listener._raw_handler([0, 0, 0, 0, 0, 0, 0, 0])

    try:
        for character in "04D4E5F6":
            send_key(keycodes[character])
        send_key(0x28)
        assert subscriber.get_nowait()["uid"] == "04D4E5F6"

        for character in "04D4E5F6":
            send_key(keycodes[character])
        send_key(0x28)
        try:
            subscriber.get_nowait()
            assert False, "duplicate scan should not be queued"
        except queue.Empty:
            pass
    finally:
        listener.unsubscribe(subscriber)
