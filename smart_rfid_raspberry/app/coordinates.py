import json
from pathlib import Path


REQUIRED_POSITIONS = (
    "HOME",
    "READY",
    "PICKUP",
    "SCAN",
    "RIGHT",
    "LEFT",
    "SAFE",
)

DEFAULT_POSITIONS = {
    name: {"x": None, "y": None, "z": None, "r": None, "calibrated": False}
    for name in REQUIRED_POSITIONS
}


class CoordinateManager:
    def __init__(self, data_dir):
        self.path = Path(data_dir) / "coordinates.json"
        self.positions = self._load()

    def _load(self):
        if not self.path.exists():
            return {name: dict(value) for name, value in DEFAULT_POSITIONS.items()}
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                saved = json.load(handle)
        except (OSError, json.JSONDecodeError):
            saved = {}
        merged = {name: dict(value) for name, value in DEFAULT_POSITIONS.items()}
        for name, value in saved.items():
            if name in merged:
                merged[name].update(value)
        return merged

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as handle:
            json.dump(self.positions, handle, indent=2)

    def set_position(self, name, x, y, z, r, verified=False):
        name = name.upper()
        if name not in REQUIRED_POSITIONS:
            raise ValueError("Unknown position name")
        try:
            values = [float(x), float(y), float(z), float(r)]
        except (TypeError, ValueError):
            raise ValueError("X, Y, Z, and R must be numeric")
        if not all(value == value for value in values):
            raise ValueError("Coordinates cannot be NaN")
        self.positions[name] = {
            "x": values[0],
            "y": values[1],
            "z": values[2],
            "r": values[3],
            "calibrated": bool(verified),
        }
        self.save()
        return self.positions[name]

    def get(self, name):
        return self.positions.get(name.upper())

    def missing(self):
        missing = []
        for name in REQUIRED_POSITIONS:
            position = self.positions[name]
            if not position["calibrated"]:
                missing.append(name)
            elif any(position[key] is None for key in ("x", "y", "z", "r")):
                missing.append(name)
        return missing

    def validate(self, name, limits=None):
        position = self.get(name)
        if not position or not position["calibrated"]:
            raise ValueError("{} is UNCALIBRATED".format(name))
        if any(position[key] is None for key in ("x", "y", "z", "r")):
            raise ValueError("{} has incomplete coordinates".format(name))
        if limits:
            if position["x"] < limits["x"][0] or position["x"] > limits["x"][1]:
                raise ValueError("{} X coordinate is outside configured limits".format(name))
            if position["y"] < limits["y"][0] or position["y"] > limits["y"][1]:
                raise ValueError("{} Y coordinate is outside configured limits".format(name))
            if position["z"] < limits["z"][0] or position["z"] > limits["z"][1]:
                raise ValueError("{} Z coordinate is outside configured limits".format(name))
            if position["r"] < limits["r"][0] or position["r"] > limits["r"][1]:
                raise ValueError("{} R coordinate is outside configured limits".format(name))
        return position
