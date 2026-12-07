from . import db
from .models import User, RfidTag, SystemStatus
from sqlalchemy import text


def normalize_uid(uid):
    return parse_uid_input(uid)[0]


def parse_uid_input(uid):
    raw = str(uid or "").strip().upper()
    compact = "".join(ch for ch in raw if ch in "0123456789ABCDEF")

    if raw.startswith(("0X", "DEC:", "DECIMAL:")):
        if raw.startswith("0X"):
            value = raw[2:].strip()
            if len(value) in (8, 14) and all(ch in "0123456789ABCDEF" for ch in value):
                return value, "HEX"
        else:
            decimal_text = raw.split(":", 1)[1].strip()
            if decimal_text.isdigit():
                return decimal_uid_to_hex(decimal_text), "DECIMAL"

    if compact and len(compact) in (8, 14) and all(ch in "0123456789ABCDEF" for ch in compact):
        if any(ch in "ABCDEF" for ch in compact):
            return compact, "HEX"

    digits = "".join(ch for ch in raw if ch.isdigit())
    if raw.isdigit() and len(raw) >= 9:
        return decimal_uid_to_hex(raw), "DECIMAL"

    if compact and len(compact) in (8, 14):
        return compact, "HEX"
    return "", "UNKNOWN"


def decimal_uid_to_hex(value):
    number = int(value)
    if number < 0:
        return ""
    if number <= 0xFFFFFFFF:
        return format(number, "08X")
    if number <= 0xFFFFFFFFFFFFFF:
        return format(number, "014X")
    return ""


def init_database(app):
    db.create_all()
    migrate_sorting_event_columns(app)

    admin = db.session.query(User).filter_by(username=app.config["DEFAULT_ADMIN_USER"]).first()
    if not admin:
        admin = User(username=app.config["DEFAULT_ADMIN_USER"], is_admin=True)
        admin.set_password(app.config["DEFAULT_ADMIN_PASSWORD"])
        db.session.add(admin)

    example_tags = [
        ("04A1B2C3", "VIP", "Example VIP box"),
        ("04D4E5F6", "STANDARD", "Example Standard box"),
    ]
    for uid, category, label in example_tags:
        if not db.session.query(RfidTag).filter_by(normalized_uid=normalize_uid(uid)).first():
            db.session.add(RfidTag(uid=uid, normalized_uid=normalize_uid(uid), category=category, label=label))

    for component in ("raspberry_pi", "rfid_reader", "dobot"):
        if not db.session.query(SystemStatus).filter_by(component=component).first():
            db.session.add(SystemStatus(
                component=component,
                status="offline",
                message="No hardware connection configured",
            ))

    db.session.commit()


def migrate_sorting_event_columns(app):
    engine = db.engine
    connection = engine.connect()
    try:
        existing = {row[1] for row in connection.execute(
            text("PRAGMA table_info(sorting_events)")
        )}
    finally:
        connection.close()
    additions = {
        "scan_timestamp": "DATETIME",
        "scan_source": "VARCHAR(30)",
        "deployment_mode": "VARCHAR(20)",
        "robot_operation_type": "VARCHAR(20)",
        "box_id": "VARCHAR(50)",
    }
    with engine.begin() as connection:
        for column, column_type in additions.items():
            if column not in existing:
                connection.execute(text(
                    "ALTER TABLE sorting_events ADD COLUMN {} {}".format(column, column_type)
                ))
