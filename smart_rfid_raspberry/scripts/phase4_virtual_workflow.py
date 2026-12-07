import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import create_app
from app.controller import Controller


def run():
    app = create_app(testing=True)
    with tempfile.TemporaryDirectory(prefix="rfid-phase4-") as temp_dir:
        app.config["DATA_DIR"] = Path(temp_dir)
        app.config["HARDWARE_MODE"] = "simulation"
        app.config["API_TOKEN"] = ""

        controller = Controller(app.config)
        app.extensions["controller"] = controller
        client = app.test_client()

        scenarios = [
            ("vip", {"uid": "04A1B2C3", "cycle_time_ms": 100}),
            ("standard", {"uid": "04D4E5F6", "cycle_time_ms": 100}),
            ("unregistered", {"uid": "DEADBEEF", "cycle_time_ms": 100}),
            ("failed", {"uid": None, "cycle_time_ms": 100}),
        ]

        results = []
        for name, payload in scenarios:
            response = client.post("/api/cycle", json=payload)
            body = response.get_json()
            results.append({
                "scenario": name,
                "http_status": response.status_code,
                "outcome": body.get("outcome"),
                "destination": body.get("destination"),
                "data_source": body.get("data_source"),
            })

        report = {
            "type": "virtual_workflow",
            "hardware_movement": False,
            "results": results,
            "temporary_queue": controller.event_queue.counts(),
        }
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    run()
