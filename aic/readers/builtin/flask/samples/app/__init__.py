from flask import Flask

from app import auth, errors
from app.notes import bp as notes_bp


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(SECRET_KEY="dev")
    if config:
        app.config.update(config)
    app.register_blueprint(auth.bp)
    app.register_blueprint(notes_bp, url_prefix="/notes")
    app.teardown_appcontext(close_db)
    errors.register(app)

    @app.route("/health")
    def health():
        return "ok"

    return app


def close_db(exc=None):
    pass
