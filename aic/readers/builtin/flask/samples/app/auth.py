from flask import Blueprint, abort, current_app, g, redirect, render_template, request, session, url_for

bp = Blueprint("auth", __name__, url_prefix="/auth")


@bp.before_app_request
def load_user():
    g.user = session.get("user_id")


@bp.route("/login", methods=("GET", "POST"))
def login():
    if request.method == "POST":
        session["user_id"] = request.form["name"]
        return redirect(url_for("notes.index"))
    return render_template("auth/login.html", debug=current_app.config["DEBUG"])


@bp.route("/logout")
def logout():
    session.clear()
    return redirect(url_for(".login"))


@bp.app_errorhandler(403)
def forbidden(e):
    return render_template("error.html"), 403


@bp.cli.command("create-user")
def create_user():
    if "user_id" not in session:
        abort(403)
