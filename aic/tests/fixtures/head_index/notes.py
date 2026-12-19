"""CRUD for notes owned by the logged-in user, plus read-only share links."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

import models
from auth import login_required

bp = Blueprint("notes", __name__)


def get_owned_note(note_id):
    note = models.get_note(note_id)
    if note is None:
        abort(404)
    if note.user_id != g.user.id:
        abort(403)
    return note


def _read_form():
    title = request.form.get("title", "").strip()
    body = request.form.get("body", "")
    error = None
    if not title:
        error = "Title is required."
    elif len(title) > 200:
        error = "Title is too long."
    return title, body, error


@bp.route("/")
@login_required
def index():
    return render_template("notes/index.html", notes=models.list_notes(g.user.id))


@bp.route("/notes/new", methods=("GET", "POST"))
@login_required
def create():
    if request.method == "POST":
        title, body, error = _read_form()
        if error is None:
            note = models.create_note(g.user.id, title, body)
            return redirect(url_for("notes.view", note_id=note.id))
        flash(error)
        return render_template("notes/form.html", note=None, title=title, body=body), 400
    return render_template("notes/form.html", note=None, title="", body="")


@bp.route("/notes/<int:note_id>")
@login_required
def view(note_id):
    return render_template("notes/view.html", note=get_owned_note(note_id))


@bp.route("/notes/<int:note_id>/edit", methods=("GET", "POST"))
@login_required
def edit(note_id):
    note = get_owned_note(note_id)
    if request.method == "POST":
        title, body, error = _read_form()
        if error is None:
            note.title, note.body = title, body
            models.save_note(note)
            return redirect(url_for("notes.view", note_id=note.id))
        flash(error)
        return render_template("notes/form.html", note=note, title=title, body=body), 400
    return render_template("notes/form.html", note=note, title=note.title, body=note.body)


@bp.route("/notes/<int:note_id>/delete", methods=("POST",))
@login_required
def delete(note_id):
    get_owned_note(note_id)
    models.delete_note(note_id, g.user.id)
    flash("Note deleted.")
    return redirect(url_for("notes.index"))


@bp.route("/notes/<int:note_id>/share", methods=("POST",))
@login_required
def share(note_id):
    note = get_owned_note(note_id)
    if note.share_token is None:
        note.share_token = models.new_token()
        models.save_note(note)
    return redirect(url_for("notes.view", note_id=note.id))


@bp.route("/notes/<int:note_id>/unshare", methods=("POST",))
@login_required
def unshare(note_id):
    note = get_owned_note(note_id)
    note.share_token = None
    models.save_note(note)
    return redirect(url_for("notes.view", note_id=note.id))


@bp.route("/share/<token>")
def shared(token):
    note = models.get_note_by_share_token(token)
    if note is None:
        abort(404)
    owner = models.get_user(note.user_id)
    return render_template("share.html", note=note, owner=owner)


@bp.route("/notes/count")
@login_required
def count():
    return {"count": len(models.list_notes(g.user.id))}


@bp.route("/notes/<int:note_id>/duplicate", methods=("POST",))
@login_required
def duplicate(note_id):
    note = get_owned_note(note_id)
    copy = models.create_note(g.user.id, note.title + " (copy)", note.body)
    flash("Note copied.")
    return redirect(url_for("notes.view", note_id=copy.id))
