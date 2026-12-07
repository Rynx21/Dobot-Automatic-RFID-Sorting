from datetime import datetime, timezone
from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash
from sqlalchemy import UniqueConstraint
from . import db


class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    is_admin = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class RfidTag(db.Model):
    __tablename__ = "rfid_tags"
    id = db.Column(db.Integer, primary_key=True)
    uid = db.Column(db.String(32), unique=True, nullable=False)
    normalized_uid = db.Column(db.String(32), unique=True, nullable=False, index=True)
    category = db.Column(db.String(20), nullable=False)
    label = db.Column(db.String(120), nullable=False, default="")
    status = db.Column(db.String(20), nullable=False, default="active")
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))


class SortingEvent(db.Model):
    __tablename__ = "sorting_events"
    id = db.Column(db.Integer, primary_key=True)
    event_uuid = db.Column(db.String(36), unique=True, nullable=False, index=True)
    uid = db.Column(db.String(32), nullable=True)
    category = db.Column(db.String(20), nullable=True)
    destination = db.Column(db.String(20), nullable=True)
    outcome = db.Column(db.String(20), nullable=False)
    error_reason = db.Column(db.String(255), nullable=True)
    data_source = db.Column(db.String(20), nullable=False)
    cycle_time_ms = db.Column(db.Integer, nullable=True)
    started_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    completed_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    scan_timestamp = db.Column(db.DateTime, nullable=True)
    scan_source = db.Column(db.String(30), nullable=True)
    deployment_mode = db.Column(db.String(20), nullable=False, default="PC_ONLY")
    robot_operation_type = db.Column(db.String(20), nullable=False, default="SIMULATED")
    box_id = db.Column(db.String(50), nullable=True)


class SimulatorBox(db.Model):
    __tablename__ = "simulator_boxes"
    __table_args__ = (
        UniqueConstraint("user_id", "active_uid", name="uq_simulator_box_user_active_uid"),
    )

    id = db.Column(db.String(50), primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    uid = db.Column(db.String(32), nullable=False, index=True)
    active_uid = db.Column(db.String(32), nullable=True)
    category = db.Column(db.String(20), nullable=False)
    label = db.Column(db.String(120), nullable=False, default="")
    status = db.Column(db.String(20), nullable=False, default="WAITING")
    scan_source = db.Column(db.String(30), nullable=False)
    scan_timestamp = db.Column(db.DateTime, nullable=False)
    cycle_id = db.Column(db.String(36), nullable=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class SimulatorScanEvent(db.Model):
    __tablename__ = "simulator_scan_events"

    capture_id = db.Column(db.String(36), primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    uid = db.Column(db.String(32), nullable=True, index=True)
    category = db.Column(db.String(20), nullable=True)
    outcome = db.Column(db.String(20), nullable=False)
    reason = db.Column(db.String(255), nullable=True)
    scan_source = db.Column(db.String(30), nullable=False)
    box_id = db.Column(db.String(50), nullable=True)
    scan_timestamp = db.Column(db.DateTime, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class TrialSession(db.Model):
    __tablename__ = "trial_sessions"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="planned")
    data_source = db.Column(db.String(20), nullable=False, default="physical")
    planned_trials = db.Column(db.Integer, nullable=False, default=0)
    notes = db.Column(db.String(500), nullable=True)
    started_at = db.Column(db.DateTime, nullable=True)
    completed_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class SystemStatus(db.Model):
    __tablename__ = "system_status"
    id = db.Column(db.Integer, primary_key=True)
    component = db.Column(db.String(50), unique=True, nullable=False)
    status = db.Column(db.String(20), nullable=False)
    message = db.Column(db.String(255), nullable=True)
    checked_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class Configuration(db.Model):
    __tablename__ = "configuration"
    key = db.Column(db.String(100), primary_key=True)
    value = db.Column(db.String(255), nullable=False)
    updated_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

