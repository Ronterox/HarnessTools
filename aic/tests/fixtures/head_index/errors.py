"""Error handlers that answer in JSON or HTML depending on the client."""
from flask import jsonify, render_template, request
from werkzeug.exceptions import HTTPException, InternalServerError

HANDLED_CODES = (400, 401, 403, 404, 405, 429, 500)


def wants_json():
    if request.path.startswith("/api/"):
        return True
    best = request.accept_mimetypes.best_match(["text/html", "application/json"])
    return best == "application/json"


def render_error(error):
    if not isinstance(error, HTTPException):
        error = InternalServerError()
    code = error.code or 500
    name = error.name
    description = error.description
    if code == 500:
        # Never leak internals for unexpected failures.
        description = "An unexpected error occurred."

    if wants_json():
        response = jsonify(error=name, message=description, status=code)
    else:
        response = render_template(
            "error.html", code=code, name=name, description=description
        )
    return response, code


def register(app):
    for code in HANDLED_CODES:
        app.register_error_handler(code, render_error)
