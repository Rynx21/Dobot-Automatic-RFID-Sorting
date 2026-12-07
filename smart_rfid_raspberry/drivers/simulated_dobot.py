from .base_dobot import DobotControllerInterface


class SimulatedDobot(DobotControllerInterface):
    def __init__(self):
        self.connected = False
        self.position = "READY"
        self.suction_enabled = False
        self.stopped = False

    def connect(self):
        self.connected = True
        self.stopped = False
        self.position = "READY"
        return True

    def status(self):
        return {
            "mode": "simulation",
            "connected": self.connected,
            "position": self.position,
            "suction": self.suction_enabled,
            "emergency_stop": self.stopped,
        }

    def move_to(self, position_name):
        if not self.connected:
            raise RuntimeError("Dobot is not connected")
        if self.stopped:
            raise RuntimeError("Emergency stop is active")
        allowed = {"READY", "PICKUP", "SCAN", "LEFT", "RIGHT", "SAFE"}
        if not position_name:
            raise ValueError("Invalid position name")
        if position_name not in allowed:
            raise ValueError("Position is not configured")
        self.position = position_name
        return True

    def suction(self, enabled):
        if not self.connected:
            raise RuntimeError("Dobot is not connected")
        if enabled and self.stopped:
            raise RuntimeError("Emergency stop is active")
        self.suction_enabled = bool(enabled)
        return True

    def move_absolute(self, x, y, z, r):
        if not self.connected:
            raise RuntimeError("Dobot is not connected")
        if self.stopped:
            raise RuntimeError("Emergency stop is active")
        try:
            values = tuple(float(value) for value in (x, y, z, r))
        except (TypeError, ValueError):
            raise ValueError("Manual jog coordinates must be numeric")
        self.position = "MANUAL"
        self.manual_position = values
        return True

    def emergency_stop(self):
        self.stopped = True
        self.suction_enabled = False
        self.position = "STOPPED"
        return True

    def close(self):
        self.connected = False
