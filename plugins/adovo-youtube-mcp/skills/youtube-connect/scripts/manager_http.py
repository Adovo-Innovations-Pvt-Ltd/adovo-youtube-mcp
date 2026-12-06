"""Sandboxed loopback UI. Has no credential access, Internet access or child execution."""
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import select
import sys
import threading
from urllib.parse import urlsplit

ASSETS = Path(__file__).resolve().parent.parent / 'assets/channel-manager'
FILES = {'/': ('index.html', 'text/html; charset=utf-8'), '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
         '/styles.css': ('styles.css', 'text/css; charset=utf-8')}
ROUTES = {'/api/channels': ('GET', 'channels'), '/api/state': ('GET', 'state'),
          '/api/begin': ('POST', 'begin'), '/api/confirm': ('POST', 'confirm'), '/api/cancel': ('POST', 'cancel'),
          '/api/reopen': ('POST', 'reopen'), '/api/close': ('POST', 'close')}


def authorized(headers, origin, key, method):
    supplied = headers.get('X-Adovo-Key', '')
    return (headers.get('Host') == origin.removeprefix('http://') and
            (headers.get('Origin') == origin if method == 'POST' else headers.get('Origin') in (None, origin)) and
            bool(supplied) and len(supplied) <= 128 and supplied.isascii() and hmac.compare_digest(supplied, key))


class PipeClient:
    def __init__(self, write_fd, read_fd):
        self.writer = os.fdopen(write_fd, 'w', buffering=1)
        self.reader = os.fdopen(read_fd)
        self.lock = threading.Lock()

    def call(self, operation, arguments):
        with self.lock:
            self.writer.write(json.dumps({'operation': operation, 'arguments': arguments}) + '\n')
            if not select.select([self.reader], [], [], 30)[0]:
                raise RuntimeError('Local supervisor timed out.')
            line = self.reader.readline(2 * 1024 * 1024)
            if not line or len(line) >= 2 * 1024 * 1024:
                raise RuntimeError('Local supervisor disconnected.')
            return json.loads(line)


class ManagerHTTP(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


def serve(client):
    parent = os.getppid()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *unused):
            pass

        def reply(self, status, data, content_type='application/json; charset=utf-8'):
            if not isinstance(data, bytes):
                data = json.dumps(data).encode()
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(data)

        def handle_request(self):
            if len(self.path) > 1024 or self.headers.get('Host') != self.server.origin.removeprefix('http://'):
                self.reply(403, {'ok': False, 'error': 'Invalid local manager address.'})
                return
            parts = urlsplit(self.path)
            if parts.query or parts.fragment:
                self.reply(400, {'ok': False, 'error': 'Unexpected request parameters.'})
                return
            if self.command == 'GET' and parts.path in FILES:
                name, mime = FILES[parts.path]
                self.reply(200, (ASSETS / name).read_bytes(), mime)
                return
            route = ROUTES.get(parts.path)
            if route is None:
                self.reply(404, {'ok': False, 'error': 'Manager route not found.'})
                return
            if self.command != route[0]:
                self.reply(405, {'ok': False, 'error': 'Unsupported request method.'})
                return
            if not authorized(self.headers, self.server.origin, self.server.key, self.command):
                self.reply(403, {'ok': False, 'error': 'This manager session expired. Open it again from plugin setup.'})
                return
            try:
                arguments = {}
                if self.command == 'POST':
                    length = self.headers.get('Content-Length', '')
                    if (self.headers.get('Content-Type') != 'application/json' or not re.fullmatch(r'[0-9]{1,4}', length) or
                            int(length) > 2048 or self.headers.get('Transfer-Encoding')):
                        self.reply(400, {'ok': False, 'error': 'Invalid manager request body.'})
                        return
                    arguments = json.loads(self.rfile.read(int(length)))
                result = client.call(route[1], arguments)
                self.reply(200 if result.get('ok') else 409, result)
                if result.get('ok') and result.get('result', {}).get('closed'):
                    self.server.closed.set()
            except Exception:
                self.reply(503, {'ok': False, 'error': 'The local manager stopped. Open it again from plugin setup.'})

        do_GET = handle_request
        do_POST = handle_request
        do_OPTIONS = handle_request
        do_PUT = handle_request
        do_DELETE = handle_request

    with ManagerHTTP(('127.0.0.1', 0), Handler) as server:
        server.origin = 'http://127.0.0.1:' + str(server.server_port)
        server.timeout = 1
        server.closed = threading.Event()
        ready = client.call('ready', {'port': server.server_port})
        if not ready.get('ok') or not isinstance(ready.get('result', {}).get('key'), str):
            raise RuntimeError('Local supervisor initialization failed.')
        server.key = ready['result']['key']
        while not server.closed.is_set() and parent != 1 and os.getppid() == parent:
            server.handle_request()


if __name__ == '__main__':
    try:
        if len(sys.argv) != 3 or not all(re.fullmatch(r'[0-9]{1,5}', value) for value in sys.argv[1:]):
            raise RuntimeError('Expected private supervisor pipes.')
        serve(PipeClient(int(sys.argv[1]), int(sys.argv[2])))
    except Exception:
        raise SystemExit(1)
