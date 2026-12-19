from flask import render_template

HANDLED = (404, 500)


def page(e):
    return render_template("error.html"), 500


def register(app):
    for code in HANDLED:
        app.register_error_handler(code, page)
