import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


class Config:
    SECRET_KEY = os.getenv("CONTROLLER_SECRET", "change-this-controller-secret")
    API_TOKEN = os.getenv("CONTROLLER_API_TOKEN", "")
    DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data")))
    PC_API_URL = os.getenv("PC_API_URL", "")
    PC_API_TOKEN = os.getenv("PC_API_TOKEN", "")
    NETWORK_TIMEOUT = float(os.getenv("NETWORK_TIMEOUT", "3"))
    HARDWARE_MODE = os.getenv("HARDWARE_MODE", "simulation").lower()
    RFID_MODE = os.getenv("RFID_MODE", "").lower()
    DOBOT_MODE = os.getenv("DOBOT_MODE", "").lower()
    PI_TO_PC_SCAN_BRIDGE = os.getenv(
        "PI_TO_PC_SCAN_BRIDGE", "false"
    ).strip().lower() in ("1", "true", "yes", "on")
    RFID_READER_MODEL = os.getenv("RFID_READER_MODEL", "")
    RFID_VID = os.getenv("RFID_VID", "")
    RFID_PID = os.getenv("RFID_PID", "")
    DOBOT_SERIAL_PORT = os.getenv("DOBOT_SERIAL_PORT", "")
    DOBOT_BAUD = int(os.getenv("DOBOT_BAUD", "115200"))
    CONFIG_FILE = DATA_DIR / "coordinates.yaml"

