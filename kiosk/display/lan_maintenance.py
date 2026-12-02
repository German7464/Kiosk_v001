"""Resolve an enrolled co-hosted Maintenance origin over its current LAN route."""
from ipaddress import IPv4Address, IPv4Network
import ssl
import threading
import time
from urllib.parse import urlsplit

from kiosk.delivery.protocol import decode, encode, sha
from kiosk.discovery import search as search_lan
from kiosk.publication.exporter import PackageError
from .delivery_authority import PrivateState
from .delivery_transport import Transport


PRIVATE_LAN = tuple(IPv4Network(value) for value in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
TRUST_PATH = '/api/v2/group/trust'


def private_address(value):
    try:
        address = IPv4Address(value)
    except (TypeError, ValueError):
        return None
    return str(address) if isinstance(value, str) and any(address in net for net in PRIVATE_LAN) else None


def ca_identity(value):
    if not isinstance(value, str) or value.count('-----BEGIN CERTIFICATE-----') != 1:
        return None
    try:
        return ssl.PEM_cert_to_DER_cert(value)
    except ValueError:
        return None


class MaintenanceRoute:
    """Change the TCP destination while retaining the exact HTTPS authority."""

    def __init__(self, private, origin, ca):
        self.private, self.origin, self.ca = private, origin, ca
        self.host = urlsplit(origin).hostname
        self.endpoint = origin if urlsplit(origin).port is not None else origin + ':443'
        self.lock = threading.Lock()
        self.selected = None
        self.scope = None
        self.checked = 0

    @classmethod
    def enrolled(cls, private, origin, ca, native=None):
        route = cls(private, origin, ca)
        return route if route._scope(native or PrivateState(private)) else None

    def _scope(self, native):
        data = native.data
        anchor, binding = data.get('bootstrap') or {}, data.get('binding') or {}
        trust, credential = data.get('trust') or {}, data.get('credential') or {}
        if (not self.host or not private_address(self.host)
                or urlsplit(anchor.get('origin') or '').hostname != self.host
                or not binding or not data.get('secret') or data.get('revoked')
                or credential.get('state') != 'approved'
                or credential.get('device_id') != binding.get('device_id')
                or trust.get('pin_kind') != 'issuer' or not trust.get('tls_pin')):
            return None
        maintenance_ca = ca_identity(self.ca)
        if maintenance_ca is None or maintenance_ca != ca_identity(anchor.get('tls_ca_pem')):
            return None
        site = data.get('site_profile')
        if site is not None and site != {'group': anchor.get('group_id'), 'content_origin': anchor.get('origin'),
                                         'maintenance_origin': self.origin, 'maintenance_ca': self.ca}:
            return None
        return sha(encode({'bootstrap': anchor, 'binding': binding}))

    def _transport(self, native, address, **options):
        transport = Transport({'origin': self.endpoint, 'tls_ca_pem': self.ca}, route=address, **options)
        transport.pin = native.data['trust']['tls_pin']
        transport.pin_kind = 'issuer'
        return transport

    def _peer_verified(self, native, address):
        data = native.data
        transport = Transport(data['bootstrap'], secret=data['secret'], paths=(TRUST_PATH,), route=address)
        transport.pin, transport.pin_kind = data['trust']['tls_pin'], 'issuer'
        with transport.response(TRUST_PATH, timeout=2) as response:
            if response.status != 200 or response.getheader('Content-Type', '').split(';', 1)[0] != 'application/json':
                raise PackageError('maintenance_route_group_refused')
            envelope = decode(response.read(16385))
        native.verify_trust(envelope, transport.observed_pin, transport.observed_issuer_pin, persist=False)

    def _open(self, native, scope):
        now = native.now()
        data = native.data
        expiry = data['credential'].get('expires_at')
        if type(expiry) is not int or now >= expiry or now >= data['trust'].get('expires_at', 0):
            raise PackageError('maintenance_route_authority_expired')
        tried = set()
        cached = (self.selected,) if self.scope == scope and time.monotonic() - self.checked < 30 else ()
        for address in (*cached, None):
            if address in tried:
                continue
            tried.add(address)
            try:
                return address, self._transport(native, address).open_https(timeout=2)
            except (OSError, PackageError):
                continue

        hint = data.get('lan_route') or {}
        saved = private_address(hint.get('address')) if hint.get('scope') == scope else None
        candidates = [saved] if saved else []
        try:
            candidates.extend(search_lan(threading.Event(), trusted_origin=data['bootstrap']['origin']))
        except OSError:
            pass
        for candidate in candidates[:4]:
            address = private_address(candidate)
            if not address or address == self.host or address in tried:
                continue
            tried.add(address)
            try:
                self._peer_verified(native, address)
                return address, self._transport(native, address).open_https(timeout=2)
            except (OSError, PackageError, ValueError):
                continue
        raise PackageError('maintenance_route_unavailable')

    def connect(self):
        """Return a verified open TLS connection without sending an HTTP request."""
        with self.lock:
            native = PrivateState(self.private)
            scope = self._scope(native)
            if scope is None:
                raise PackageError('maintenance_route_scope_refused')
            address, connection = self._open(native, scope)
            if address != self.selected or scope != self.scope or time.monotonic() - self.checked >= 30:
                self.selected, self.scope, self.checked = address, scope, time.monotonic()
            return native, address, connection

    def transport(self, **options):
        native, address, connection = self.connect()
        connection.close()
        return self._transport(native, address, **options)
