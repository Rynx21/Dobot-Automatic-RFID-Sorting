import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "change-this-development-secret")
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL",
        "sqlite:///{}".format((BASE_DIR / "instance" / "smart_rfid.db").as_posix()),
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    DEFAULT_ADMIN_USER = os.getenv("DEFAULT_ADMIN_USER", "admin")
    DEFAULT_ADMIN_PASSWORD = os.getenv("DEFAULT_ADMIN_PASSWORD", "admin123")
    RASPBERRY_PI_URL = os.getenv("RASPBERRY_PI_URL", "http://192.168.1.50:5001")
    API_TOKEN = os.getenv("RASPBERRY_PI_TOKEN", "")
    PC_INGEST_TOKEN = os.getenv("PC_INGEST_TOKEN", "")
    NETWORK_TIMEOUT = float(os.getenv("NETWORK_TIMEOUT", "3"))
    RFID_DUPLICATE_SCAN_COOLDOWN_SECONDS = float(
        os.getenv("RFID_DUPLICATE_SCAN_COOLDOWN_SECONDS", "0.75")
    )
    SIMULATOR_MIN_SUCCESS_CYCLE_MS = 3000

