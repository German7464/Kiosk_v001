"""One-origin native HTTPS, explicit public CA and per-connection SPKI binding."""
import http.client
import re
import socket
import ssl
from contextlib import contextmanager
from ipaddress import IPv4Address

from kiosk.delivery.protocol import decode, encode, sha
from kiosk.publication.exporter import PackageError
from .delivery_authority import origin
from .native_crypto import certificate_spki


# The server may legitimately ask for a wait longer than one poll interval
# (for example the 600 s device-decision budget). Only an implausible or
# malformed value is bounded, so a valid Retry-After is never truncated.
MAX_RETRY_SECONDS = 3600
DEFAULT_RETRY_SECONDS = 5


def retry_delay(value, default=DEFAULT_RETRY_SECONDS):
    """Parse Retry-After safely: non-numeric, non-positive or huge values are bounded."""
    try:
        seconds = int(str(value).strip())
    except (TypeError, ValueError, AttributeError):
        return default
    if seconds <= 0:
        return default
    return min(MAX_RETRY_SECONDS, seconds)


class TransportError(PackageError):
    def __init__(self, code, status=0, retry_after=DEFAULT_RETRY_SECONDS):
        self.status, self.retry_after = status, retry_delay(retry_after)
        super().__init__(code)


def lan_address(value, *, allow_loopback=False):
    """Only a canonical unicast IPv4 address may override the TCP route."""
    if not isinstance(value, str):
        return None
    try:
        address = IPv4Address(value)
    except ValueError:
        return None
    if (address.is_loopback and not allow_loopback or address.is_multicast
            or address.is_unspecified or address.is_reserved):
        return None
    return str(address)


# The server's guarded errors are exactly ``{version:1,error:<fixed code>}``. Only
# that fixed label is retained; arbitrary body text, paths or headers never become
# a client reason. Anything else stays a generic transport refusal.
_REFUSAL = re.compile(r'[a-z][a-z0-9_]{0,63}\Z')


def refusal_reason(response):
    """Return the server's fixed refusal code for a non-success response, else None."""
    try:
        raw = response.read(4096)
        value = decode(raw)
        if not isinstance(value, dict) or set(value) != {'version', 'error'}:
            return None
        if type(value['version']) is not int or value['version'] != 1:
            return None
        code = value['error']
        return code if isinstance(code, str) and _REFUSAL.match(code) else None
    except (ValueError, OSError, http.client.HTTPException):
        return None


class Transport:
    def __init__(self, bootstrap, *, secret=None, audit=None, paths=('/api/v2/',), route=None,
                 diagnostic_operation=None):
        self.host, self.port = origin(bootstrap['origin'])
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.context.load_verify_locations(cadata=bootstrap['tls_ca_pem'])
        self.secret, self.audit, self.paths = secret, audit, tuple(paths)
        self.diagnostic_operation = (diagnostic_operation if isinstance(diagnostic_operation, str)
                                     and re.fullmatch(r'[0-9a-f]{32}', diagnostic_operation) else None)
        # Explicit local diagnostic routes also use the verified transport.
        # Learned and saved LAN hints still exclude loopback.
        self.route = lan_address(route, allow_loopback=True)
        if route is not None and self.route is None:
            raise PackageError('invalid_native_route_address')
        # ``pin`` is the SPKI the client enforces; ``pin_kind`` selects leaf (legacy)
        # or issuer (intermediate) pinning. ``observed_pin``/``observed_issuer_pin``
        # are the SPKIs observed on the last handshake.
        self.pin, self.pin_kind, self.observed_pin, self.observed_issuer_pin = None, None, None, None

    def _peer_spkis(self, connection):
        """Return (leaf_spki_sha256, issuer_spki_sha256) for the served chain.

        Use the verified path so additional certificates supplied by the peer
        cannot influence issuer pinning.
        """
        sock = connection.sock
        if isinstance(sock, ssl.SSLSocket) and hasattr(sock, 'get_verified_chain'):
            chain = sock.get_verified_chain()
        else:  # Python < 3.13 or a test double: only the leaf is available.
            chain = [sock.getpeercert(binary_form=True)]
        leaf = sha(certificate_spki(chain[0]))
        issuer = sha(certificate_spki(chain[1])) if len(chain) > 1 else None
        return leaf, issuer

    def open_https(self, *, timeout=None):
        """Open a TLS socket for the canonical origin and verify its current pin."""
        connection = http.client.HTTPSConnection(self.host, self.port, context=self.context,
                                                 timeout=timeout if timeout is not None else (3 if self.route else 15))
        if self.route:
            if not self.pin:
                raise PackageError('trusted_route_requires_pin')
            # Override TCP only. HTTPSConnection retains the signed hostname
            # for certificate validation and the HTTP Host header.
            connection._create_connection = lambda _, deadline, source_address: socket.create_connection(
                (self.route, self.port), deadline, source_address)
        try:
            connection.connect()
            observed_leaf, observed_issuer = self._peer_spkis(connection)
            self.observed_pin, self.observed_issuer_pin = observed_leaf, observed_issuer
            if self.pin is not None:
                expected = observed_leaf if self.pin_kind == 'leaf' else observed_issuer
                if expected is None or expected != self.pin:
                    raise PackageError('tls_publisher_pin_refused')
            if self.route:
                connection.sock.settimeout(15 if timeout is None else timeout)
            return connection
        except BaseException:
            connection.close()
            raise

    @contextmanager
    def response(self, path, *, body=None, headers=None, authenticated=True, timeout=None):
        if not any(path.startswith(prefix) for prefix in self.paths) or '\r' in path or '\n' in path:
            raise PackageError('invalid_native_route')
        request_headers = {'Accept': 'application/json', 'Accept-Encoding': 'identity'}
        request_headers.update(headers or {})
        if self.diagnostic_operation and path.startswith('/api/page/native/'):
            request_headers['X-Kiosk-Diagnostic-Operation'] = self.diagnostic_operation
        if authenticated:
            if not self.secret:
                raise PackageError('enrollment_required')
            request_headers['Authorization'] = 'Bearer ' + self.secret
        payload = None if body is None else encode(body)
        if payload is not None:
            request_headers['Content-Type'] = 'application/json'
        connection, response = None, None
        try:
            connection = self.open_https(timeout=timeout)
            connection.request('GET' if body is None else 'POST', path, body=payload, headers=request_headers)
            response = connection.getresponse()
            if self.audit:
                self.audit({'method': 'GET' if body is None else 'POST', 'path': path,
                            'status': response.status, 'range': request_headers.get('Range'),
                            'etag': response.getheader('ETag'), 'content_range': response.getheader('Content-Range'),
                            'length': response.getheader('Content-Length'), 'tls_spki_sha256': self.observed_pin,
                            'tls_issuer_spki_sha256': self.observed_issuer_pin})
            if 300 <= response.status < 400:
                raise TransportError('redirect_refused', response.status)
            if response.getheader('Content-Encoding', 'identity') != 'identity':
                raise TransportError('encoding_refused', response.status)
            for name in ('Content-Length', 'ETag', 'Content-Range', 'Content-Encoding'):
                if sum(key.lower() == name.lower() for key, _ in response.getheaders()) > 1:
                    raise TransportError('duplicate_header_refused', response.status)
            yield response
        except (OSError, http.client.HTTPException):
            raise TransportError('network_unavailable') from None
        finally:
            if response:
                response.close()
            if connection:
                connection.close()

    def json(self, path, *, body=None, authenticated=True, allowed=(200,)):
        with self.response(path, body=body, authenticated=authenticated) as response:
            if response.status not in allowed:
                reason = refusal_reason(response)
                raise TransportError(reason or 'native_http_refused', response.status,
                                     response.getheader('Retry-After', DEFAULT_RETRY_SECONDS))
            if response.getheader('Content-Type', '').split(';')[0] != 'application/json':
                raise TransportError('json_content_type_refused', response.status)
            value = decode(response.read(2 * 1024 * 1024 + 1))
            return value

    def diagnostics(self, events):
        if not self.pin:
            raise PackageError('diagnostic_transport_requires_pin')
        with self.response('/api/v2/client/diagnostics', body={'events': events}, timeout=2) as response:
            if response.status != 200:
                raise TransportError('diagnostic_upload_refused', response.status)
            if response.getheader('Content-Type', '').split(';')[0] != 'application/json':
                raise TransportError('json_content_type_refused', response.status)
            data = response.read(4097)
            if len(data) > 4096:
                raise TransportError('diagnostic_response_size', response.status)
            return decode(data)
