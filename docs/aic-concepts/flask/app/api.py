"""JSON API for notes, authenticated with a per-user token header.

Send the token as ``Authorization: Bearer <token>`` or ``X-API-Token: <token>``.
"""
import functools

from flask import Blueprint, abort, g, jsonify, request

import models

bp = Blueprint("api", __name__, url_prefix="/api")


def _token_from_request():
    header = request.headers.get("Authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() == "bearer" and value.strip():
        return value.strip()
    return request.headers.get("X-API-Token", "").strip() or None


def token_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        user = models.get_user_by_token(_token_from_request())
        if user is None:
            abort(401)
        g.api_user = user
        return view(*args, **kwargs)

    return wrapped


@bp.route("/notes", methods=("GET",))
@token_required
def list_notes():
    return jsonify([n.to_dict() for n in models.list_notes(g.api_user.id)])


@bp.route("/notes", methods=("POST",))
@token_required
def create_note():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400, description="Expected a JSON object.")
    title = data.get("title")
    body = data.get("body", "")
    if not isinstance(title, str) or not title.strip():
        abort(400, description="'title' is required.")
    if not isinstance(body, str):
        abort(400, description="'body' must be a string.")
    if len(title.strip()) > 200:
        abort(400, description="'title' is too long.")
    note = models.create_note(g.api_user.id, title.strip(), body)
    return jsonify(note.to_dict()), 201


@bp.route("/notes/<int:note_id>", methods=("DELETE",))
@token_required
def delete_note(note_id):
    note = models.get_note(note_id)
    if note is None:
        abort(404)
    if note.user_id != g.api_user.id:
        abort(403)
    models.delete_note(note_id, g.api_user.id)
    return "", 204
