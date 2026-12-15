import atexit
import os
from pathlib import Path

from flask import Flask
from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy
from flask_wtf import CSRFProtect

db = SQLAlchemy()
csrf = CSRFProtect()
login_manager = LoginManager()
login_manager.login_view = "auth.login"


def create_app(config_object="config.Config", testing=False):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_object)

    if testing:
        app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite://",
            SECRET_KEY="test-secret",
            WTF_CSRF_ENABLED=False,
            DEFAULT_ADMIN_USER="admin",
            DEFAULT_ADMIN_PASSWORD="admin123",
        )

    instance_path = Path(app.instance_path)
    instance_path.mkdir(parents=True, exist_ok=True)
    os.makedirs(app.config["INSTANCE_PATH"] if "INSTANCE_PATH" in app.config else instance_path, exist_ok=True)

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)

    from .models import User

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    from .auth import auth_bp
    from .routes import main_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)

    from .database import init_database

    with app.app_context():
        init_database(app)

    from .deployment import (
        get_deployment_mode,
        PC_ONLY,
        PC_RASPBERRY,
        PC_PI_SIMULATION,
    )
    from .windows_raw_input import WindowsRawInputListener
    from .virtual_simulator import VirtualCycleManager

    with app.app_context():
        mode = get_deployment_mode()
    listener = WindowsRawInputListener()
    virtual_cycle_manager = VirtualCycleManager()
    app.extensions["rfid_listener"] = listener
    app.extensions["virtual_cycle_manager"] = virtual_cycle_manager
    if not testing:
        atexit.register(listener.stop)

    from .pi_status_monitor import RaspberryStatusMonitor

    status_monitor = RaspberryStatusMonitor(app)
    app.extensions["pi_status_monitor"] = status_monitor
    if mode in (PC_RASPBERRY, PC_PI_SIMULATION) and not testing:
        status_monitor.start()

    @app.context_processor
    def deployment_context():
        with app.app_context():
            active_mode = get_deployment_mode()
        return {
            "active_deployment_mode": active_mode,
            "is_pc_only": active_mode == PC_ONLY,
        }

    return app

