from werkzeug.exceptions import NotFound

from app.notes import bp


@bp.get("/")
def index():
    return {"notes": []}


@bp.route("/<int:note_id>", methods=["GET", "DELETE"])
def note(note_id):
    if note_id > 100:
        missing()
    return {"id": note_id}, 200


def missing():
    raise NotFound()
