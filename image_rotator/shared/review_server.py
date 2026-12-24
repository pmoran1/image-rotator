"""A loopback-only Flask review page with the existing local review interface."""
import io
from threading import Lock
import webbrowser

from flask import Flask, Response, jsonify, render_template, request
from PIL import Image, ImageOps
from werkzeug.serving import WSGIRequestHandler, make_server


class QuietHandler(WSGIRequestHandler):
    def log(self, *args):
        pass


def review_server(port, page, images, items, decide, report=None):
    app = Flask(__name__, template_folder=str(page.parent), static_folder=None)
    app.config['MAX_CONTENT_LENGTH'] = 64 * 1024
    review_lock = Lock()

    @app.before_request
    def check_host():
        if request.host not in {f'127.0.0.1:{server.server_port}', f'localhost:{server.server_port}'}:
            return '', 403

    @app.after_request
    def prevent_cache(response):
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.get('/')
    def index():
        return render_template(page.name)

    @app.get('/items')
    def review_items():
        return jsonify(items())

    @app.get('/report')
    def review_report():
        with review_lock:
            return jsonify(report() if report else {})

    @app.get('/image/<int:number>')
    def image(number):
        try:
            with Image.open(images[number]) as raw:
                preview = ImageOps.exif_transpose(raw).convert('RGB')
            preview.thumbnail((2000, 2000))
            data = io.BytesIO()
            preview.save(data, 'JPEG', quality=90)
        except (IndexError, OSError, ValueError):
            return '', 404
        return Response(data.getvalue(), mimetype='image/jpeg')

    @app.post('/decide')
    def decision():
        if not request.is_json:
            return '', 403
        try:
            with review_lock:
                decide(request.get_json())
        except (ValueError, KeyError, TypeError, IndexError, OSError):
            return '', 400
        return jsonify({})

    server = make_server('127.0.0.1', port, app, threaded=True, request_handler=QuietHandler)
    return server


def run(server, open_browser=True):
    url = f'http://127.0.0.1:{server.server_address[1]}'
    print(f'Review at {url}  (answers save as you go; press Ctrl+C here when done)', flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
