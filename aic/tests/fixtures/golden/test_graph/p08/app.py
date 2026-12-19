from flask import Flask

app = Flask(__name__)


def build():
    pass


X = build()


@app.route('/r')
def r():
    h()
    return X


def h():
    X()
