"""Windows first trust through the single-use, mutually confirmed onboarding relay."""
import base64
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import http.client
from ipaddress import ip_address
from pathlib import Path
import queue
import re
import secrets
import ssl
import subprocess
import threading
import time

from cryptography import x509
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from kiosk.delivery.protocol import decode, encode, fields, sha, text
from kiosk.publication import authority
from kiosk.publication.exporter import PackageError, _plain_path
from .delivery_authority import bootstrap, origin as split_origin
from .delivery_transport import Transport
from .native_crypto import b64, certificate_spki, rsa_parameters


START, ARM, POLL, EXCHANGE, FINISH = ('/api/v2/onboarding/' + action
                                 for action in ('start', 'arm', 'poll', 'exchange', 'finish'))
STATUS = '/api/v2/client/status'
PUBLIC_ROUTES = {
    START: 'version id device_id label',
    ARM: 'id round1',
    POLL: 'id',
    EXCHANGE: 'id attempt round2 round3',
}
ROUND_MAX = 8192
WIRE_MAX = 256 * 1024
REQUEST_LIFETIME = 600
PEER = 'KioskOnboardingPeer.exe'
CODE_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
LOCATOR = re.compile(r'[0-9]{2}')
SHORT_CODE = re.compile(r'[0-9]{2}[' + CODE_ALPHABET + r']{4}')
IDENTITY = re.compile(r'[0-9a-f]{32}')
TICKET = re.compile(r'[0-9a-f]{64}')
LABEL = re.compile(r'[A-Za-z0-9 ._-]{1,48}')


def _identity(value, pattern):
    if not isinstance(value, str) or pattern.fullmatch(value) is None:
        raise PackageError('onboarding_refused')
    return value


def _version(value, expected=1):
    if type(value.get('version')) is not int or value['version'] != expected:
        raise PackageError('onboarding_refused')


def join_qr_text(code, request_id):
    return 'KIOSK JOIN 2\n' + _identity(request_id, IDENTITY) + '\n' + _identity(code, SHORT_CODE)


def _leaf_hostname(payload, host):
    """Match the exact selected address against the provisional leaf SAN."""
    certificate = x509.load_der_x509_certificate(payload)
    now = datetime.now(timezone.utc)
    if not certificate.not_valid_before_utc <= now < certificate.not_valid_after_utc:
        raise PackageError('onboarding_tls_refused')
    alt = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    try:
        address = ip_address(host)
    except ValueError:
        matched = host.lower() in [item.lower() for item in alt.get_values_for_type(x509.DNSName)]
    else:
        matched = address in alt.get_values_for_type(x509.IPAddress)
    if not matched:
        raise PackageError('onboarding_tls_refused')


class Relay:
    """Fixed public routes before trust. Cookie, credentials and redirects are absent."""
    def __init__(self, address):
        self.host, self.port = split_origin(address)
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.tls.minimum_version = ssl.TLSVersion.TLSv1_2
        # The authenticated bundle supplies the CA only after PAKE. This local
        # context is restricted to fixed public transcript routes and one leaf.
        self.tls.check_hostname = False
        self.tls.verify_mode = ssl.CERT_NONE
        self.leaf = self.spki = None

    def post(self, path, body):
        fields(body, PUBLIC_ROUTES[path])
        connection = http.client.HTTPSConnection(self.host, self.port, context=self.tls, timeout=4)
        try:
            connection.connect()
            leaf = connection.sock.getpeercert(binary_form=True)
            _leaf_hostname(leaf, self.host)
            if self.leaf is not None and self.leaf != sha(leaf):
                raise PackageError('onboarding_tls_refused')
            self.leaf, self.spki = sha(leaf), sha(certificate_spki(leaf))
            connection.request('POST', path, body=encode(body), headers={
                'Content-Type': 'application/json', 'Accept': 'application/json',
                'Accept-Encoding': 'identity'})
            with connection.getresponse() as response:
                if response.status == 403:
                    raise PackageError('onboarding_code_refused')
                if response.status in (404, 410):
                    raise PackageError('onboarding_expired')
                if (response.status not in (200, 202, 429)
                        or response.getheader('Content-Type', '').split(';', 1)[0] != 'application/json'
                        or response.getheader('Content-Encoding', 'identity') != 'identity'):
                    raise PackageError('onboarding_refused')
                raw = response.read(WIRE_MAX + 1)
                if len(raw) > WIRE_MAX:
                    raise PackageError('onboarding_refused')
                result = decode(raw)
                if response.status == 429:
                    if path == START and result == {'version': 1, 'error': 'onboarding_slots_full'}:
                        raise PackageError('onboarding_slots_full')
                    raise PackageError('onboarding_refused')
                return result
        except (OSError, http.client.HTTPException, x509.ExtensionNotFound):
            raise PackageError('onboarding_tls_refused') from None
        finally:
            connection.close()


class Peer:
    """One bounded pipe to the pinned Windows J-PAKE library helper."""
    def __init__(self, path, context, password, stop):
        self.path, self.context, self.password, self.stop = path, context, password, stop
        self.process = None
        self.outputs = queue.Queue(maxsize=4)

    def __enter__(self):
        try:
            plain = _plain_path(self.path.parent, self.path.name)
            _plain_path(self.path.parent, 'BouncyCastle.Cryptography.dll')
            self.process = subprocess.Popen([str(plain)], cwd=str(plain.parent), stdin=subprocess.PIPE,
                                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            threading.Thread(target=self._read, daemon=True).start()
            self.write('target', self.context, self.password)
            self.password = None
            return self
        except (OSError, ValueError):
            self.__exit__()
            raise PackageError('onboarding_peer_unavailable') from None

    def _read(self):
        try:
            for _ in range(4):
                line = self.process.stdout.readline(ROUND_MAX + 2)
                if not line.endswith(b'\n') or len(line) > ROUND_MAX + 2:
                    self.outputs.put(None)
                    return
                self.outputs.put(line.rstrip(b'\r\n').decode('ascii', errors='strict'))
        except (OSError, UnicodeError, ValueError):
            self.outputs.put(None)

    def write(self, *values):
        try:
            data = ''.join(value + '\n' for value in values).encode('ascii')
            self.process.stdin.write(data)
            self.process.stdin.flush()
        except (OSError, UnicodeError, ValueError):
            raise PackageError('onboarding_refused') from None

    def read(self, remote_count=None):
        deadline = time.monotonic() + 8
        while not self.stop.is_set() and time.monotonic() < deadline:
            try:
                value = self.outputs.get(timeout=.1)
            except queue.Empty:
                continue
            if value is None:
                raise PackageError('onboarding_code_refused')
            return _round(value, 'target:' + self.context, remote_count) if remote_count else value
        raise PackageError('onboarding_cancelled' if self.stop.is_set() else 'onboarding_peer_unavailable')

    def __exit__(self, *_):
        self.password = None
        if self.process is None:
            return
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=2)
        self.process.stdin.close()
        self.process.stdout.close()


def _round(value, sender, count):
    if not isinstance(value, str) or len(value) > ROUND_MAX:
        raise PackageError('onboarding_refused')
    parts = value.split(',')
    if len(parts) != count or parts[0] != sender or any(
            re.fullmatch(r'0|-?[1-9][0-9]{0,924}', item) is None for item in parts[1:]):
        raise PackageError('onboarding_refused')
    return value


def _strict_origin(address, anchor, spki):
    transport = Transport(anchor, paths=(STATUS,))
    transport.pin = spki
    transport.pin_kind = 'leaf'
    with transport.response(STATUS, authenticated=False) as response:
        if response.status != 401 or anchor['origin'] != address:
            raise PackageError('onboarding_tls_refused')
        try:
            moment = parsedate_to_datetime(response.getheader('Date'))
            if moment.tzinfo is None:
                raise ValueError()
            server_utc = int(moment.timestamp())
        except (ValueError, TypeError, OverflowError):
            raise PackageError('time_confirmation_required') from None
    if abs(server_utc - time.time()) > 60:
        raise PackageError('time_confirmation_required')
    return server_utc


def validate_bundle(raw, *, address, request_id, device_id, expected_group, deadline):
    value = decode(raw)
    fields(value, 'version id device_id group expires bootstrap maintenance_origin maintenance_ca '
                  'publisher_root ticket modes login')
    _version(value)
    now = int(time.time())
    if (value['id'] != request_id or value['device_id'] != device_id
            or type(value['expires']) is not int or not now < value['expires'] <= deadline):
        raise PackageError('onboarding_refused')
    group = text(value['group'])
    anchor = bootstrap(value['bootstrap'], now)
    if (group != expected_group or anchor['origin'] != address or anchor['group_id'] != group
            or len(encode(anchor)) > 16384):
        raise PackageError('onboarding_refused')
    _identity(value['ticket'], TICKET)
    authority.origin(value['maintenance_origin'])
    ca = value['maintenance_ca']
    if not isinstance(ca, str) or not 1 <= len(ca) <= 65536 or not ca.isascii():
        raise PackageError('onboarding_refused')
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    tls.load_verify_locations(cadata=ca)

    publisher = value['publisher_root']
    fields(publisher, 'root_spki root_sha256 group_id origin')
    raw_root = b64(publisher['root_spki'], 1024)
    rsa_parameters(raw_root)
    if (publisher['root_sha256'] != sha(raw_root)
            or publisher['group_id'] != group or publisher['origin'] != address):
        raise PackageError('onboarding_refused')

    modes = value['modes']
    if (not isinstance(modes, list) or len(modes) > 2
            or any(mode not in ('kiosk', 'tv') for mode in modes)
            or len(set(modes)) != len(modes)):
        raise PackageError('onboarding_refused')
    login = value['login']
    if login is not None:
        fields(login, 'name ticket')
        name = login['name']
        if (not isinstance(name, str) or not 1 <= len(name) <= 128
                or any(ord(char) < 32 or ord(char) == 127 for char in name)):
            raise PackageError('onboarding_refused')
        _identity(login['ticket'], TICKET)
    if not modes and login is None:
        raise PackageError('onboarding_refused')
    return value


def join(address, label, peer_path, stop, show):
    """Return one authenticated, normally verified bootstrap or refuse the request."""
    _identity(label, LABEL)
    request_id, device_id = secrets.token_hex(16), secrets.token_hex(16)
    if stop.is_set():
        raise PackageError('onboarding_cancelled')
    relay = Relay(address)
    reserved = relay.post(START, {'version': 2, 'id': request_id, 'device_id': device_id, 'label': label})
    fields(reserved, 'version state locator group expires interval')
    _version(reserved, 2)
    locator = _identity(reserved['locator'], LOCATOR)
    group = text(reserved['group'])
    now = int(time.time())
    deadline = reserved['expires']
    if (reserved['state'] != 'reserved' or type(deadline) is not int
            or not now < deadline <= now + REQUEST_LIFETIME
            or type(reserved['interval']) is not int or reserved['interval'] != 3):
        raise PackageError('onboarding_refused')
    local_deadline = time.monotonic() + deadline - now
    password = ''.join(secrets.choice(CODE_ALPHABET) for _ in range(4))
    context = sha('\n'.join(('kiosk-onboarding-v2', request_id, device_id, locator, label, group))
                  .encode('utf-8'))
    remote = 'approver:' + context
    try:
        with Peer(peer_path, context, password, stop) as peer:
            first = peer.read(7)
            if stop.is_set():
                raise PackageError('onboarding_cancelled')
            if time.monotonic() >= local_deadline:
                raise PackageError('onboarding_expired')
            armed = relay.post(ARM, {'id': request_id, 'round1': first})
            if (armed != {'version': 2, 'state': 'pending', 'expires': deadline, 'interval': 3}
                    or type(armed['expires']) is not int or type(armed['interval']) is not int):
                raise PackageError('onboarding_refused')
            if stop.is_set():
                raise PackageError('onboarding_cancelled')
            if time.monotonic() >= local_deadline:
                raise PackageError('onboarding_expired')
            show(locator + password, request_id)
            password = None
            while not stop.wait(3):
                if time.monotonic() >= local_deadline or time.time() >= deadline:
                    break
                incoming = relay.post(POLL, {'id': request_id})
                _version(incoming)
                if incoming['state'] == 'pending':
                    fields(incoming, 'version state')
                    continue
                fields(incoming, 'version state attempt round1 round2')
                if incoming['state'] != 'exchange':
                    raise PackageError('onboarding_refused')
                attempt = _identity(incoming['attempt'], IDENTITY)
                # A participant consumes at most one peer round 1 and round 2.
                # Failure exits the whole request and a retry gets a fresh code.
                peer.write(_round(incoming['round1'], remote, 7))
                second = peer.read(4)
                peer.write(_round(incoming['round2'], remote, 4))
                third = peer.read(2)
                if stop.is_set() or time.monotonic() >= local_deadline or time.time() >= deadline:
                    break
                result = relay.post(EXCHANGE, {'id': request_id, 'attempt': attempt,
                                               'round2': second, 'round3': third})
                fields(result, 'version round3 nonce bundle')
                _version(result)
                peer.write(_round(result['round3'], remote, 2))
                key_material = b64(peer.read(), 384)
                if not key_material or peer.process.wait(timeout=2) != 0:
                    raise PackageError('onboarding_code_refused')
                key = HKDF(algorithm=hashes.SHA256(), length=32, salt=bytes.fromhex(context),
                           info=b'kiosk-onboarding-v1').derive(key_material)
                nonce = b64(result['nonce'], 12)
                if len(nonce) != 12:
                    raise PackageError('onboarding_refused')
                raw = AESGCM(key).decrypt(nonce, b64(result['bundle'], WIRE_MAX), context.encode('ascii'))
                bundle = validate_bundle(raw, address=address, request_id=request_id,
                                         device_id=device_id, expected_group=group, deadline=deadline)
                confirmed = _strict_origin(address, bundle['bootstrap'], relay.spki)
                if stop.is_set() or time.monotonic() >= local_deadline:
                    break
                return bundle, confirmed
    except (InvalidTag, subprocess.TimeoutExpired):
        raise PackageError('onboarding_code_refused') from None
    raise PackageError('onboarding_cancelled' if stop.is_set() else 'onboarding_expired')
