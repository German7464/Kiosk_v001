"""Authenticated HTTPS client for the content-service contract.

No verification bypass and no shared database: every call is a signed request to
the exact configured origin and is refused by the content service unless the
TLS origin, service identity, body digest, timestamp and nonce all match.
"""
from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import socket
import ssl
import time
from urllib.parse import urlsplit

from flask import g, has_request_context

from kiosk.delivery.protocol import decode, encode
from .lan import LOOPBACK

MAX_RESPONSE = 8 * 1024 * 1024
MAX_ARTIFACT = 64 * 1024 * 1024


class ContentRefused(ValueError):
    def __init__(self, code, status=0):
        self.code, self.status = code, status
        super().__init__(code)


class ContentClient:
    def __init__(self, origin, ca_file, service_id, secret, *, timeout=20, route=None):
        parsed = urlsplit(origin)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.port is None:
            raise ContentRefused('content_origin_refused')
        if parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:
            raise ContentRefused('content_origin_refused')
        self.origin = origin
        self.host, self.port = parsed.hostname, parsed.port
        self.service_id = service_id
        self.secret = secret.encode('utf-8')
        self.context = ssl.create_default_context(cafile=str(ca_file))
        self.context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.timeout = timeout
        if route not in (None, LOOPBACK):
            raise ContentRefused('content_route_refused')
        self.route = route

    def _request(self, method, path, payload=None, *, headers=None, allow_fenced=False,
                 binary=False, limit=None, timeout=None):
        body = b'' if payload is None else encode(payload)
        limit = MAX_RESPONSE if limit is None else int(limit)
        if len(body) > limit:
            raise ContentRefused('request_limit', 413)
        digest = hashlib.sha256(body).hexdigest()
        now = str(int(time.time()))
        import secrets
        nonce = secrets.token_hex(32)
        message = '\n'.join((self.service_id, method, path, now, nonce, digest))
        signature = hmac.new(self.secret, message.encode('utf-8'), hashlib.sha256).hexdigest()
        headers = dict(headers or {})
        headers.update({
            'Accept': 'application/json', 'Accept-Encoding': 'identity',
            'X-Kiosk-Service-Id': self.service_id, 'X-Kiosk-Time': now,
            'X-Kiosk-Nonce': nonce, 'X-Kiosk-Body-SHA256': digest,
            'X-Kiosk-Signature': signature,
        })
        if payload is not None:
            headers['Content-Type'] = 'application/json'
        if has_request_context() and getattr(g, 'diagnostic_operation', None):
            headers['X-Kiosk-Diagnostic-Operation'] = g.diagnostic_operation
        connection = http.client.HTTPSConnection(self.host, self.port, context=self.context,
                                                 timeout=self.timeout if timeout is None else timeout)
        if self.route:
            connection._create_connection = lambda _, timeout, source_address: socket.create_connection(
                (self.route, self.port), timeout, source_address)
        try:
            connection.request(method, path, body=body or None, headers=headers)
            response = connection.getresponse()
            data = response.read(limit + 1)
            if len(data) > limit:
                raise ContentRefused('response_limit', 413)
            if 300 <= response.status < 400:
                raise ContentRefused('redirect_refused', response.status)
            if response.status >= 400:
                code = 'content_http_refused'
                try:
                    value = decode(data)
                    if isinstance(value, dict) and isinstance(value.get('error'), str):
                        code = value['error']
                except ValueError:
                    pass
                raise ContentRefused(code, response.status)
            if binary:
                return data
            return decode(data) if data else {}
        except (OSError, http.client.HTTPException):
            raise ContentRefused('content_unavailable') from None
        finally:
            connection.close()

    # -- contract ------------------------------------------------------------
    def diagnostic_snapshot(self, group, filters, *, export=False):
        return self._request('POST', '/service/v1/diagnostics/snapshot',
                             {'group': group, 'filters': filters, 'export': export}, timeout=5)

    def send_diagnostics(self, group, events):
        return self._request('POST', '/service/v1/diagnostics/ingest',
                             {'group': group, 'events': events}, limit=32 * 1024, timeout=5)

    def session(self, user_id, chain):
        return self._request('POST', '/service/v1/session',
                             {'user_id': user_id, 'chain': chain})['secret']

    def targets(self, secret):
        return self._request('GET', '/service/v1/targets',
                             headers={'X-Kiosk-Content-Session': secret})['targets']

    def software_devices(self):
        return self._request('GET', '/service/v1/software/devices')['devices']

    def software_device(self, credential):
        return self._request('POST', '/service/v1/software/device',
                             {'credential': credential})['device']

    def device_access(self, **proof):
        return self._request('POST', '/service/v1/device-access', proof)

    def device_onboarding(self, operation, value):
        if operation not in ('review', 'approve'):
            raise ValueError('onboarding_operation_refused')
        return self._request('POST', '/service/v1/onboarding/' + operation, value)

    def drafts(self, secret):
        return self._request('GET', '/service/v1/drafts',
                             headers={'X-Kiosk-Content-Session': secret})

    def save_draft(self, secret, identity, expected_version, payload, dependencies):
        return self._request('POST', '/service/v1/draft', dict(
            secret=secret, identity=identity, expected_version=expected_version,
            payload=payload, dependencies=dependencies))

    def ready_draft(self, secret, identity, version):
        return self._request('POST', '/service/v1/draft/ready', dict(
            secret=secret, identity=identity, version=version))

    def feed(self, operation, secret, *, payload=None, identity=None):
        prefix = '/service/v1/feed'
        if operation in ('configure', 'draft', 'ready', 'uploads'):
            return self._request('POST', f'{prefix}/{operation}', dict(payload or {}, secret=secret))
        if operation in ('inbox', 'targets'):
            return self._request('GET', f'{prefix}/{operation}', headers={'X-Kiosk-Content-Session': secret})
        if not isinstance(identity, str) or not identity.isascii():
            raise ContentRefused('feed_identity_refused', 400)
        import re
        if operation == 'legacy-preview' and len(identity) <= 512 and all(
                re.fullmatch(r'[A-Za-z0-9_-][A-Za-z0-9_.-]*', part) for part in identity.split('/')):
            return self._request('GET', f'{prefix}/legacy-preview/{identity}',
                                 headers={'X-Kiosk-Content-Session': secret},
                                 binary=True, limit=MAX_ARTIFACT)
        if operation == 'preview' and re.fullmatch(r'[0-9a-f]{32}\.(jpg|jpeg|png|mp4)', identity):
            return self._request('GET', f'{prefix}/preview/{identity}',
                                 headers={'X-Kiosk-Content-Session': secret},
                                 binary=True, limit=MAX_ARTIFACT)
        if not re.fullmatch(r'[0-9a-f]{32}', identity):
            raise ContentRefused('feed_identity_refused', 400)
        upload = f'{prefix}/uploads/{identity}'
        if operation == 'write':
            return self._request('POST', upload, dict(payload, secret=secret))
        if operation == 'finish':
            return self._request('POST', upload + '/finish', {'secret': secret})
        if operation == 'status':
            return self._request('GET', upload, headers={'X-Kiosk-Content-Session': secret})
        raise ContentRefused('feed_operation_refused', 400)

    def save_settings(self, secret, expected_version, values):
        return self._request('POST', '/service/v1/settings', dict(
            secret=secret, expected_version=expected_version, values=values))

    def prepare(self, secret, selected, targets, parents):
        return self._request('POST', '/service/v1/prepare', dict(
            secret=secret, selected=selected, targets=targets, parents=parents))

    def approve(self, identity, approval, chain, receipt, acceptance_key):
        return self._request('POST', '/service/v1/approve', dict(
            id=identity, approval=approval, chain=chain, receipt=receipt,
            acceptance_key=acceptance_key))

    def status(self, identity, secret):
        return self._request('GET', f'/service/v1/status/{identity}',
                             headers={'X-Kiosk-Content-Session': secret})

    def candidate(self, identity):
        return self._request('GET', f'/service/v1/candidate/{identity}')['document']

    def history(self, secret):
        return self._request('GET', '/service/v1/history',
                             headers={'X-Kiosk-Content-Session': secret})

    def manifest(self):
        return self._request('GET', '/service/v1/manifest')['manifest']

    def fence(self, reason):
        return self._request('POST', '/service/v1/fence', {'reason': reason})

    def activate(self, generation, fence, origin):
        return self._request('POST', '/service/v1/activate',
                             {'generation': generation, 'fence': fence, 'origin': origin})

    # -- Stage 6 page publication -------------------------------------------
    def page_targets(self, secret):
        return self._request('GET', '/service/v1/page/targets',
                             headers={'X-Kiosk-Content-Session': secret})['targets']

    def page_prepare(self, secret, parents=None):
        return self._request('POST', '/service/v1/page/prepare',
                             {'secret': secret, 'parents': list(parents or [])})

    def page_candidate(self, secret, identity):
        return self._request('GET', f'/service/v1/page/candidate/{identity}',
                             headers={'X-Kiosk-Content-Session': secret})['document']

    def page_artifact(self, secret, identity, device_id, name):
        return self._request('GET', f'/service/v1/page/package/{identity}/{device_id}/{name}',
                             headers={'X-Kiosk-Content-Session': secret},
                             binary=True, limit=MAX_ARTIFACT)

    def page_approve(self, secret, identity, approval, chain, receipt, acceptance_key):
        return self._request('POST', '/service/v1/page/approve', dict(
            secret=secret, id=identity, approval=approval, chain=chain,
            receipt=receipt, acceptance_key=acceptance_key))

    def page_status(self, secret, identity):
        return self._request('GET', f'/service/v1/page/status/{identity}',
                             headers={'X-Kiosk-Content-Session': secret})

    # -- fixed Pages editor adapter ------------------------------------------
    def page_identity(self, secret):
        return self._request('GET', '/service/v1/page/whoami',
                             headers={'X-Kiosk-Content-Session': secret})

    def page_objects(self, secret):
        return self._request('GET', '/service/v1/page/objects',
                             headers={'X-Kiosk-Content-Session': secret})['objects']

    def save_page(self, secret, identity, expected_version, payload, dependencies):
        return self._request('POST', '/service/v1/page/object', dict(
            secret=secret, identity=identity, expected_version=expected_version,
            payload=payload, dependencies=dependencies))['version_number']

    def ready_page(self, secret, identity, version):
        return self._request('POST', '/service/v1/page/object/ready', dict(
            secret=secret, identity=identity, version=version))

    def page_plan(self, secret):
        return self._request('GET', '/service/v1/page/plan',
                             headers={'X-Kiosk-Content-Session': secret})['plan']

    def page_preview(self, secret, device_id, target, revision_sha256):
        return self._request('POST', '/service/v1/page/preview',
                             dict(device=device_id, target=target,
                                  revision_sha256=revision_sha256),
                             headers={'X-Kiosk-Content-Session': secret})['preview']

    def page_module_status(self, secret):
        return self._request('GET', '/service/v1/page/module/events',
                             headers={'X-Kiosk-Content-Session': secret})['module']

    def set_page_module(self, secret, expected_version, enabled):
        return self._request('POST', '/service/v1/page/module/events',
                             dict(secret=secret, expected_version=expected_version,
                                  enabled=enabled))['module']
