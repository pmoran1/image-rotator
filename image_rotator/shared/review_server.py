"""A private web page for judging photos one at a time."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import webbrowser

from PIL import Image, ImageOps


def review_server(port, page, images, items, decide):
    """Return an HTTP server on 127.0.0.1 (port 0 picks a free one).

    It serves the HTML file `page` at /, `items()` as JSON at /items, and the photo
    `images[n]` at /image/n. A JSON POST to /decide is handed to `decide(body)`;
    ValueError, KeyError, TypeError or IndexError from it mean a bad request.
    Requests for another host name, and non-JSON posts, are refused.
    """

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, body=b'', kind='application/json', status=200):
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def local(self):
            # Stops other websites reaching this server through a renamed host.
            port = self.server.server_address[1]
            return self.headers.get('Host') in {f'127.0.0.1:{port}', f'localhost:{port}'}

        def do_GET(self):
            if not self.local():
                return self.reply(status=403)
            if self.path == '/':
                return self.reply(page.read_bytes(), 'text/html; charset=utf-8')
            if self.path == '/items':
                return self.reply(json.dumps(items()).encode())
            kind, _, number = self.path[1:].partition('/')
            if kind != 'image' or not number.isdigit() or int(number) >= len(images):
                return self.reply(status=404)
            with Image.open(images[int(number)]) as raw:
                image = ImageOps.exif_transpose(raw).convert('RGB')
            image.thumbnail((2000, 2000))
            data = io.BytesIO()
            image.save(data, 'JPEG', quality=90)
            self.reply(data.getvalue(), 'image/jpeg')

        def do_POST(self):
            # A JSON content type cannot be sent cross-site without permission we never give.
            if not self.local() or self.path != '/decide' or self.headers.get('Content-Type') != 'application/json':
                return self.reply(status=403)
            try:
                decide(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
            except (ValueError, KeyError, TypeError, IndexError):
                return self.reply(status=400)
            self.reply(b'{}')

    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


def run(server, open_browser=True):
    """Serve until Ctrl+C."""
    url = f'http://127.0.0.1:{server.server_address[1]}'
    print(f'Review at {url}  (answers save as you go; press Ctrl+C here when done)', flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
