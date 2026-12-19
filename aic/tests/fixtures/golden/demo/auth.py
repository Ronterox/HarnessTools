"""Registration, login/logout, password hashing and the session cookie."""
import functools
import hashlib
import hmac
import secrets
import time

from flask import (
    Blueprint,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

import models
from db import execute, query

bp = Blueprint("auth", __name__, url_prefix="/auth")

PBKDF2_ITERATIONS = 200_000
MAX_FAILED_LOGINS = 3
LOGIN_WINDOW_SECONDS = 10 * 60


def now():
    """Indirection so tests can move the clock."""
    return time.time()


# --- password hashing --------------------------------------------------------

def hash_password(password, salt=None):
    """Return (hex_hash, hex_salt) using PBKDF2-HMAC-SHA256 with a random salt."""
    if salt is None:
        salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), PBKDF2_ITERATIONS
    )
    return digest.hex(), salt


def verify_password(password, password_hash, salt):
    candidate, _ = hash_password(password, salt)
    return hmac.compare_digest(candidate, password_hash)


# --- rate limiting -----------------------------------------------------------

def recent_failures(username):
    row = query(
        "SELECT COUNT(*) AS n FROM login_attempts"
        " WHERE username = ? AND attempted_at > ?",
        (username, now() - LOGIN_WINDOW_SECONDS),
        one=True,
    )
    return row["n"]


def record_failure(username):
    execute(
        "INSERT INTO login_attempts (username, attempted_at) VALUES (?, ?)",
        (username, now()),
    )
    # Old rows are useless for the window; keep the table small.
    execute(
        "DELETE FROM login_attempts WHERE attempted_at <= ?",
        (now() - LOGIN_WINDOW_SECONDS,),
    )


def clear_failures(username):
    execute("DELETE FROM login_attempts WHERE username = ?", (username,))


# --- session -----------------------------------------------------------------

@bp.before_app_request
def load_logged_in_user():
    user_id = session.get("user_id")
    g.user = models.get_user(user_id) if user_id is not None else None


def login_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("user") is None:
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def _safe_next(target):
    # Only allow local absolute paths, never "//host" or full URLs.
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("notes.index")


# --- views -------------------------------------------------------------------

@bp.route("/register", methods=("GET", "POST"))
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = None
        if not username:
            error = "Username is required."
        elif len(username) > 64:
            error = "Username is too long."
        elif len(password) < 8:
            error = "Password must be at least 8 characters."
        elif models.get_user_by_username(username) is not None:
            error = "Username is already taken."

        if error is None:
            password_hash, salt = hash_password(password)
            user = models.create_user(username, password_hash, salt)
            session.clear()
            session["user_id"] = user.id
            return redirect(url_for("notes.index"))

        flash(error)
        return render_template("register.html", username=username), 400

    return render_template("register.html")


@bp.route("/login", methods=("GET", "POST"))
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if recent_failures(username) >= MAX_FAILED_LOGINS:
            abort(429)

        user = models.get_user_by_username(username)
        if user is None or not verify_password(password, user.password_hash, user.salt):
            record_failure(username)
            flash("Invalid username or password.")
            return render_template("login.html", username=username), 401

        clear_failures(username)
        session.clear()
        session["user_id"] = user.id
        return redirect(_safe_next(request.args.get("next")))

    return render_template("login.html")


@bp.route("/logout", methods=("POST",))
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


@bp.route("/token", methods=("GET", "POST"))
@login_required
def token():
    if request.method == "POST":
        models.regenerate_api_token(g.user)
        flash("API token regenerated.")
    return render_template("token.html", token=g.user.api_token)
