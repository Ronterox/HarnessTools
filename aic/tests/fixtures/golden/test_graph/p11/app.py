from flask import Flask


def create_app():
    app = Flask(__name__)

    @app.route('/ping', methods=['POST'])
    def ping():
        return 'ok'

    return app
