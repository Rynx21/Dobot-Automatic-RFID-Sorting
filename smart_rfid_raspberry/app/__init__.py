from flask import Flask

from .api import api_bp
from .controller import Controller

controller = None


def create_app(config_object="config.Config", testing=False):
    app = Flask(__name__)
    app.config.from_object(config_object)

    if testing:
        app.config.update(TESTING=True, SECRET_KEY="test-secret", DATA_DIR=app.config["DATA_DIR"])

    app.config["DATA_DIR"].mkdir(parents=True, exist_ok=True)

    global controller
    controller = Controller(app.config)

    app.register_blueprint(api_bp)
    app.extensions["controller"] = controller
    return app
