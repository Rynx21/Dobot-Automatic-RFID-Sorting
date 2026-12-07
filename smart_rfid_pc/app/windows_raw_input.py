import json
import os
import queue
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from .database import parse_uid_input


VID = 0x34BF
PID = 0xFF03
HELPER_START_TIMEOUT_SECONDS = 5
SCAN_IDLE_SECONDS = 0.25
SCAN_RESET_GAP_SECONDS = 1.0
MAX_PENDING_SCANS = 100


def is_reader_device_path(path):
    normalized = str(path or "").upper()
    return "VID_{:04X}&PID_{:04X}".format(VID, PID) in normalized


class RawInputScanAssembler:
    def __init__(self):
        self._characters = []
        self._last_key_at = None

    @property
    def has_pending(self):
        return bool(self._characters)

    @staticmethod
    def _character_for_virtual_key(virtual_key):
        if 0x30 <= virtual_key <= 0x39:
            return chr(virtual_key)
        if 0x41 <= virtual_key <= 0x5A:
            return chr(virtual_key)
        if 0x60 <= virtual_key <= 0x69:
            return chr(ord("0") + virtual_key - 0x60)
        return None

    def key_down(self, virtual_key, timestamp):
        if virtual_key in (0x09, 0x0D):
            return self.finish()
        character = self._character_for_virtual_key(virtual_key)
        if not character:
            return None
        if (
            self._last_key_at is not None
            and timestamp - self._last_key_at > SCAN_RESET_GAP_SECONDS
        ):
            self.reset()
        self._characters.append(character)
        self._last_key_at = timestamp
        return None

    def flush_if_idle(self, timestamp):
        if (
            self._characters
            and self._last_key_at is not None
            and timestamp - self._last_key_at >= SCAN_IDLE_SECONDS
        ):
            return self.finish()
        return None

    def finish(self):
        raw = "".join(self._characters)
        self.reset()
        uid, detected_format = parse_uid_input(raw)
        if not uid or len(uid) not in (8, 14):
            return None
        return {"uid": uid, "detected_format": detected_format}

    def reset(self):
        self._characters.clear()
        self._last_key_at = None


class WindowsRawInputListener:
    def __init__(self, process_factory=subprocess.Popen):
        self._process_factory = process_factory
        self._process = None
        self._state_lock = threading.RLock()
        self._write_lock = threading.Lock()
        self._subscribers = set()
        self._pending_scans = {}
        self._armed_token = None
        self._armed_purpose = None
        self._armed_until = None
        self._scan_claimed = False
        self._reader_paths = set()
        self._explicitly_stopped = False
        self.running = False
        self.connected = False
        self.state = "STOPPED"
        self.capture_status = "DISARMED"
        self.error = None
        self.last_scan_error = None
        self.latest_uid = None
        self.latest_scan_at = None
        self.path = None
        self._helper_started = threading.Event()

    def start(self, force=False):
        with self._state_lock:
            self._explicitly_stopped = False
            if self._process and self._process.poll() is None and not force:
                return True
            if self._process:
                self._stop_process_locked()
            if os.name != "nt":
                self.running = False
                self.connected = False
                self.state = "UNSUPPORTED_PLATFORM"
                self.error = "Windows Raw Input is available only on Windows"
                return False

            helper_path = Path(__file__).with_name("windows_raw_input_helper.py")
            command = [sys.executable, "-m", "app.windows_raw_input_helper"]
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            try:
                self._process = self._process_factory(
                    command,
                    cwd=str(helper_path.parent.parent),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    creationflags=creationflags,
                )
            except OSError as exc:
                self._process = None
                self.running = False
                self.connected = False
                self.state = "HELPER_START_ERROR"
                self.error = "Unable to start Windows Raw Input helper: {}".format(exc)
                return False

            process = self._process
            self.running = True
            self.connected = False
            self.state = "STARTING"
            self.capture_status = "DISARMED"
            self.error = None
            self._reader_paths.clear()
            self._helper_started.clear()
            threading.Thread(
                target=self._read_helper_output,
                args=(process,),
                name="windows-raw-input-output",
                daemon=True,
            ).start()
            threading.Thread(
                target=self._drain_helper_errors,
                args=(process,),
                name="windows-raw-input-errors",
                daemon=True,
            ).start()

        self._helper_started.wait(HELPER_START_TIMEOUT_SECONDS)
        with self._state_lock:
            if self._process is None or self._process.poll() is not None:
                self.running = False
                self.connected = False
                self.state = "HELPER_EXITED"
                self.error = self.error or "Windows Raw Input helper exited during startup"
                return False
            return True

    def stop(self):
        with self._state_lock:
            self._explicitly_stopped = True
            self._disarm_locked()
            self._stop_process_locked()
            self.state = "STOPPED"
            self.error = None

    def _stop_process_locked(self):
        process = self._process
        self._process = None
        self.running = False
        self.connected = False
        self.path = None
        self._reader_paths.clear()
        if process and process.poll() is None:
            try:
                self._send_command_locked({"command": "shutdown"}, process=process)
                process.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()

    def _send_command_locked(self, command, process=None):
        target = process or self._process
        if not target or target.poll() is not None or not target.stdin:
            return False
        try:
            with self._write_lock:
                target.stdin.write(json.dumps(command) + "\n")
                target.stdin.flush()
            return True
        except (BrokenPipeError, OSError, ValueError):
            return False

    def _read_helper_output(self, process):
        try:
            for line in process.stdout:
                try:
                    message = json.loads(line)
                except (TypeError, ValueError):
                    with self._state_lock:
                        if process is not self._process:
                            return
                        self.last_scan_error = "Raw Input helper returned malformed status data"
                    continue
                if not isinstance(message, dict):
                    with self._state_lock:
                        if process is not self._process:
                            return
                        self.last_scan_error = "Raw Input helper returned an invalid message"
                    continue
                with self._state_lock:
                    if process is not self._process:
                        return
                    self._handle_helper_message(message)
        finally:
            with self._state_lock:
                if process is self._process:
                    self.running = False
                    self.connected = False
                    if self.state != "STOPPED":
                        self.state = "HELPER_EXITED"
                        self.error = self.error or "Windows Raw Input helper stopped"
                    self.capture_status = "DISARMED"
                    self._disarm_locked(send_command=False)

    def _drain_helper_errors(self, process):
        if not process.stderr:
            return
        for line in process.stderr:
            text = line.strip()
            if text:
                with self._state_lock:
                    self.error = text

    def _handle_helper_message(self, message):
        message_type = message.get("type")
        if message_type == "status":
            paths = {
                path for path in message.get("device_paths", [])
                if is_reader_device_path(path)
            }
            with self._state_lock:
                self._reader_paths = paths
                self.connected = bool(paths)
                self.path = sorted(paths)[0] if paths else None
                if not self.running:
                    self.state = "HELPER_EXITED"
                elif self.connected:
                    self.state = "CONNECTED"
                    self.error = None
                else:
                    self.state = "DEVICE_NOT_FOUND"
                    if self._armed_token:
                        self._disarm_locked(send_command=False)
                if message.get("capture_status") == "DISARMED":
                    self.capture_status = "DISARMED"
            self._helper_started.set()
            return

        if message_type == "error":
            with self._state_lock:
                self.error = str(message.get("message", "Raw Input helper error"))
                self.state = "RAW_INPUT_ERROR"
                self._disarm_locked()
            self._helper_started.set()
            return

        if message_type == "capture":
            with self._state_lock:
                self.capture_status = str(message.get("status", "DISARMED"))
                if message.get("status") == "DISARMED":
                    self._disarm_locked(send_command=False)
            return

        if message_type not in ("scan", "scan_error"):
            return

        path = str(message.get("device_path", ""))
        raw_uid = str(message.get("uid") or "")
        uid, detected_format = parse_uid_input(raw_uid)
        with self._state_lock:
            now = time.time()
            one_shot = self._armed_purpose != "BOX_CREATION"
            if (
                not self._armed_token
                or (
                    self._armed_until is not None
                    and now >= self._armed_until
                )
                or (one_shot and self._scan_claimed)
                or message.get("vid") != "{:04X}".format(VID)
                or message.get("pid") != "{:04X}".format(PID)
                or not is_reader_device_path(path)
                or path not in self._reader_paths
            ):
                return
            event_type = message_type
            error_message = str(message.get("message", ""))
            if message_type == "scan" and (not uid or len(uid) not in (8, 14)):
                event_type = "scan_error"
                error_message = "Invalid or incomplete UID received from Raw Input"
            try:
                scan_timestamp = float(message.get("scan_timestamp", now))
            except (TypeError, ValueError, OverflowError):
                self.last_scan_error = "Raw Input helper returned an invalid scan timestamp"
                return

            for pending_id, pending in list(self._pending_scans.items()):
                if now - pending.get("_received_at", now) > 30:
                    self._pending_scans.pop(pending_id, None)
            if len(self._pending_scans) >= MAX_PENDING_SCANS:
                self.error = "Raw Input scan queue is full; disarm and restart capture"
                self.state = "RAW_INPUT_ERROR"
                self._disarm_locked()
                subscribers = []
                queue_full = True
            else:
                queue_full = False

            if queue_full:
                return
            capture_id = str(uuid.uuid4())
            payload = {
                "uid": uid if event_type == "scan" else None,
                "detected_format": detected_format,
                "scan_timestamp": scan_timestamp,
                "capture_id": capture_id,
                "scan_token": self._armed_token,
                "purpose": self._armed_purpose,
                "scan_source": "WINDOWS_RAW_INPUT",
                "event_type": event_type,
                "message": error_message or None,
                "vid": "{:04X}".format(VID),
                "pid": "{:04X}".format(PID),
                "device_path": path,
                "_received_at": now,
            }
            if uid:
                self.latest_uid = uid
            self.latest_scan_at = payload["scan_timestamp"]
            self.last_scan_error = error_message or None
            if event_type == "scan":
                self.error = None
            self.state = "CONNECTED"
            self._scan_claimed = one_shot
            self._pending_scans[capture_id] = payload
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

    def arm(self, token, purpose, expires_at=None):
        with self._state_lock:
            if not self.running or not self.connected:
                return False
            if purpose not in ("BOX_CREATION", "SORTING", "DASHBOARD"):
                return False
            if self._armed_token and (
                self._armed_until is None or time.time() < self._armed_until
            ):
                if self._armed_token == token:
                    return True
                if self._armed_purpose != "DASHBOARD":
                    return False
                self._disarm_locked()
            self._armed_token = str(token)
            self._armed_purpose = purpose
            self._armed_until = float(expires_at) if expires_at else None
            self._scan_claimed = False
            if not self._send_command_locked({
                "command": "arm",
                "purpose": purpose,
                "expires_at": self._armed_until,
            }):
                self._disarm_locked(send_command=False)
                return False
            self.capture_status = "ARMED_FOREGROUND_ONLY"
            return True

    def disarm(self, token=None):
        with self._state_lock:
            if token and self._armed_token and str(token) != self._armed_token:
                return False
            self._disarm_locked()
            return True

    def _disarm_locked(self, send_command=True):
        token = self._armed_token
        self._armed_token = None
        self._armed_purpose = None
        self._armed_until = None
        self._scan_claimed = False
        self.capture_status = "DISARMED"
        if send_command and token:
            self._send_command_locked({"command": "disarm"})

    def consume_scan(self, capture_id, token):
        with self._state_lock:
            payload = self._pending_scans.get(str(capture_id))
            if (
                not payload
                or not token
                or payload["scan_token"] != str(token)
                or time.time() - payload.get("_received_at", time.time()) > 30
                or (
                    payload.get("purpose") == "BOX_CREATION"
                    and (
                        not self.connected
                        or self._armed_token != str(token)
                    )
                )
            ):
                return None
            self._pending_scans.pop(str(capture_id), None)
            if payload.get("purpose") != "BOX_CREATION" and self._armed_token == str(token):
                self._disarm_locked()
            return {key: value for key, value in payload.items() if not key.startswith("_")}

    def subscribe(self):
        subscriber = queue.Queue(maxsize=100)
        with self._state_lock:
            self._subscribers.add(subscriber)
        return subscriber

    def unsubscribe(self, subscriber):
        with self._state_lock:
            self._subscribers.discard(subscriber)

    def status(self):
        with self._state_lock:
            process_alive = bool(self._process and self._process.poll() is None)
            if not process_alive and self.state not in ("STOPPED", "UNSUPPORTED_PLATFORM"):
                self.running = False
                self.connected = False
                self.state = "HELPER_EXITED"
            return {
                "mode": "PC_ONLY",
                "state": self.state,
                "connected": bool(self.connected and process_alive),
                "running": process_alive,
                "manually_stopped": self._explicitly_stopped,
                "windows_present": bool(self.connected and process_alive),
                "windows_interface_path": self.path,
                "vid": "{:04X}".format(VID),
                "pid": "{:04X}".format(PID),
                "protocol": "USB HID keyboard emulation",
                "capture_method": "Windows Raw Input",
                "capture_scope": "VID/PID-filtered; foreground-only; no keyboard hooks",
                "capture_status": self.capture_status,
                "capture_purpose": self._armed_purpose,
                "device": self.path,
                "product": None,
                "manufacturer": None,
                "usage_page": 0x01,
                "usage": 0x06,
                "latest_uid": self.latest_uid,
                "latest_scan_at": self.latest_scan_at,
                "last_scan_error": self.last_scan_error,
                "error": self.error,
            }
