import queue
import time

import pytest

from app.windows_raw_input import (
    PID,
    VID,
    RawInputScanAssembler,
    WindowsRawInputListener,
    is_reader_device_path,
)


READER_PATH = r"\\?\HID#VID_34BF&PID_FF03#keyboard"


def feed_text(assembler, value, start=1.0, step=0.01):
    timestamp = start
    result = None
    for character in value:
        result = assembler.key_down(ord(character.upper()), timestamp)
        timestamp += step
    return timestamp, result


def test_raw_input_scan_assembler_finishes_on_idle_without_enter():
    assembler = RawInputScanAssembler()
    timestamp, result = feed_text(assembler, "04A1B2C3")
    last_key_at = timestamp - 0.01

    assert result is None
    assert assembler.flush_if_idle(last_key_at + 0.249) is None
    assert assembler.flush_if_idle(last_key_at + 0.251) == {
        "uid": "04A1B2C3",
        "detected_format": "HEX",
    }


def test_raw_input_scan_assembler_accepts_terminator_and_consecutive_scans():
    assembler = RawInputScanAssembler()
    timestamp, _ = feed_text(assembler, "04D4E5F6")
    assert assembler.key_down(0x0D, timestamp) == {
        "uid": "04D4E5F6",
        "detected_format": "HEX",
    }

    timestamp, _ = feed_text(assembler, "123456789", start=timestamp + 1)
    assert assembler.flush_if_idle(timestamp - 0.01 + 0.251) == {
        "uid": "075BCD15",
        "detected_format": "DECIMAL",
    }


def test_raw_input_scan_assembler_rejects_incomplete_and_resets_after_long_gap():
    assembler = RawInputScanAssembler()
    timestamp, _ = feed_text(assembler, "1234")
    assert assembler.flush_if_idle(timestamp - 0.01 + 0.251) is None

    timestamp, _ = feed_text(assembler, "04A1B2C3", start=timestamp + 2)
    assert assembler.flush_if_idle(timestamp - 0.01 + 0.251) == {
        "uid": "04A1B2C3",
        "detected_format": "HEX",
    }


def test_reader_path_filter_is_specific_to_configured_vid_pid():
    assert is_reader_device_path(READER_PATH)
    assert is_reader_device_path(READER_PATH.lower())
    assert not is_reader_device_path(r"\\?\HID#VID_1234&PID_5678#keyboard")
    assert not is_reader_device_path("")


def test_listener_uses_only_armed_scans_from_configured_raw_input_device():
    listener = WindowsRawInputListener()
    listener.running = True
    listener.connected = True
    listener.state = "CONNECTED"
    listener._reader_paths = {READER_PATH}
    listener._send_command_locked = lambda command: True
    subscriber = listener.subscribe()
    token = "armed-capture-token"
    try:
        assert listener.arm(token, "BOX_CREATION")

        listener._handle_helper_message({
            "type": "scan",
            "uid": "04A1B2C3",
            "vid": "1234",
            "pid": "5678",
            "device_path": READER_PATH,
        })
        listener._handle_helper_message({
            "type": "scan",
            "uid": "04A1B2C3",
            "vid": "{:04X}".format(VID),
            "pid": "{:04X}".format(PID),
            "device_path": r"\\?\HID#VID_1234&PID_5678#keyboard",
        })
        with pytest.raises(queue.Empty):
            subscriber.get_nowait()

        listener._handle_helper_message({
            "type": "scan",
            "uid": "04A1B2C3",
            "vid": "{:04X}".format(VID),
            "pid": "{:04X}".format(PID),
            "device_path": READER_PATH,
            "scan_timestamp": time.time(),
        })
        payload = subscriber.get_nowait()
        assert payload["uid"] == "04A1B2C3"
        assert payload["scan_source"] == "WINDOWS_RAW_INPUT"
        assert payload["scan_token"] == token
        assert payload["purpose"] == "BOX_CREATION"

        listener._handle_helper_message({
            "type": "scan",
            "uid": "04D4E5F6",
            "vid": "{:04X}".format(VID),
            "pid": "{:04X}".format(PID),
            "device_path": READER_PATH,
            "scan_timestamp": time.time(),
        })
        second_payload = subscriber.get_nowait()
        assert second_payload["uid"] == "04D4E5F6"

        consumed = listener.consume_scan(payload["capture_id"], token)
        assert consumed["uid"] == "04A1B2C3"
        assert listener.consume_scan(payload["capture_id"], token) is None
        assert listener.consume_scan(second_payload["capture_id"], token)["uid"] == "04D4E5F6"
        assert listener.status()["capture_status"] == "ARMED_FOREGROUND_ONLY"
        assert listener.disarm(token)
    finally:
        listener.unsubscribe(subscriber)

def test_listener_tracks_device_disconnect_and_reconnect():
    listener = WindowsRawInputListener()
    listener.running = True
    listener._send_command_locked = lambda command: True

    listener._handle_helper_message({
        "type": "status",
        "device_paths": [READER_PATH],
    })
    assert listener.connected is True
    assert listener.path == READER_PATH
    assert listener.arm("disconnect-token", "BOX_CREATION")

    listener._handle_helper_message({"type": "status", "device_paths": []})
    assert listener.connected is False
    assert listener.state == "DEVICE_NOT_FOUND"
    assert listener._armed_token is None
    assert listener.capture_status == "DISARMED"

    listener._handle_helper_message({
        "type": "status",
        "device_paths": [READER_PATH],
    })
    assert listener.connected is True
    assert listener.state == "CONNECTED"
    assert listener._armed_token is None
