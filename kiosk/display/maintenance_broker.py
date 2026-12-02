"""Private same-origin HTTP bridge to the already verified Maintenance TLS route."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import http.client
import secrets
import ssl
import threading
from urllib.parse import urlsplit

from kiosk.publication.exporter import PackageError


MAX_BODY = 32 * 1024 * 1024
BLOCK_SIZE = 64 * 1024
REQUEST_HEADERS = frozenset('accept accept-language content-type content-range cookie origin referer range '
                            'if-match if-none-match if-modified-since if-unmodified-since if-range '
                            'x-csrf-token x-csrftoken x-kiosk-offset x-requested-with'.split())
HOP_HEADERS = frozenset('connection keep-alive proxy-authenticate proxy-authorization proxy-connection '
                        'te trailer transfer-encoding upgrade x-kiosk-broker-key x-kiosk-broker-error'.split())


class _Body:
    def __init__(self, stream, length):
        self.stream, self.remaining = stream, length

    def read(self, size):
        if not self.remaining:
            return b''
        data = self.stream.read(min(size, self.remaining))
        if not data:
            raise OSError('incomplete_broker_request')
        self.remaining -= len(data)
        return data


class _Server(ThreadingHTTPServer):
    request_queue_size = 8

    def __init__(self, route):
        self.route, self.key = route, secrets.token_hex(32)
        self.slots = threading.BoundedSemaphore(self.request_queue_size)
        super().__init__(('127.0.0.1', 0), _Request)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class _Request(BaseHTTPRequestHandler):
    timeout = 8

    def log_message(self, *_):
        pass

    def _fail(self, status, reason=None):
        self.send_response_only(status)
        if reason:
            self.send_header('X-Kiosk-Broker-Error', reason)
        self.send_header('Content-Length', '0')
        self.end_headers()

    def _length(self, headers):
        values = headers.get_all('Content-Length', [])
        if not values:
            return None
        if len(values) != 1 or not values[0].isascii() or not values[0].isdecimal() or len(values[0]) > 10:
            raise ValueError('invalid_broker_content_length')
        length = int(values[0])
        if length > MAX_BODY:
            raise ValueError('broker_content_too_large')
        return length

    def _forward(self):
        keys = self.headers.get_all('X-Kiosk-Broker-Key', [])
        if len(keys) != 1 or not keys[0].isascii() or not secrets.compare_digest(keys[0], self.server.key):
            self._fail(403)
            return
        path = urlsplit(self.path)
        if (len(self.path) > 8192 or not self.path.startswith('/') or path.scheme or path.netloc
                or path.fragment or '\\' in self.path or self.headers.get('Transfer-Encoding')):
            self._fail(400)
            return
        try:
            length = self._length(self.headers)
        except ValueError:
            self._fail(413, 'capacity')
            return
        headers = {key: value for key, value in self.headers.items() if key.lower() in REQUEST_HEADERS}
        if length is not None:
            headers['Content-Length'] = str(length)
        headers['Accept-Encoding'] = 'identity'
        body = _Body(self.rfile, length) if length else None
        connection = None
        started = False
        try:
            _, _, connection = self.server.route.connect()
            connection.sock.settimeout(20)
            connection.request(self.command, self.path, body=body, headers=headers)
            with connection.getresponse() as response:
                try:
                    self._length(response.headers)
                except ValueError:
                    self._fail(502, 'capacity')
                    return
                self.send_response_only(response.status)
                listed = {field.strip().lower() for value in response.headers.get_all('Connection', [])
                          for field in value.split(',')}
                for key, value in response.getheaders():
                    if key.lower() not in HOP_HEADERS and key.lower() not in listed:
                        self.send_header(key, value)
                self.end_headers()
                started = True
                if self.command == 'HEAD':
                    return
                remaining = MAX_BODY
                while True:
                    block = response.read(min(BLOCK_SIZE, remaining + 1))
                    if not block or len(block) > remaining:
                        return
                    self.wfile.write(block)
                    remaining -= len(block)
        except (OSError, ValueError, PackageError, http.client.HTTPException) as error:
            if not started:
                try:
                    self._fail(502, 'tls' if isinstance(error, ssl.SSLError) or str(error) == 'tls_publisher_pin_refused'
                               else 'connection')
                except OSError:
                    pass
        finally:
            if connection:
                connection.close()

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _forward


class MaintenanceBroker:
    def __init__(self, route):
        self.server = _Server(route)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': .1}, daemon=True)
        self.thread.start()

    def environment(self):
        return {'KIOSK_MAINTENANCE_BROKER_PORT': str(self.server.server_port),
                'KIOSK_MAINTENANCE_BROKER_KEY': self.server.key}

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
