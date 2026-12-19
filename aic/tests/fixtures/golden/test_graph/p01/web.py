import os

from flask import Blueprint, abort, current_app, g, redirect, render_template, request, session, url_for

import store as db_store
from helpers import Counter
from store import LIMIT, query

bp = Blueprint("auth", __name__, url_prefix="/auth")
CODES = (404, 429)


@bp.route("/login", methods=("GET", "POST"))
def login():
    if query("SELECT n FROM attempts WHERE u = ?") >= LIMIT:
        abort(429)
    try:
        user = db_store.find_user(request.form["u"])
    except KeyError:
        log_failure()
        raise
    if user is None:
        log_failure()
        return render_template("login.html"), 401
    session["uid"] = user
    return redirect(url_for("auth.home"))


@bp.get("/home")
def home():
    c = Counter()
    c.bump()
    return render_template("home.html", key=os.environ.get("API_KEY"), db=current_app.config["DB"])


@bp.route("/n/<int:nid>")
def note(nid):
    abort(404)


def log_failure():
    db_store.execute("INSERT INTO attempts (u) VALUES (?)")


def handle(e):
    return render_template("error.html"), 500


def register(app):
    for code in CODES:
        app.register_error_handler(code, handle)
    app.teardown_appcontext(close)


def close(exc=None):
    g.pop("conn", None)


if __name__ == "__main__":
    register(None)
