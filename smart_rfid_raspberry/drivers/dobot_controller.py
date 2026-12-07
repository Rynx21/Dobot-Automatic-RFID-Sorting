import serial
from serial.tools import list_ports
import time
import struct
from .dobot_protocol import build_packet, float_params

from .base_dobot import DobotControllerInterface


class DobotController(DobotControllerInterface):
    """Safe serial boundary. SDK/protocol integration is not completed until hardware verification."""

    def __init__(self, port="", baud=115200, coordinates=None):
        self.port = port
        self.baud = baud
        self.serial = None
        self.connected = False
        self.error = None
        self.stopped = False
        self.position = "UNKNOWN"
        self.coordinates = coordinates
        self.motion_enabled = False

    def _resolve_port(self):
        if self.port:
            return self.port
        candidates = list(list_ports.comports())
        if not candidates:
            return None
        for item in candidates:
            description = " ".join(filter(None, [item.description or "", item.product or ""])).lower()
            if "dobot" in description or "ch340" in description:
                return item.device
        return None

    def connect(self):
        port = self._resolve_port()
        if not port:
            self.error = "No dynamically identified Dobot serial port"
            return False
        try:
            self.serial = serial.Serial(
                port=port,
                baudrate=self.baud,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=1,
            )
            self.port = port
            self.connected = True
            self.error = (
                "Serial port opened. Communication response not yet verified; "
                "physical motion remains disabled."
            )
            return True
        except serial.SerialException as exc:
            self.error = "Dobot serial connection failed: {}".format(exc)
            self.connected = False
            return False

    def status(self):
        return {
            "mode": "physical",
            "connected": self.connected,
            "port": self.port or "Not configured",
            "baud": self.baud,
            "position": self.position,
            "emergency_stop": self.stopped,
            "error": self.error,
        }

    def move_to(self, position_name):
        if not self.connected:
            raise RuntimeError("Dobot is not connected")
        if self.stopped:
            raise RuntimeError("Emergency stop is active")
        if not position_name:
            raise ValueError("Invalid position name")
        if not self.motion_enabled:
            raise RuntimeError("Physical motion is disabled until coordinates are verified")
        if not self.coordinates:
            raise RuntimeError("Coordinate manager is not configured")
        position = self.coordinates.validate(position_name)
        params = bytes((2,)) + float_params((
            position["x"],
            position["y"],
            position["z"],
            position["r"],
        ))
        packet = build_packet(84, params, queued=True)
        self._send_verified(packet)
        self.position = position_name
        return True

    def verify_communication(self):
        if not self.connected:
            raise RuntimeError("Dobot is not connected")
        packet = build_packet(10, b"", queued=False)
        response = self._send_verified(packet)
        return bool(response)

    def home(self):
        if not self.connected:
            raise RuntimeError("Dobot is not connected")
        if self.stopped:
            raise RuntimeError("Emergency stop is active")
        if not self.motion_enabled:
            raise RuntimeError("Physical motion is disabled until coordinates are verified")
        packet = build_packet(31, b"\x00", queued=True)
        self._send_verified(packet)
        self.position = "HOME"
        return True

    def move_absolute(self, x, y, z, r):
        if not self.connected:
            raise RuntimeError("Dobot is not connected")
        if self.stopped:
            raise RuntimeError("Emergency stop is active")
        if not self.motion_enabled:
            raise RuntimeError("Physical motion is disabled until operator confirmation")
        try:
            values = tuple(float(value) for value in (x, y, z, r))
        except (TypeError, ValueError):
            raise ValueError("Manual jog coordinates must be numeric")
        params = bytes((2,)) + float_params(values)
        packet = build_packet(84, params, queued=True)
        self._send_verified(packet)
        self.position = "MANUAL"
        return True

    def _send_verified(self, packet):
        if not self.connected or not self.serial:
            raise RuntimeError("Dobot is not connected")
        try:
            self.serial.reset_input_buffer()
            self.serial.write(packet)
            response = self.serial.read(64)
            if not response:
                raise RuntimeError("Dobot did not return a communication response")
            if response.startswith(b"\xAA\xAA"):
                return response
            raise RuntimeError("Dobot returned an invalid protocol response")
        except (serial.SerialException, OSError) as exc:
            raise RuntimeError("Dobot communication failed: {}".format(exc))

    def suction(self, enabled):
        if not self.connected:
            raise RuntimeError("Dobot is not connected")
        if enabled and self.stopped:
            raise RuntimeError("Emergency stop is active")
        raise RuntimeError("Dobot protocol is not configured")

    def emergency_stop(self):
        self.stopped = True
        if self.serial:
            try:
                self.serial.close()
            except serial.SerialException:
                pass
        self.connected = False
        self.position = "STOPPED"
        self.error = "Emergency stop activated"
        return True

    def close(self):
        if self.serial:
            try:
                self.serial.close()
            except serial.SerialException:
                pass
        self.serial = None
        self.connected = False
