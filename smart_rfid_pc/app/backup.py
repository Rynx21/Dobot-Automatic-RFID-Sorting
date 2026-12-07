import shutil
from datetime import datetime, timezone
from pathlib import Path
from flask import current_app


def create_backup():
    base_dir = Path(current_app.root_path).parent
    backup_dir = base_dir / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    destination = backup_dir / "smart-rfid-{}.db".format(stamp)

    uri = current_app.config["SQLALCHEMY_DATABASE_URI"]
    if uri.startswith("sqlite:///"):
        database_path = uri.replace("sqlite:///", "", 1)
        source = Path(database_path)
        if source.is_absolute():
            shutil.copy2(source, destination)
        else:
            shutil.copy2(base_dir / database_path, destination)
    else:
        raise RuntimeError("Automatic backup supports SQLite only")
    return destination
