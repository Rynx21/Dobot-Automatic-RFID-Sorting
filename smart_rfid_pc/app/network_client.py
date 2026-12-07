import requests
from flask import current_app


class RaspberryClient:
    def get_status(self):
        base_url = current_app.config["RASPBERRY_PI_URL"].rstrip("/")
        headers = {}
        if current_app.config["API_TOKEN"]:
            headers["Authorization"] = "Bearer {}".format(current_app.config["API_TOKEN"])
        try:
            response = requests.get(
                "{}/api/status".format(base_url),
                headers=headers,
                timeout=current_app.config["NETWORK_TIMEOUT"],
            )
            response.raise_for_status()
            return {"connected": True, "status": response.json()}
        except requests.RequestException as exc:
            return {
                "connected": False,
                "status": "offline",
                "message": "Raspberry Pi unavailable: {}".format(type(exc).__name__),
            }

    def start_cycle(self, uid=None, cycle_time_ms=None):
        base_url = current_app.config["RASPBERRY_PI_URL"].rstrip("/")
        headers = {"Content-Type": "application/json"}
        if current_app.config["API_TOKEN"]:
            headers["Authorization"] = "Bearer {}".format(current_app.config["API_TOKEN"])
        payload = {}
        if uid:
            payload["uid"] = uid
        if cycle_time_ms is not None:
            payload["cycle_time_ms"] = cycle_time_ms
        try:
            response = requests.post(
                "{}/api/cycle".format(base_url),
                json=payload,
                headers=headers,
                timeout=current_app.config["NETWORK_TIMEOUT"],
            )
            response.raise_for_status()
            return {"connected": True, "event": response.json()}
        except requests.RequestException as exc:
            return {
                "connected": False,
                "error": "Raspberry Pi unavailable: {}".format(type(exc).__name__),
            }

    def sync_tags(self):
        base_url = current_app.config["RASPBERRY_PI_URL"].rstrip("/")
        headers = {"Content-Type": "application/json"}
        if current_app.config["API_TOKEN"]:
            headers["Authorization"] = "Bearer {}".format(current_app.config["API_TOKEN"])

        from .models import RfidTag

        tags = {}
        for tag in RfidTag.query.all():
            tags[tag.normalized_uid] = {
                "category": tag.category,
                "active": tag.status == "active",
            }
        try:
            response = requests.post(
                "{}/api/tags".format(base_url),
                json={"tags": tags},
                headers=headers,
                timeout=current_app.config["NETWORK_TIMEOUT"],
            )
            response.raise_for_status()
            return {"connected": True, "saved": response.json().get("saved", 0)}
        except requests.RequestException as exc:
            return {
                "connected": False,
                "error": "Raspberry Pi unavailable: {}".format(type(exc).__name__),
            }

    def get_coordinates(self):
        base_url = current_app.config["RASPBERRY_PI_URL"].rstrip("/")
        headers = {}
        if current_app.config["API_TOKEN"]:
            headers["Authorization"] = "Bearer {}".format(current_app.config["API_TOKEN"])
        try:
            response = requests.get(
                "{}/api/coordinates".format(base_url),
                headers=headers,
                timeout=current_app.config["NETWORK_TIMEOUT"],
            )
            response.raise_for_status()
            return {"connected": True, "coordinates": response.json()}
        except requests.RequestException as exc:
            return {
                "connected": False,
                "error": "Raspberry Pi unavailable: {}".format(type(exc).__name__),
            }

    def emergency_stop(self):
        base_url = current_app.config["RASPBERRY_PI_URL"].rstrip("/")
        headers = {}
        if current_app.config["API_TOKEN"]:
            headers["Authorization"] = "Bearer {}".format(current_app.config["API_TOKEN"])
        try:
            response = requests.post(
                "{}/api/emergency-stop".format(base_url),
                headers=headers,
                timeout=current_app.config["NETWORK_TIMEOUT"],
            )
            response.raise_for_status()
            return {"connected": True, "emergency_stop": True}
        except requests.RequestException as exc:
            return {
                "connected": False,
                "emergency_stop": False,
                "error": "Raspberry Pi unavailable: {}".format(type(exc).__name__),
            }

    def save_coordinate(self, position, x, y, z, r, verified=False):
        base_url = current_app.config["RASPBERRY_PI_URL"].rstrip("/")
        headers = {"Content-Type": "application/json"}
        if current_app.config["API_TOKEN"]:
            headers["Authorization"] = "Bearer {}".format(current_app.config["API_TOKEN"])
        try:
            response = requests.post(
                "{}/api/coordinates".format(base_url),
                json={
                    "position": position,
                    "x": x,
                    "y": y,
                    "z": z,
                    "r": r,
                    "verified": verified,
                },
                headers=headers,
                timeout=current_app.config["NETWORK_TIMEOUT"],
            )
            response.raise_for_status()
            return {"connected": True, "result": response.json()}
        except requests.RequestException as exc:
            return {"connected": False, "error": "Raspberry Pi unavailable: {}".format(type(exc).__name__)}

    def test_coordinate(self, position):
        base_url = current_app.config["RASPBERRY_PI_URL"].rstrip("/")
        headers = {"Content-Type": "application/json"}
        if current_app.config["API_TOKEN"]:
            headers["Authorization"] = "Bearer {}".format(current_app.config["API_TOKEN"])
        try:
            response = requests.post(
                "{}/api/coordinates/test".format(base_url),
                json={"position": position},
                headers=headers,
                timeout=current_app.config["NETWORK_TIMEOUT"],
            )
            response.raise_for_status()
            return {"connected": True, "result": response.json()}
        except requests.RequestException as exc:
            return {"connected": False, "error": "Raspberry Pi unavailable: {}".format(type(exc).__name__)}

    def confirm_physical_test(self):
        base_url = current_app.config["RASPBERRY_PI_URL"].rstrip("/")
        headers = {"Content-Type": "application/json"}
        if current_app.config["API_TOKEN"]:
            headers["Authorization"] = "Bearer {}".format(current_app.config["API_TOKEN"])
        try:
            response = requests.post(
                "{}/api/coordinates/confirm".format(base_url),
                json={"operator_confirmed": True},
                headers=headers,
                timeout=current_app.config["NETWORK_TIMEOUT"],
            )
            response.raise_for_status()
            return {"connected": True, "result": response.json()}
        except requests.RequestException as exc:
            return {"connected": False, "error": "Raspberry Pi unavailable: {}".format(type(exc).__name__)}

    def manual_jog(self, x, y, z, r):
        base_url = current_app.config["RASPBERRY_PI_URL"].rstrip("/")
        headers = {"Content-Type": "application/json"}
        if current_app.config["API_TOKEN"]:
            headers["Authorization"] = "Bearer {}".format(current_app.config["API_TOKEN"])
        try:
            response = requests.post(
                "{}/api/manual/jog".format(base_url),
                json={"x": x, "y": y, "z": z, "r": r},
                headers=headers,
                timeout=current_app.config["NETWORK_TIMEOUT"],
            )
            response.raise_for_status()
            return {"connected": True, "result": response.json()}
        except requests.RequestException as exc:
            return {"connected": False, "error": "Raspberry Pi unavailable: {}".format(type(exc).__name__)}
