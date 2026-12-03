"""Trusted Maintenance web service: login, QR/code approval, switching, publication.

Separate process, database, secrets, cookie scope and origin from the content
service. Reviewer private keys live here. The content service is only reachable
through the authenticated HTTPS contract in ``content.py``; there is no shared live
database or localhost trust shortcut in either Combined or Separated placement.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections import OrderedDict
from functools import wraps
from pathlib import Path
from threading import Lock
from urllib.parse import quote

import base64

from flask import (Flask, Response, abort, current_app, g, jsonify, render_template, request,
                   send_from_directory, session, url_for)
from jinja2 import ChoiceLoader, FileSystemLoader

from kiosk.core.request_security import AuthenticationLimiter
from kiosk.delivery.protocol import DeliveryError, decode, encode, fields, sha, text
from kiosk.diagnostics import request_refusal
from kiosk.display.qr_pairing import qr_png_bytes
from . import accounts, authority as authority_module, cycle, keystore, permissions, review as review_module, sessions
from .content import ContentClient, ContentRefused
from . import device_access
from .store import MaintenanceError, MaintenanceStore
from kiosk.publication import authority as publisher_authority
from kiosk.publication.page_release import PAGE_ENTRYPOINT

MAX_JSON = 1024 * 1024
PAGE_ASSET_FILES = {
    'css/base.css': 'css/base.css',
    'css/page_grid.css': 'css/page_grid.css',
    'css/page_library.css': 'css/page_library.css',
    'css/page_display.css': 'css/page_display.css',
    'js/admin_flash.js': 'js/admin_flash.js',
    'js/page_grid.js': 'js/page_grid.js',
    'js/page_library.js': 'js/page_library.js',
    'js/page_display.js': 'js/page_display.js',
    'js/page_target_preview.js': 'js/page_target_preview.js',
}
EXEMPT_CSRF = {'service.page', 'service.health', 'service.relocate_redeem', 'service.tls_renew',
               'service.page_native_open', 'service.page_native_package',
               'service.page_native_approve', 'service.page_editor_open',
               'service.software_offer', 'service.software_report', 'device_access.native'}
NATIVE_TICKET_SECONDS = 5 * 60
MAX_NATIVE_TICKETS = 64
MAX_NATIVE_TICKETS_USER = 8
NATIVE_TICKET_SCHEMA = '''
CREATE TABLE IF NOT EXISTS page_native_tickets (
    token_sha256 TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    parents BLOB NOT NULL,
    created INTEGER NOT NULL,
    expires INTEGER NOT NULL,
    state TEXT NOT NULL,
    device_id TEXT,
    chain BLOB,
    chain_sha256 TEXT,
    plan_id TEXT,
    approval_sha256 TEXT,
    receipt BLOB,
    acceptance_key TEXT,
    distribution BLOB,
    updated INTEGER NOT NULL
);
'''
EDITOR_TICKET_SECONDS = 5 * 60
MAX_EDITOR_TICKETS = 64
MAX_EDITOR_TICKETS_USER = 8
EDITOR_PURPOSE = 'pages-editor'
EDITOR_TICKET_SCHEMA = '''
CREATE TABLE IF NOT EXISTS page_editor_tickets (
    token_sha256 TEXT PRIMARY KEY,
    session_id TEXT NOT NULL UNIQUE,
    user_id TEXT NOT NULL,
    group_id TEXT NOT NULL,
    purpose TEXT NOT NULL,
    created INTEGER NOT NULL,
    expires INTEGER NOT NULL,
    state TEXT NOT NULL,
    reason TEXT,
    device_id TEXT,
    chain BLOB,
    chain_sha256 TEXT,
    opened INTEGER,
    updated INTEGER NOT NULL
);
'''


def _now():
    return int(current_app.extensions['maintenance_clock']())


def _store():
    return current_app.extensions['maintenance_store']


def _authority():
    return current_app.extensions['maintenance_authority']


def _content():
    return current_app.extensions['maintenance_content']


def csrf_token():
    token = session.get('csrf_token')
    if not isinstance(token, str) or len(token) != 64 or not token.isascii():
        token = secrets.token_hex(32)
        session['csrf_token'] = token
    return token


def body(limit=MAX_JSON):
    if request.mimetype != 'application/json':
        raise MaintenanceError('json_required', 415)
    raw = request.get_data(cache=True)
    if len(raw) > limit:
        raise MaintenanceError('request_limit', 413)
    return decode(raw)


def _json_list(value):
    import json
    if isinstance(value, bytes):
        value = value.decode('utf-8')
    result = json.loads(value)
    if not isinstance(result, list):
        raise MaintenanceError('review_targets_refused', 409)
    return result


def terminal_id():
    value = getattr(g, 'terminal', None)
    if value:
        return value
    value = request.cookies.get('maintenance_terminal', '')
    if not (isinstance(value, str) and len(value) == 32 and value.isascii()):
        value = secrets.token_hex(16)
        g.new_terminal = True
    g.terminal = value
    return value


def session_row(*, touch=True):
    row = getattr(g, 'session_row', None)
    if row is not None:
        return row
    secret = session.get('maintenance_secret')
    if not isinstance(secret, str):
        raise MaintenanceError('session_required', 401)
    with _store().connection() as db:
        row = sessions.lookup(_store(), db, secret, touch=touch)
        device_access.check_session(db, row)
    g.session_row = row
    g.session_secret = secret
    return row


def require(permission=None, *, trusted=True, group=None, touch=True):
    row = session_row(touch=touch)
    if row['state'] != 'active':
        raise MaintenanceError('session_locked', 403)
    if trusted and not row['trusted']:
        raise MaintenanceError('trusted_session_required', 403)
    if permission is not None:
        with _store().connection() as db:
            permissions.require(db, row['user_id'], permission, group)
        issuer = current_app.extensions.get('maintenance_tls_authority')
        if issuer is not None and permission != permissions.SERVICE_RELOCATE:
            issuer.require_current()
        if permission != permissions.SERVICE_RELOCATE:
            from .authority_delivery import pending
            if pending(_store()):
                raise MaintenanceError('authority_delivery_pending', 503)
    return row


def _native_token():
    header = request.headers.get('Authorization', '')
    if not header.startswith('Bearer '):
        raise MaintenanceError('native_credential_required', 401)
    token = header[7:]
    if (len(token) != 64 or not token.isascii()
            or any(char not in '0123456789abcdef' for char in token)):
        raise MaintenanceError('native_credential_required', 401)
    return token


def _native_token_sha(token):
    return hashlib.sha256(token.encode('ascii')).hexdigest()


def _native_ticket(db, token, now):
    digest = _native_token_sha(token)
    row = db.execute('SELECT * FROM page_native_tickets WHERE token_sha256=?',
                     (digest,)).fetchone()
    if row is not None:
        if row['expires'] <= now:
            raise MaintenanceError('native_ticket_expired', 410)
        return row
    raise MaintenanceError('native_ticket_required', 401)


def _publication_session(db, ticket, now, *, account_feed=False):
    row = db.execute('SELECT * FROM sessions WHERE id=?',
                     (ticket['session_id'],)).fetchone()
    if (row is None or row['state'] != 'active' or row['user_id'] != ticket['user_id']
            or sessions._invalid(db, row, now) is not None
            or not sessions._ancestors_valid(db, row, now)):
        raise MaintenanceError('session_required' if account_feed else 'native_session_required', 401)
    device_access.check_session(db, row)
    if not row['trusted'] and not (account_feed and row['auth_method'] == 'password'):
        raise MaintenanceError('trusted_session_required', 403)
    permissions.require(db, ticket['user_id'], permissions.CONTENT_PUBLISH,
                        _authority().group_id)
    # Preserve the existing browser require() authority gates for native work.
    issuer = current_app.extensions.get('maintenance_tls_authority')
    if issuer is not None:
        issuer.require_current()
    from .authority_delivery import pending
    if pending(_store()):
        raise MaintenanceError('authority_delivery_pending', 503)
    return row


def _native_session(db, ticket, now):
    return _publication_session(db, ticket, now)


def _native_parents(value):
    if not isinstance(value, list) or len(value) > 32:
        raise MaintenanceError('page_release_parent_limit', 400)
    result = []
    for item in value:
        if (not isinstance(item, str) or len(item) != 64 or not item.isascii()
                or any(char not in '0123456789abcdef' for char in item)):
            raise MaintenanceError('page_release_parent_limit', 400)
        result.append(item)
    if len(set(result)) != len(result):
        raise MaintenanceError('page_release_parent_ambiguity', 409)
    return result


def _revoke_editor_ticket(db, ticket, now, state='revoked', reason='editor_ticket_refused'):
    db.execute('UPDATE page_editor_tickets SET state=?,reason=?,updated=? '
               'WHERE token_sha256=?', (state, reason, now, ticket['token_sha256']))
    # Revocation must survive the refusal that follows it: callers raise inside
    # the same write transaction, whose context manager would roll the update
    # back. Commit the toxic state before the caller raises.
    db.commit()
    current_app.extensions['maintenance_content_sessions'].pop(ticket['session_id'], None)


def _editor_ticket(db, token, now):
    row = db.execute('SELECT * FROM page_editor_tickets WHERE token_sha256=?',
                     (_native_token_sha(token),)).fetchone()
    if row is None:
        raise MaintenanceError('editor_ticket_required', 401)
    if row['purpose'] != EDITOR_PURPOSE:
        raise MaintenanceError('editor_ticket_refused', 403)
    if row['state'] == 'opened':
        raise MaintenanceError('editor_ticket_consumed', 409)
    if row['state'] in ('expired', 'revoked'):
        raise MaintenanceError('editor_ticket_unavailable', 410)
    if row['state'] != 'issued':
        raise MaintenanceError('editor_ticket_unavailable', 410)
    if row['expires'] <= now:
        _revoke_editor_ticket(db, row, now, 'expired', 'editor_ticket_expired')
        raise MaintenanceError('editor_ticket_expired', 410)
    return row


def _editor_session(db, ticket, now):
    row = db.execute('SELECT * FROM sessions WHERE id=?',
                     (ticket['session_id'],)).fetchone()
    if (row is None or row['user_id'] != ticket['user_id']
            or ticket['group_id'] != _authority().group_id
            or row['state'] != 'active'
            or sessions._invalid(db, row, now) is not None
            or not sessions._ancestors_valid(db, row, now)):
        raise MaintenanceError('editor_session_required', 401)
    device_access.check_session(db, row)
    if not row['trusted']:
        raise MaintenanceError('editor_trusted_session_required', 403)
    if permissions.CONTENT_EDIT not in permissions.permissions_for(
            db, ticket['user_id'], _authority().group_id):
        raise MaintenanceError('editor_permission_required', 403)
    issuer = current_app.extensions.get('maintenance_tls_authority')
    if issuer is not None:
        issuer.require_current()
    from .authority_delivery import pending
    if pending(_store()):
        raise MaintenanceError('editor_session_required', 503)
    return row


def _editor_chain(db, row, now):
    ticket = db.execute("SELECT * FROM page_editor_tickets WHERE session_id=? "
                        "AND state='opened' ORDER BY opened DESC LIMIT 1",
                        (row['id'],)).fetchone()
    if ticket is None:
        return None
    try:
        live = _editor_session(db, ticket, now)
        if ticket['expires'] <= now:
            raise MaintenanceError('editor_ticket_expired', 410)
        try:
            chain = _json_list(ticket['chain'])
            _, current, grant, signer = _publisher_chain(db, chain, live['user_id'])
        except MaintenanceError:
            raise MaintenanceError('editor_chain_refused', 403) from None
        device_id = publisher_authority.key_id(signer)
        if ticket['device_id'] != device_id:
            raise MaintenanceError('editor_ticket_bound', 409)
        if (grant['user_id'] != live['user_id']
                or grant['group_id'] != _authority().group_id
                or grant['origin'] != _authority().origin):
            raise MaintenanceError('editor_scope_refused', 403)
        scope = grant.get('scope')
        if scope is not None and ('edit' not in scope['permissions']
                                  or _authority().group_id not in scope['groups']):
            raise MaintenanceError('editor_scope_refused', 403)
        return chain
    except MaintenanceError as error:
        _revoke_editor_ticket(db, ticket, now, 'revoked',
                              error.code if error.code.startswith('editor_')
                              else 'editor_chain_refused')
        raise


def _editor_status(db, row, now):
    ticket = db.execute('SELECT * FROM page_editor_tickets WHERE session_id=? '
                        'ORDER BY created DESC LIMIT 1', (row['id'],)).fetchone()
    if ticket is None:
        return 'missing', None
    if ticket['state'] == 'opened':
        try:
            if _editor_chain(db, row, now) is not None:
                return 'opened', None
        except MaintenanceError as error:
            return 'revoked', error.code
        return 'revoked', 'editor_ticket_refused'
    if ticket['state'] == 'issued':
        if ticket['expires'] <= now:
            _revoke_editor_ticket(db, ticket, now, 'expired', 'editor_ticket_expired')
            return 'expired', 'editor_ticket_expired'
        try:
            _editor_session(db, ticket, now)
        except MaintenanceError as error:
            _revoke_editor_ticket(db, ticket, now, 'revoked', error.code)
            return 'revoked', error.code
        return 'issued', None
    if ticket['state'] == 'expired':
        return 'expired', ticket['reason'] or 'editor_ticket_expired'
    if ticket['state'] == 'revoked':
        return 'revoked', ticket['reason'] or 'editor_ticket_refused'
    return 'revoked', 'editor_ticket_refused'


def _publisher_chain(db, chain, user_id):
    """Verify a native chain and leaf possession against the independent root."""
    row = db.execute('SELECT * FROM publisher_policy').fetchone()
    if row is None:
        raise MaintenanceError('publisher_policy_missing', 503)
    envelope = decode(bytes(row['envelope']))
    now = _now()
    try:
        current = publisher_authority.policy(
            envelope, _authority().root, _authority().group_id,
            _authority().origin, now, floor=row['version'])
        grant, signer = publisher_authority.permission(
            chain, _authority().root, current, now)
    except (TypeError, KeyError, ValueError):
        raise MaintenanceError('native_chain_refused', 403) from None
    if grant['user_id'] != user_id:
        raise MaintenanceError('native_user_refused', 403)
    return envelope, current, grant, signer


def _guard(function):
    @wraps(function)
    def call(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except MaintenanceError as error:
            request_refusal(error.code)
            response = jsonify(version=1, error=error.code)
            response.status_code = error.status
        except DeliveryError as error:
            response = jsonify(version=1, error=error.code)
            response.status_code = getattr(error, 'status', 400) or 400
        except ContentRefused as error:
            request_refusal(error.code)
            response = jsonify(version=1, error=error.code, source='content')
            response.status_code = error.status or 502
        except (OSError, KeyError, ValueError, TypeError):
            response = jsonify(version=1, error='maintenance_unavailable')
            response.status_code = 503
        response.headers['Cache-Control'] = 'no-store'
        return response
    return call


def create_maintenance_app(settings):
    app = Flask('kiosk.maintenance',
                template_folder=str(Path(__file__).resolve().parent / 'templates'),
                static_folder=str(Path(__file__).resolve().parent / 'static'))
    app.config.update(settings)
    app.config.setdefault('PAGES_EDITOR_ADAPTER', True)
    app.jinja_loader = ChoiceLoader([
        app.jinja_loader,
        FileSystemLoader(str(Path(__file__).resolve().parents[1] / 'templates')),
    ])
    app.jinja_env.globals.update(csrf_token=csrf_token, t=lambda value: value,
                                 active_language='en')
    static_root = Path(__file__).resolve().parents[1] / 'static'

    def _asset_view(relative):
        def view():
            name = PAGE_ASSET_FILES.get(relative)
            if name is None:
                abort(404)
            return send_from_directory(str(static_root), name)
        return view

    for asset in PAGE_ASSET_FILES:
        app.add_url_rule('/static/' + asset,
                         endpoint='service.page_asset_' + asset.replace('/', '_').replace('.', '_'),
                         view_func=_asset_view(asset), methods=['GET'])
    if not app.config.get('SECRET_KEY'):
        raise RuntimeError('Maintenance service requires an explicit SECRET_KEY.')
    app.config['SESSION_COOKIE_NAME'] = 'maintenance_session'
    app.config['SESSION_COOKIE_SECURE'] = True
    app.config['SESSION_COOKIE_HTTPONLY'] = True
    app.config['SESSION_COOKIE_SAMESITE'] = 'Strict'
    app.config['MAX_CONTENT_LENGTH'] = MAX_JSON
    clock = app.config.get('CLOCK') or time.time
    store = MaintenanceStore(app.config['MAINTENANCE_DATABASE'], clock=clock)
    # The reviewed allowlist keeps store.py unchanged; this additive table is
    # created once through the same protected connection and contains no secret.
    with store.connection() as db:
        db.execute(NATIVE_TICKET_SCHEMA)
        db.execute(EDITOR_TICKET_SCHEMA)
        columns = {row['name'] for row in db.execute(
            'PRAGMA table_info(page_native_tickets)')}
        for name, declaration in (('receipt', 'BLOB'), ('acceptance_key', 'TEXT')):
            if name not in columns:
                db.execute('ALTER TABLE page_native_tickets ADD COLUMN '
                           + name + ' ' + declaration)
    public = decode(Path(app.config['MAINTENANCE_ROOT_PUBLIC']).read_bytes())
    policy = decode(Path(app.config['MAINTENANCE_ROOT_POLICY']).read_bytes())
    app.extensions['maintenance_clock'] = clock
    app.extensions['maintenance_store'] = store
    app.extensions['maintenance_authority'] = authority_module.MaintenanceAuthority(
        store, Path(app.config['MAINTENANCE_SECRETS_DIR']), public, policy, clock=clock)
    from .lan import local_peer_route
    placement = app.config.get('MAINTENANCE_PLACEMENT') or {}
    app.extensions['maintenance_content'] = ContentClient(
        app.config['CONTENT_ORIGIN'], app.config['CONTENT_CA_FILE'],
        app.config['CONTENT_SERVICE_ID'], app.config['CONTENT_SERVICE_SECRET'],
        route=local_peer_route(app.config, app.config['CONTENT_ORIGIN'], placement.get('mode')))
    app.extensions['maintenance_limiter'] = AuthenticationLimiter(account_limit=120,
                                                                  source_limit=600, window=60)
    app.extensions['maintenance_content_sessions'] = {}
    native_content_sessions = OrderedDict()
    native_content_lock = Lock()

    def account_feed_enabled():
        return bool(app.config.get('MVP_FEED') and app.config.get('MVP_ACCOUNT_PUBLISHING') is True)

    def account_feed_origin():
        if request.headers.get('Origin') != app.config['MAINTENANCE_ORIGIN']:
            raise MaintenanceError('trusted_origin_required', 403)

    def account_feed_grant(db, row):
        try:
            granted = _authority().grant(db, row['user_id'])
        except ValueError:
            raise MaintenanceError('publisher_authority_refused', 403) from None
        scope = granted['grant'].get('scope')
        if scope is None and row['trusted']:
            return granted
        if (scope is None or 'edit' not in scope['permissions']
                or _authority().group_id not in scope['groups']
                or db.execute('SELECT 1 FROM account_feed_publishers WHERE user_id=?',
                              (row['user_id'],)).fetchone() is None):
            raise MaintenanceError('feed_publisher_required', 403)
        return granted

    def feed_session(permission, *, touch=True):
        row = require(permission=permission, trusted=not account_feed_enabled(),
                      group=_authority().group_id, touch=touch)
        if not row['trusted']:
            if row['auth_method'] != 'password':
                raise MaintenanceError('trusted_session_required', 403)
            with store.connection(write=False) as db:
                account_feed_grant(db, row)
        return row

    def discard_editor(session_id):
        with store.connection() as db:
            db.execute('DELETE FROM page_editor_tickets WHERE session_id=?', (session_id,))
        app.extensions['maintenance_content_sessions'].pop(session_id, None)
        with native_content_lock:
            for key in tuple(native_content_sessions):
                if key[0] == session_id:
                    del native_content_sessions[key]

    if app.config.get('LAN_TLS_ROOT_SPKI'):
        from .tls import TLSAuthority
        app.extensions['maintenance_tls_authority'] = TLSAuthority(
            store, app.config['MAINTENANCE_SECRETS_DIR'], app.config['LAN_TLS_ROOT_SPKI'],
            maintenance_origin=app.config['MAINTENANCE_ORIGIN'],
            maintenance_override=app.config.get('LAN_TLS_DELEGATION_OVERRIDE'))

    placement = store.placement()
    if placement is None and app.config.get('MAINTENANCE_PLACEMENT'):
        record = app.config['MAINTENANCE_PLACEMENT']
        store.configure_placement(record['mode'], record['side'], record['node'],
                                  record['origin'],
                                  counterpart=record.get('counterpart', ''),
                                  generation=record.get('generation', 1))
    if store.schedule() is None:
        # Setup runs without a request context, so use the configured clock
        # directly rather than the request-scoped _now() helper.
        store.configure_schedule(int(clock()), int(app.config.get('MAINTENANCE_INTERVAL_DAYS', 90)))

    @app.before_request
    def protect():
        if request.endpoint == 'static' or (request.endpoint or '').startswith('service.page_asset_'):
            return None
        if not request.is_secure:
            return jsonify(version=1, error='https_required'), 403
        if request.host_url.rstrip('/') != app.config['MAINTENANCE_ORIGIN']:
            return jsonify(version=1, error='trusted_origin_required'), 403
        wait = app.extensions['maintenance_limiter'].reserve(
            request.remote_addr or 'unknown', request.endpoint or 'unknown')
        if wait:
            response = jsonify(version=1, error='request_limit')
            response.status_code = 429
            response.headers['Retry-After'] = str(wait)
            return response
        if request.endpoint not in {'device_access.native', 'service.software_offer', 'service.software_report',
                                    'service.software_file'}:
            terminal_id()
        if request.method not in ('GET', 'HEAD', 'OPTIONS') and request.endpoint not in EXEMPT_CSRF:
            expected = session.get('csrf_token')
            supplied = request.headers.get('X-CSRF-Token')
            if (not isinstance(expected, str) or not isinstance(supplied, str) or
                    len(supplied) != 64 or not supplied.isascii() or
                    not hmac.compare_digest(expected, supplied)):
                return jsonify(version=1, error='csrf_refused'), 403
        if store.fenced() and request.endpoint not in {
                'service.relocate_activate', 'service.health', 'service.page',
                'service.state', 'service.relocate_manifest', 'service.relocate_redeem'}:
            return jsonify(version=1, error='service_fenced'), 409
        return None

    @app.after_request
    def finish(response):
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers.setdefault('Content-Security-Policy', (
            "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "media-src 'self'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"))
        if getattr(g, 'new_terminal', False):
            response.set_cookie('maintenance_terminal', g.terminal, secure=True,
                                httponly=True, samesite='Strict', max_age=365 * 86400)
        return response

    @app.errorhandler(413)
    def too_large(error):
        return jsonify(version=1, error='request_limit'), 413

    from .update_routes import register_update_routes
    app.extensions['device_access_code_limiter'] = AuthenticationLimiter(
        account_limit=10, source_limit=30, window=device_access.CODE_SECONDS)
    device_access.register(app, store, guard=_guard, body=body, terminal_id=terminal_id,
                           csrf_token=csrf_token, require=require, discard_editor=discard_editor)
    register_update_routes(app, lambda: _authority().group_id, require, _guard, body, _content)

    # -- page ---------------------------------------------------------------
    @app.get('/', endpoint='service.page')
    def page():
        return render_template('maintenance.html', csrf=csrf_token())

    @app.get('/api/health', endpoint='service.health')
    def health():
        placement = store.placement()
        return jsonify(version=1, state='fenced' if store.fenced() else 'ready',
                       placement=placement, maintenance=cycle.status(store),
                       recovery=cycle.recovery(store),
                       tls_renewal=(app.extensions['tls_runtime'].status
                                    if 'tls_runtime' in app.extensions else {'state': 'not_configured'}))

    @app.get('/api/state', endpoint='service.state')
    @_guard
    def state():
        placement = store.placement()
        result = dict(version=1, csrf=csrf_token(), authenticated=False,
                      placement=placement, maintenance=cycle.status(store),
                      recovery=cycle.recovery(store), terminal=terminal_id(),
                      page_publish=False, pages_editor=False, software_update=False, diagnostics=False,
                      account_feed_enabled=account_feed_enabled(), account_feed_publish=False)
        try:
            row = session_row(touch=False)
        except MaintenanceError:
            row = None
        with store.connection() as db:
            result['suspended'] = sessions.suspended(store, db, terminal_id())
            if row is not None:
                user = accounts.find(db, row['user_id'])
                if user:
                    user = {name: user[name] for name in ('id', 'display_name', 'role', 'blocked',
                                                          'created', 'updated')}
                held = sorted(permissions.permissions_for(db, row['user_id']))
                scoped = permissions.permissions_for(db, row['user_id'],
                                                     _authority().group_id)
                if (account_feed_enabled() and row['state'] == 'active'
                        and permissions.CONTENT_PUBLISH in scoped
                        and (row['trusted'] or row['auth_method'] == 'password')):
                    try:
                        account_feed_grant(db, row)
                        result['account_feed_publish'] = True
                    except MaintenanceError:
                        pass
                result.update(authenticated=True, state=row['state'], trusted=bool(row['trusted']),
                              temporary=bool(row['temporary']), user=user, permissions=held,
                              groups=sorted(permissions.groups_for(db, row['user_id'])),
                              admin_scope=permissions.admin_scope(db, row['user_id']),
                              admin=permissions.ACCOUNT_GRANT in held,
                              diagnostics=(row['state'] == 'active' and bool(row['trusted'])
                                           and permissions.ACCOUNT_GRANT in scoped),
                              publisher=permissions.CONTENT_PUBLISH in held,
                              mvp_feed=bool(app.config.get('MVP_FEED')),
                              page_publish=(row['state'] == 'active' and bool(row['trusted'])
                                            and permissions.CONTENT_PUBLISH in scoped),
                              software_update=(row['state'] == 'active' and bool(row['trusted'])
                                               and permissions.SOFTWARE_UPDATE in scoped
                                               and bool(app.config.get('SOFTWARE_UPDATE_ROOT'))),
                              # Editing stays server-decided and role-agnostic. The
                              # typed Pages adapter is enabled only when its fixed
                              # service operations are present in this build.
                              pages_editor=(row['state'] == 'active' and bool(row['trusted'])
                                            and permissions.CONTENT_EDIT in scoped
                                            and bool(app.config.get('PAGES_EDITOR_ADAPTER', False))),
                              editor=permissions.CONTENT_EDIT in held,
                              sessions=sessions.list_sessions(store, db, row['user_id']),
                              connections=sessions.pending_connections(store, db, row['user_id']))
        if row is not None:
            result['authority_lifecycle'] = cycle.authority_status(store, app.config)
        result['csrf'] = csrf_token()
        return jsonify(**result)

    # -- authentication ------------------------------------------------------
    @app.post('/api/login', endpoint='service.login')
    @_guard
    def login():
        value = body()
        fields(value, 'user password')
        attached = device_access.browser(terminal_id())
        with store.connection() as db:
            if attached and session.get('maintenance_secret'):
                sessions.end(store, db, session['maintenance_secret'], 'account_switched')
            secret, row = sessions.start_password_session(
                store, db, value['user'], value['password'], terminal_id(),
                remote=request.remote_addr or '', agent=request.user_agent.string or '',
                group_id=attached['group_id'] if attached else None)
            device_access.bind(db, row, attached)
        session.clear()
        session['maintenance_secret'] = secret
        session['csrf_token'] = secrets.token_hex(32)
        app.extensions['maintenance_content_sessions'].pop(row['id'], None)
        return jsonify(version=1, authenticated=True, trusted=row['trusted'],
                       temporary=row['temporary'], user=row['user_id'],
                       csrf=csrf_token(), state='active')

    @app.post('/api/lock', endpoint='service.lock')
    @_guard
    def lock():
        row = session_row()
        with store.connection() as db:
            sessions.lock(store, db, g.session_secret)
        discard_editor(row['id'])
        return jsonify(version=1, state='locked', user=row['user_id'])

    @app.post('/api/suspend', endpoint='service.suspend')
    @_guard
    def suspend():
        """Switch away: lock the workspace and drop its cookie from this browser.

        The locked row stays server-side and is only reachable again with that
        account's password on this same terminal, so no other account's bearer
        secret ever lives in the page or a second cookie.
        """
        row = session_row()
        with store.connection() as db:
            sessions.suspend(store, db, g.session_secret)
        discard_editor(row['id'])
        session.clear()
        response = jsonify(version=1, state='suspended', user=row['user_id'],
                           csrf=csrf_token())
        response.delete_cookie(app.config['SESSION_COOKIE_NAME'], secure=True,
                               httponly=True, samesite='Strict')
        return response

    @app.post('/api/resume', endpoint='service.resume')
    @_guard
    def resume():
        value = body()
        fields(value, 'user password')
        current = session.get('maintenance_secret')
        attached = device_access.browser(terminal_id())
        try:
            with store.connection() as db:
                if isinstance(current, str):
                    secret, row = sessions.resume(
                        store, db, current, value['user'], value['password'],
                        remote=request.remote_addr or '',
                        agent=request.user_agent.string or '')
                else:
                    secret, row = sessions.resume_suspended(
                        store, db, terminal_id(), value['user'], value['password'],
                        remote=request.remote_addr or '',
                        agent=request.user_agent.string or '')
                device_access.bind(db, row, attached)
                device_access.check_session(db, db.execute(
                    'SELECT * FROM sessions WHERE id=?', (row['id'],)).fetchone())
        except MaintenanceError:
            raise
        session['maintenance_secret'] = secret
        session['csrf_token'] = secrets.token_hex(32)
        app.extensions['maintenance_content_sessions'].pop(row['id'], None)
        return jsonify(version=1, state='active', user=row['user_id'], csrf=csrf_token())

    @app.post('/api/rotate', endpoint='service.rotate')
    @_guard
    def rotate():
        row = require()
        with store.connection() as db:
            secret, identity = sessions.rotate(store, db, g.session_secret)
        # The stable session id keeps its dependent content-session cache entry.
        session['maintenance_secret'] = secret
        session['csrf_token'] = secrets.token_hex(32)
        return jsonify(version=1, state='rotated', csrf=csrf_token())

    @app.post('/api/logout', endpoint='service.logout')
    @_guard
    def logout():
        try:
            row = session_row(touch=False)
        except MaintenanceError:
            row = None
        with store.connection() as db:
            sessions.end(store, db, session.get('maintenance_secret', ''), 'signed_out')
        if row is not None:
            discard_editor(row['id'])
        session.clear()
        response = jsonify(version=1, state='signed_out', csrf=csrf_token())
        response.delete_cookie(app.config['SESSION_COOKIE_NAME'], secure=True,
                               httponly=True, samesite='Strict')
        return response

    @app.get('/api/sessions', endpoint='service.sessions')
    @_guard
    def list_sessions():
        row = require(trusted=False)
        with store.connection() as db:
            return jsonify(version=1, sessions=sessions.list_sessions(store, db, row['user_id']))

    @app.post('/api/sessions/terminate', endpoint='service.terminate')
    @_guard
    def terminate():
        value = body()
        fields(value, 'id')
        row = require(trusted=False)
        with store.connection() as db:
            sessions.terminate(store, db, row['user_id'], value['id'])
        discard_editor(value['id'])
        return jsonify(version=1, state='terminated')

    @app.post('/api/sessions/terminate-terminal', endpoint='service.terminate_terminal')
    @_guard
    def terminate_terminal():
        row = require(trusted=False)
        with store.connection() as db:
            count = sessions.terminate_user_on_terminal(store, db, row['user_id'],
                                                        terminal_id())
        session.clear()
        response = jsonify(version=1, state='terminated', count=count, csrf=csrf_token())
        response.delete_cookie(app.config['SESSION_COOKIE_NAME'], secure=True,
                               httponly=True, samesite='Strict')
        return response

    # -- connection approval (QR / manual code) ------------------------------
    @app.post('/api/connection/start', endpoint='service.connection_start')
    @_guard
    def connection_start():
        value = body()
        if set(value) - {'kind', 'summary', 'requested_user', 'target_user', 'document'}:
            raise MaintenanceError('invalid_fields')
        if not isinstance(value.get('kind'), str) or not isinstance(value.get('summary'), str):
            raise MaintenanceError('invalid_fields')
        kind = value['kind']
        if kind not in ('login', 'terminal', 'device'):
            raise MaintenanceError('connection_kind_refused')
        requested = value.get('requested_user', '')
        target = value.get('target_user', '')
        document = value.get('document')
        if kind == 'login' and not requested:
            raise MaintenanceError('connection_user_required')
        if kind in ('terminal', 'device') and not target:
            raise MaintenanceError('connection_target_required')
        try:
            active = session_row(touch=False)
        except MaintenanceError:
            active = None
        if kind == 'login' and active is not None and requested != active['user_id']:
            raise MaintenanceError('connection_user_mismatch', 403)
        if kind in ('terminal', 'device'):
            # Only an authenticated account may ask for retained trust, and it may
            # only ask for its own terminal/device enrollment.
            if active is None:
                raise MaintenanceError('session_required', 401)
            if kind == 'terminal' and target != active['user_id']:
                raise MaintenanceError('connection_user_mismatch', 403)
            if kind == 'device' and target != active['user_id']:
                with store.connection(write=False) as db:
                    permissions.require(db, active['user_id'], permissions.DEVICE_ENROLL)
        if document is not None and len(encode(document)) > 65536:
            raise MaintenanceError('connection_document_limit', 413)
        browser = session.get('browser_binding')
        if not isinstance(browser, str):
            browser = secrets.token_hex(32)
            session['browser_binding'] = browser
        with store.connection() as db:
            identity, record = sessions.create_connection(
                store, db, kind, terminal_id(), browser, value['summary'][:120],
                requested_user=requested, target_user=target, document=document)
            record = sessions.set_origin(db, identity, app.config['MAINTENANCE_ORIGIN'])
        uri = (app.config['MAINTENANCE_ORIGIN'] + '/connect#id=' + identity +
               '&code=' + record['code'])
        return jsonify(version=1, id=identity, code=record['code'],
                       expires=record['expires'], confirmation=identity[:8].upper(),
                       qr='data:image/png;base64,' + __import__('base64').b64encode(
                           qr_png_bytes(uri)).decode(), link=uri)

    def _resolve_connection(value):
        """Accept the manual code a person reads or the internal identity."""
        if isinstance(value.get('code'), str) and value.get('code').strip():
            with store.connection(write=False) as db:
                row = sessions.find_connection(store, db, value['code'])
            return row['id']
        if isinstance(value.get('id'), str) and value['id']:
            return value['id']
        raise MaintenanceError('connection_code_required')

    @app.post('/api/connection/review', endpoint='service.connection_review')
    @_guard
    def connection_review():
        value = body()
        identity = _resolve_connection(value)
        row = require()
        with store.connection() as db:
            connection = sessions.connection(store, db, identity)
            if connection['kind'] in ('terminal', 'device'):
                permissions.require(db, row['user_id'], permissions.DEVICE_ENROLL)
            elif connection['requested_user'] != row['user_id']:
                raise MaintenanceError('connection_user_mismatch', 403)
            summary = sessions.connection_summary(store, db, connection)
        summary['can_approve'] = True
        return jsonify(version=1, connection=summary, csrf=csrf_token())

    @app.post('/api/connection/approve', endpoint='service.connection_approve')
    @_guard
    def connection_approve():
        value = body()
        identity = _resolve_connection(value)
        row = require()
        with store.connection() as db:
            connection = sessions.connection(store, db, identity)
            if not isinstance(value.get('code'), str):
                value['code'] = connection['code']
            result = sessions.approve_connection(store, db, g.session_secret, identity,
                                                 value['code'])
            row = result['row']
            if row['kind'] == 'device':
                document = decode(row['document']).get('document') or {}
                admin_groups = set(permissions.admin_scope(db, result['approver']))
                if not set(document.get('groups') or []) <= admin_groups:
                    raise MaintenanceError('delegation_exceeds_scope', 403)
                bundle = _authority().enroll(
                    db, result['approver'], row['target_user'],
                    role=document.get('role', 'user'),
                    groups=document.get('groups') or [], targets=document.get('targets') or [],
                    permissions=document.get('permissions'))
                record = decode(row['document'])
                record['result'] = dict(
                    user=row['target_user'],
                    bundle=dict(group_id=_authority().group_id,
                                origin=_authority().origin,
                                root_spki=_authority().public['root_spki'],
                                root_sha256=_authority().public['root_sha256'],
                                policy=bundle['policy'], chain=bundle['chain'],
                                scope=bundle['scope'], role=bundle['role']))
                db.execute('UPDATE connections SET document=? WHERE id=?',
                           (encode(record), identity))
                return jsonify(version=1, state='approved', kind='device',
                               **record['result'])
        return jsonify(version=1, state='approved', kind=row['kind'])

    @app.post('/api/connection/reject', endpoint='service.connection_reject')
    @_guard
    def connection_reject():
        value = body()
        identity = _resolve_connection(value)
        row = require()
        with store.connection() as db:
            connection = sessions.connection(store, db, identity)
            if connection['kind'] in ('terminal', 'device'):
                permissions.require(db, row['user_id'], permissions.DEVICE_ENROLL)
            elif connection['requested_user'] != row['user_id']:
                raise MaintenanceError('connection_user_mismatch', 403)
            db.execute('DELETE FROM connections WHERE id=?', (identity,))
        return jsonify(version=1, state='rejected')

    @app.post('/api/connection/poll', endpoint='service.connection_poll')
    @_guard
    def connection_poll():
        value = body()
        identity = _resolve_connection(value)
        browser = session.get('browser_binding', '')
        attached = device_access.browser(terminal_id())
        with store.connection() as db:
            row = sessions.connection(store, db, identity)
            if row['kind'] == 'login':
                result = sessions.consume_login(
                    store, db, identity, browser, remote=request.remote_addr or '',
                    agent=request.user_agent.string or '')
                if result is None:
                    return jsonify(version=1, state='pending'), 202
                secret, created = result
                device_access.bind(db, created, attached)
                session.clear()
                session['maintenance_secret'] = secret
                session['csrf_token'] = secrets.token_hex(32)
                session['browser_binding'] = browser
                return jsonify(version=1, state='accepted', user=created['user_id'],
                               trusted=created['trusted'], csrf=csrf_token())
            if row['kind'] == 'terminal':
                done = sessions.consume_terminal(store, db, identity, browser)
                if done is None:
                    return jsonify(version=1, state='pending'), 202
                return jsonify(version=1, state='accepted', **done)
            if not row['approved']:
                return jsonify(version=1, state='pending'), 202
            record = decode(row['document'])
            return jsonify(version=1, state='approved', id=identity,
                           result=record.get('result'), document=record.get('document'))

    # -- retained terminal enrollment ---------------------------------------
    @app.post('/api/terminal/approve', endpoint='service.terminal_approve')
    @_guard
    def terminal_approve():
        value = body()
        if set(value) - {'name', 'users', 'groups', 'terminal'}:
            raise MaintenanceError('invalid_fields')
        if not all(key in value for key in ('name', 'users', 'groups')):
            raise MaintenanceError('invalid_fields')
        row = require(permission=permissions.DEVICE_ENROLL)
        target = value.get('terminal') or terminal_id()
        with store.connection() as db:
            admin_groups = set(permissions.admin_scope(db, row['user_id']))
            if not set(value['groups']) <= admin_groups:
                raise MaintenanceError('delegation_exceeds_scope', 403)
            for user in value['users']:
                permissions.require_account_authority(db, row['user_id'], user)
            sessions.approve_terminal(db, row['user_id'], target, value['name'],
                                      value['users'], value['groups'], now=_now())
            store.audit(db, 'terminal_approved', row['user_id'], target)
        return jsonify(version=1, state='approved', terminal=target)

    @app.get('/api/terminals', endpoint='service.terminals')
    @_guard
    def terminals():
        require(permission=permissions.DEVICE_ENROLL)
        with store.connection(write=False) as db:
            return jsonify(version=1, terminals=[dict(row) for row in db.execute(
                'SELECT id,name,approved,retained,approved_by,approved_at FROM terminals '
                'ORDER BY name')])

    # -- accounts, teams and scoped grants ----------------------------------
    @app.get('/api/users', endpoint='service.users')
    @_guard
    def users():
        require(permission=permissions.ACCOUNT_GRANT)
        with store.connection(write=False) as db:
            return jsonify(version=1, users=accounts.list_users(db))

    @app.post('/api/users', endpoint='service.user_create')
    @_guard
    def user_create():
        value = body()
        fields(value, 'user password role')
        row = require(permission=permissions.ACCOUNT_GRANT)
        with store.connection() as db:
            accounts.create_user(db, value['user'], value['password'], value['role'],
                                 value.get('display_name', ''), _now(), actor=row['user_id'])
            store.audit(db, 'account_created', row['user_id'], value['user'])
        return jsonify(version=1, state='created', user=value['user'])

    @app.post('/api/users/unblock', endpoint='service.user_unblock')
    @_guard
    def user_unblock():
        value = body()
        fields(value, 'user')
        row = require(permission=permissions.ACCOUNT_GRANT)
        with store.connection() as db:
            accounts.unblock(db, row['user_id'], value['user'], _now())
            store.audit(db, 'account_unblocked', row['user_id'], value['user'])
        return jsonify(version=1, state='active', user=value['user'])

    @app.post('/api/users/block', endpoint='service.user_block')
    @_guard
    def user_block():
        value = body()
        fields(value, 'user')
        row = require(permission=permissions.ACCOUNT_GRANT)
        with store.connection() as db:
            accounts.block(db, row['user_id'], value['user'], _now())
            store.audit(db, 'account_blocked', row['user_id'], value['user'])
        return jsonify(version=1, state='blocked', user=value['user'])

    @app.post('/api/teams', endpoint='service.team_create')
    @_guard
    def team_create():
        value = body()
        fields(value, 'team name')
        row = require(permission=permissions.ACCOUNT_GRANT)
        with store.connection() as db:
            accounts.add_team(db, value['team'], value['name'], _now())
            store.audit(db, 'team_created', row['user_id'], value['team'])
        return jsonify(version=1, state='created', team=value['team'])

    @app.get('/api/teams', endpoint='service.teams')
    @_guard
    def teams():
        require(permission=permissions.ACCOUNT_GRANT)
        with store.connection(write=False) as db:
            return jsonify(version=1, teams=[dict(row) for row in db.execute(
                'SELECT id,name,created FROM teams ORDER BY id')])

    @app.post('/api/memberships', endpoint='service.membership')
    @_guard
    def membership():
        value = body()
        fields(value, 'team user')
        row = require(permission=permissions.ACCOUNT_GRANT)
        with store.connection() as db:
            accounts.add_membership(db, row['user_id'], value['team'], value['user'], _now())
            store.audit(db, 'membership_added', row['user_id'],
                        value['team'] + ':' + value['user'])
        return jsonify(version=1, state='added')

    @app.post('/api/memberships/remove', endpoint='service.membership_remove')
    @_guard
    def membership_remove():
        value = body()
        fields(value, 'team user')
        row = require(permission=permissions.ACCOUNT_GRANT)
        with store.connection() as db:
            accounts.remove_membership(db, row['user_id'], value['team'], value['user'], _now())
            store.audit(db, 'membership_removed', row['user_id'],
                        value['team'] + ':' + value['user'])
        return jsonify(version=1, state='removed')

    @app.get('/api/grants', endpoint='service.grants')
    @_guard
    def grants():
        value_user = request.args.get('subject', '')
        value_type = request.args.get('subject_type', 'user')
        row = require(trusted=False)
        if value_type not in ('user', 'team'):
            raise MaintenanceError('grant_subject_refused')
        with store.connection(write=False) as db:
            if value_user != row['user_id'] or value_type != 'user':
                permissions.require(db, row['user_id'], permissions.ACCOUNT_GRANT)
            return jsonify(version=1, subject=value_user, subject_type=value_type,
                           grants=permissions.listing(db, value_type, value_user))

    @app.post('/api/grants', endpoint='service.grant')
    @_guard
    def grant():
        value = body()
        fields(value, 'subject_type subject bundle groups')
        row = require(permission=permissions.ACCOUNT_GRANT)
        with store.connection() as db:
            scope = permissions.assign(db, row['user_id'], value['subject_type'],
                                       value['subject'], value['bundle'], value['groups'],
                                       _now())
            store.audit(db, 'grant_assigned', row['user_id'],
                        value['subject_type'] + ':' + value['subject'] + ':' + value['bundle'])
        return jsonify(version=1, state='assigned', groups=scope)

    @app.post('/api/grants/revoke', endpoint='service.grant_revoke')
    @_guard
    def grant_revoke():
        value = body()
        fields(value, 'subject_type subject bundle groups')
        row = require(permission=permissions.ACCOUNT_GRANT)
        with store.connection() as db:
            permissions.revoke(db, row['user_id'], value['subject_type'], value['subject'],
                               value['bundle'], value['groups'], _now())
            store.audit(db, 'grant_revoked', row['user_id'],
                        value['subject_type'] + ':' + value['subject'] + ':' + value['bundle'])
        return jsonify(version=1, state='revoked')

    @app.get('/api/permissions', endpoint='service.permissions')
    @_guard
    def permission_view():
        value_user = request.args.get('user', '')
        row = require(trusted=False)
        if value_user != row['user_id']:
            with store.connection() as db:
                permissions.require(db, row['user_id'], permissions.ACCOUNT_GRANT)
        with store.connection(write=False) as db:
            return jsonify(version=1, user=value_user,
                           permissions=sorted(permissions.permissions_for(db, value_user)),
                           groups=sorted(permissions.groups_for(db, value_user)))

    # -- review and one explicit Publish ------------------------------------
    def _content_chain(row, *, editor=False, feed=False):
        with store.connection() as db:
            try:
                granted = _authority().grant(db, row['user_id'])
                managed = db.execute('SELECT 1 FROM account_feed_publishers WHERE user_id=?',
                                     (row['user_id'],)).fetchone()
                if managed and not (feed and account_feed_enabled()):
                    raise MaintenanceError('feed_editor_scope_required', 403)
                # Retained publication-only authority cannot open the Pages editor.
                # The same user may have a separately verified native editor grant.
                scope = granted['grant'].get('scope')
                if editor and scope is not None and 'edit' not in scope['permissions']:
                    raise MaintenanceError('editor_scope_refused', 403)
            except MaintenanceError as legacy_error:
                chain = _editor_chain(db, row, _now())
                if chain is not None:
                    return chain
                refusal = _editor_refusal(db, row)
                if refusal is not None:
                    raise MaintenanceError(refusal, 403)
                raise legacy_error
        return granted['chain']

    def _editor_refusal(db, row):
        """Keep the stable editor reason after the one-use ticket is revoked."""
        ticket = db.execute('SELECT state,reason FROM page_editor_tickets '
                            'WHERE session_id=? ORDER BY created DESC LIMIT 1',
                            (row['id'],)).fetchone()
        if ticket is None:
            return None
        reason = ticket['reason']
        if (ticket['state'] in ('revoked', 'expired')
                and isinstance(reason, str) and reason.startswith('editor_')):
            return reason
        return None

    def _content_secret(row, refresh=False, *, editor=False, feed=False):
        cache = app.extensions['maintenance_content_sessions']
        if refresh:
            cache.pop(row['id'], None)
        chain = _content_chain(row, editor=editor, feed=feed)
        chain_sha = sha(encode(chain))
        cached = cache.get(row['id'])
        if isinstance(cached, tuple) and len(cached) == 2 and cached[0] == chain_sha:
            return cached[1]
        secret = _content().session(row['user_id'], chain)
        cache[row['id']] = (chain_sha, secret)
        return secret

    def _content_page(row, call, *, feed=False):
        """One refresh on a lost Content session; every other refusal is kept."""
        secret = _content_secret(row, editor=True, feed=feed)
        try:
            return call(secret)
        except ContentRefused as error:
            if error.status == 401 and error.code in ('session_expired', 'session_required'):
                return call(_content_secret(row, refresh=True, editor=True, feed=feed))
            raise

    @app.post('/api/feed/publishers', endpoint='service.feed_publishers')
    @_guard
    def feed_publishers():
        if not account_feed_enabled():
            abort(404)
        account_feed_origin()
        value = body()
        fields(value, 'user confirm')
        if value['confirm'] is not True:
            raise MaintenanceError('explicit_enrollment_required', 400)
        user = text(value['user'], 64)
        group = _authority().group_id
        row = require(permission=permissions.ACCOUNT_GRANT, group=group)
        targets = {target['device_id'] for target in _content_page(
            row, _content().page_targets, feed=True)}
        if not targets:
            raise MaintenanceError('feed_targets_not_configured', 409)
        with store.connection() as db:
            live = sessions.lookup(store, db, g.session_secret, touch=False)
            device_access.check_session(db, live)
            if live['id'] != row['id'] or live['state'] != 'active' or not live['trusted']:
                raise MaintenanceError('trusted_session_required', 403)
            actor = row['user_id']
            permissions.require(db, actor, permissions.DEVICE_ENROLL, group)
            permissions.require_account_authority(db, actor, user)
            account = accounts.find(db, user)
            if account is None or account['blocked'] or account['role'] != 'user':
                raise MaintenanceError('feed_publisher_account_refused', 403)
            groups = {group}
            for direct in db.execute("SELECT groups FROM grants WHERE subject_type='user' "
                                     "AND subject_id=? AND bundle='publisher'", (user,)):
                groups.update(_json_list(direct['groups']))
            permissions.assign(db, actor, 'user', user, 'publisher', sorted(groups), _now())
            managed = db.execute('SELECT 1 FROM account_feed_publishers WHERE user_id=?',
                                 (user,)).fetchone() is not None
            current = None
            if managed:
                try:
                    current = account_feed_grant(db, dict(user_id=user, trusted=False))['grant']
                except MaintenanceError as error:
                    if error.code not in ('publisher_authority_refused', 'publisher_authority_expired'):
                        raise
            if current is None or set(current['scope']['targets']) != targets:
                _authority().enroll(db, actor, user, role='user', groups=[group],
                                    targets=targets, permissions=['edit', 'publish'], feed_editor=True,
                                    renew_feed=managed)
                db.execute('INSERT OR IGNORE INTO account_feed_publishers VALUES (?)', (user,))
                store.audit(db, 'feed_publisher_assigned', actor, user)
        return jsonify(version=1, state='assigned', user=user, targets=len(targets))

    @app.get('/api/feed/posts', endpoint='service.feed_posts')
    @_guard
    def feed_posts():
        if not app.config.get('MVP_FEED'):
            abort(404)
        row = feed_session(permissions.CONTENT_EDIT)
        value = _content_page(row, _content().drafts, feed=True)
        return jsonify(version=1, objects=[item for item in value['objects']
                                           if item['id'].isascii() and item['id'].isdecimal()])

    @app.post('/api/feed/<operation>', endpoint='service.feed_action')
    @_guard
    def feed_action(operation):
        if not app.config.get('MVP_FEED') or operation not in ('configure', 'draft', 'ready', 'uploads'):
            abort(404)
        row = feed_session(permissions.CONTENT_EDIT)
        value = body()
        if operation == 'configure':
            require(permission=permissions.ACCOUNT_GRANT, group=_authority().group_id)
            fields(value, '')
        elif operation == 'draft':
            fields(value, 'identity expected_version payload' + (' request_id' if 'request_id' in value else ''))
            with store.connection(write=False) as db:
                account = accounts.find(db, row['user_id'])
                value['public_name'] = account['display_name'].strip() or account['id']
        elif operation == 'ready':
            fields(value, 'identity version')
        else:
            fields(value, 'kind size')
        return jsonify(_content_page(row, lambda secret: _content().feed(
            operation, secret, payload=value), feed=True))

    @app.route('/api/feed/uploads/<identity>', methods=['GET', 'POST'], endpoint='service.feed_upload')
    @_guard
    def feed_upload(identity):
        if not app.config.get('MVP_FEED'):
            abort(404)
        row = feed_session(permissions.CONTENT_EDIT)
        payload = None
        if request.method == 'POST':
            from kiosk.publication.feed_uploads import CHUNK_BYTES
            request.max_content_length = CHUNK_BYTES + 1
            data = request.stream.read(CHUNK_BYTES + 1)
            if not data or len(data) > CHUNK_BYTES:
                raise MaintenanceError('media_chunk_refused', 413)
            offset = request.headers.get('X-Kiosk-Offset', '')
            if not offset.isascii() or not offset.isdecimal() or len(offset) > 10:
                raise MaintenanceError('media_chunk_position', 400)
            payload = dict(offset=int(offset), data=base64.b64encode(data).decode('ascii'))
        return jsonify(_content_page(row, lambda secret: _content().feed(
            'write' if payload is not None else 'status', secret, identity=identity, payload=payload), feed=True))

    @app.post('/api/feed/uploads/<identity>/finish', endpoint='service.feed_finish')
    @_guard
    def feed_finish(identity):
        if not app.config.get('MVP_FEED'):
            abort(404)
        row = feed_session(permissions.CONTENT_EDIT)
        return jsonify(_content_page(row, lambda secret: _content().feed(
            'finish', secret, identity=identity), feed=True))

    @app.get('/api/feed/preview/<identity>', endpoint='service.feed_preview')
    @_guard
    def feed_preview(identity):
        if not app.config.get('MVP_FEED'):
            abort(404)
        row = feed_session(permissions.CONTENT_EDIT)
        payload = _content_page(row, lambda secret: _content().feed(
            'preview', secret, identity=identity), feed=True)
        mime = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.mp4': 'video/mp4'}
        response = Response(payload, mimetype=mime[Path(identity).suffix])
        return response.make_conditional(request, accept_ranges=True, complete_length=len(payload))

    @app.get('/api/feed/legacy-preview/<path:identity>', endpoint='service.feed_legacy_preview')
    @_guard
    def feed_legacy_preview(identity):
        if not app.config.get('MVP_FEED'):
            abort(404)
        row = feed_session(permissions.CONTENT_EDIT)
        suffixes = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
                    '.gif': 'image/gif', '.webp': 'image/webp'}
        mime = suffixes.get(Path(identity).suffix.lower())
        if mime is None:
            abort(404)
        data = _content_page(row, lambda secret: _content().feed(
            'legacy-preview', secret, identity=identity), feed=True)
        return Response(data, mimetype=mime)

    @app.get('/api/feed/inbox', endpoint='service.feed_inbox')
    @_guard
    def feed_inbox():
        if not app.config.get('MVP_FEED'):
            abort(404)
        row = require(permission=permissions.ACCOUNT_GRANT, group=_authority().group_id)
        return jsonify(_content_page(row, lambda secret: _content().feed('inbox', secret)))

    @app.get('/api/feed/targets', endpoint='service.feed_targets')
    @_guard
    def feed_targets():
        if not app.config.get('MVP_FEED'):
            abort(404)
        row = feed_session(permissions.CONTENT_EDIT)
        return jsonify(_content_page(row, lambda secret: dict(
            _content().feed('targets', secret), plan=_content().page_plan(secret)), feed=True))

    def _native_content(ticket, chain, call):
        """Reuse the private Content session for the checked browser and native chain."""
        key = (ticket['session_id'], sha(encode(chain)))

        def acquire(stale=None):
            with native_content_lock:
                secret = native_content_sessions.get(key)
                if secret is None or secret == stale:
                    secret = _content().session(ticket['user_id'], chain)
                    native_content_sessions[key] = secret
                native_content_sessions.move_to_end(key)
                if len(native_content_sessions) > MAX_NATIVE_TICKETS:
                    native_content_sessions.popitem(last=False)
                return secret

        secret = acquire()
        try:
            return call(secret)
        except ContentRefused as error:
            if error.status == 401 and error.code in ('session_expired', 'session_required'):
                return call(acquire(stale=secret))
            raise

    def _page_files(secret, document):
        """Fetch every exact catalog byte for independent v2 review."""
        files = {}
        plan_id = document['plan']['id']
        for target in document['targets']:
            package = {}
            for entry in target['metadata']['publication']['package']['files']:
                package[entry['path']] = _content().page_artifact(
                    secret, plan_id, target['device_id'], entry['path'])
            files[target['device_id']] = {'package': package, 'kiosk': {}, 'tv': {}}
        return files

    def _page_view(row, document, targets, files, settings_version=0):
        return review_module.validate_page(
            document, targets=targets, user_id=row['user_id'],
            group_id=_authority().group_id, origin=_authority().origin,
            now=_now(), files=files, settings_version=settings_version)

    def account_feed_view(row, document, targets, files, settings_version=0):
        view = _page_view(row, document, targets, files, settings_version)
        revision = document['revision']
        objects = revision['objects']
        devices = {target['device_id'] for target in view['targets']}
        pending = [identity for identity, item in objects.items()
                   if identity.startswith('assignment-') and item['payload']['device'] in devices]
        feed_objects = set()
        while pending:
            identity = pending.pop()
            if identity not in feed_objects:
                feed_objects.add(identity)
                pending.extend(objects[identity]['dependencies'])
        if any(item['id'] not in feed_objects for item in revision['plan']['included']):
            raise MaintenanceError('feed_release_includes_unrelated_pages', 409)
        posts = None
        for target, configuration in zip(view['targets'], document['plan']['targets']):
            target.update(mode=configuration['mode'], profile_id=configuration['profile_id'])
            content = decode(files[target['device_id']]['package'][PAGE_ENTRYPOINT])
            if content.get('feed_version') != 1:
                raise MaintenanceError('feed_release_required', 409)
            current = [post['title'] for post in content['events']]
            if posts is not None and current != posts:
                raise MaintenanceError('feed_release_targets_differ', 409)
            posts = current
        view['feed_titles'] = posts
        return view

    @app.post('/api/page/review', endpoint='service.page_review')
    @_guard
    def page_review():
        value = body()
        fields(value, 'parents')
        managed = account_feed_enabled()
        if managed:
            account_feed_origin()
            if value['parents'] != []:
                raise MaintenanceError('feed_release_parents_refused', 400)
        row = feed_session(permissions.CONTENT_PUBLISH)
        secret = _content_secret(row, feed=managed)
        targets = _content().page_targets(secret)
        with store.connection(write=False) as db:
            granted = (account_feed_grant(db, row) if managed
                       else _authority().grant(db, row['user_id']))
        scope = granted['grant'].get('scope')
        if scope is not None and not {item['device_id'] for item in targets} <= \
                set(scope['targets']):
            raise MaintenanceError('publication_targets_outside_scope', 403)
        prepared = _content().page_prepare(secret, value['parents'])
        document = prepared['document']
        files = _page_files(secret, document)
        view_builder = account_feed_view if managed else _page_view
        view = view_builder(row, document, targets, files, prepared.get('settings_version', 0))
        identity = secrets.token_hex(32)
        digest = review_module.ticket_digest(document, targets, row['user_id'])
        expires = min(int(document['plan']['expires']), _now() + 15 * 60)
        with store.connection() as db:
            db.execute('INSERT INTO reviews VALUES (?,?,?,?,?,?,?,?,?,?,NULL,NULL,NULL)',
                       (identity, row['id'], row['user_id'], document['plan']['id'], digest,
                        encode(document), encode(targets), _now(), expires, 'reviewed'))
        return jsonify(version=1, id=identity, review=view,
                       expires=expires, csrf=csrf_token())

    @app.get('/api/page/review/<identity>', endpoint='service.page_review_get')
    @_guard
    def get_page_review(identity):
        managed = account_feed_enabled()
        row = feed_session(permissions.CONTENT_PUBLISH)
        text(identity)
        with store.connection(write=False) as db:
            item = db.execute('SELECT * FROM reviews WHERE id=?', (identity,)).fetchone()
        if item is None:
            raise MaintenanceError('review_not_found', 404)
        if item['user_id'] != row['user_id'] or (managed and item['session_id'] != row['id']):
            raise MaintenanceError('review_scope_refused', 403)
        document = decode(bytes(item['body']))
        if document.get('version') != 2:
            raise MaintenanceError('review_kind_refused', 409)
        targets = _json_list(item['targets'])
        secret = _content_secret(row, feed=managed)
        files = _page_files(secret, document)
        view_builder = account_feed_view if managed else _page_view
        view = view_builder(row, document, targets, files)
        return jsonify(version=1, id=identity, state=item['state'], review=view,
                       expires=item['expires'])

    # -- shared Pages editor adapter ----------------------------------------
    # The browser talks only to these fixed Maintenance routes. The Content
    # service secret stays server-side; each route maps to one typed operation.
    @app.get('/pages', endpoint='service.pages')
    @_guard
    def pages():
        try:
            row = require(permission=permissions.CONTENT_EDIT, group=_authority().group_id)
            identity = _content_page(row, lambda secret: _content().page_identity(secret))
        except (MaintenanceError, ContentRefused) as error:
            return render_template('maintenance.html', csrf=csrf_token(),
                                   pages_error=getattr(error, 'code', 'pages_unavailable'))
        return render_template('page_library.html', identity=identity,
                               maintenance_return_url='/?kiosk_app=publication-v1',
                               target_preview_url=url_for('service.pages_preview'))

    @app.get('/editor/pages/objects', endpoint='service.pages_objects')
    @_guard
    def pages_objects():
        row = require(permission=permissions.CONTENT_EDIT, group=_authority().group_id)
        objects = _content_page(row, lambda secret: _content().page_objects(secret))
        return jsonify(version=1, objects=objects)

    @app.post('/editor/pages/objects/<identity>', endpoint='service.pages_save_object')
    @_guard
    def pages_save_object(identity):
        value = body()
        fields(value, 'expected_version payload dependencies')
        row = require(permission=permissions.CONTENT_EDIT, group=_authority().group_id)
        text(identity)
        version = _content_page(row, lambda secret: _content().save_page(
            secret, identity, value['expected_version'], value['payload'],
            value['dependencies']))
        return jsonify(version=version), 201

    @app.post('/editor/pages/objects/<identity>/ready', endpoint='service.pages_ready_object')
    @_guard
    def pages_ready_object(identity):
        value = body()
        fields(value, 'version')
        row = require(permission=permissions.CONTENT_EDIT, group=_authority().group_id)
        text(identity)
        _content_page(row, lambda secret: _content().ready_page(
            secret, identity, value['version']))
        return jsonify(version=1, state='ready')

    @app.get('/editor/objects', endpoint='service.pages_objects_events')
    @_guard
    def pages_objects_events():
        row = require(permission=permissions.CONTENT_EDIT, group=_authority().group_id)
        result = _content_page(row, lambda secret: _content().drafts(secret))
        return jsonify(version=1, objects=result.get('objects', []),
                       settings=result.get('settings'))

    @app.get('/editor/pages/plan', endpoint='service.pages_plan')
    @_guard
    def pages_plan():
        row = require(permission=permissions.CONTENT_EDIT, group=_authority().group_id)
        return jsonify(_content_page(row, lambda secret: _content().page_plan(secret)))

    @app.get('/editor/pages/modules/events', endpoint='service.pages_module_events')
    @_guard
    def pages_module_events():
        row = require(permission=permissions.CONTENT_EDIT, group=_authority().group_id)
        return jsonify(_content_page(row, lambda secret: _content().page_module_status(secret)))

    @app.post('/editor/pages/modules/events', endpoint='service.pages_module_events_update')
    @_guard
    def pages_module_events_update():
        value = body()
        fields(value, 'expected_version enabled')
        row = require(permission=permissions.CONTENT_EDIT, group=_authority().group_id)
        identity = _content_page(row, lambda secret: _content().page_identity(secret))
        if identity.get('role') != 'administrator':
            raise MaintenanceError('administrator_required', 403)
        module = _content_page(row, lambda secret: _content().set_page_module(
            secret, value['expected_version'], value['enabled']))
        return jsonify(module)

    @app.get('/api/feed/target-preview', endpoint='service.feed_target_preview')
    @app.get('/editor/pages/target-preview', endpoint='service.pages_preview')
    @_guard
    def pages_preview():
        feed_only = request.endpoint == 'service.feed_target_preview'
        if feed_only and not app.config.get('MVP_FEED'):
            abort(404)
        row = (feed_session(permissions.CONTENT_EDIT) if feed_only
               else require(permission=permissions.CONTENT_EDIT, group=_authority().group_id))
        device = request.args.get('device', '')
        target = request.args.get('target', '')
        revision = request.args.get('revision_sha256', '')
        preview = _content_page(row, lambda secret: _content().page_preview(
            secret, device, target, revision), feed=feed_only)
        preview = dict(preview, mode=target.split('-', 1)[0])
        content_origin = app.config['CONTENT_ORIGIN']
        maintenance_origin = app.config['MAINTENANCE_ORIGIN']
        feed = preview.get('feed_version') == 1
        if feed_only and not feed:
            raise MaintenanceError('feed_release_required', 409)
        response = current_app.make_response(render_template(
            'page_target_preview.html', preview=preview,
            asset_origin=maintenance_origin, media_origin=None if feed else content_origin))
        response.headers['Content-Security-Policy'] = (
            "default-src 'none'; script-src 'self'; style-src 'self'; img-src "
            + content_origin + " 'self'; media-src 'self'; connect-src 'none'; frame-ancestors 'none'; base-uri "
            + content_origin + "; form-action 'none'")
        return response

    @app.post('/api/page/editor/ticket', endpoint='service.page_editor_ticket')
    @_guard
    def page_editor_ticket():
        value = body()
        fields(value, '')
        row = require(permission=permissions.CONTENT_EDIT, group=_authority().group_id)
        now = _now()
        expires = min(now + EDITOR_TICKET_SECONDS, int(row['expires']),
                      int(row['idle_deadline']))
        if expires <= now:
            raise MaintenanceError('session_required', 401)
        token = secrets.token_hex(32)
        with store.connection() as db:
            db.execute('DELETE FROM page_editor_tickets WHERE expires<=?', (now,))
            db.execute('DELETE FROM page_editor_tickets WHERE session_id=?', (row['id'],))
            active = db.execute('SELECT COUNT(*) FROM page_editor_tickets '
                                'WHERE expires>?', (now,)).fetchone()[0]
            mine = db.execute('SELECT COUNT(*) FROM page_editor_tickets '
                              'WHERE expires>? AND user_id=?',
                              (now, row['user_id'])).fetchone()[0]
            if active >= MAX_EDITOR_TICKETS or mine >= MAX_EDITOR_TICKETS_USER:
                raise MaintenanceError('editor_ticket_capacity', 429)
            db.execute('INSERT INTO page_editor_tickets '
                       '(token_sha256,session_id,user_id,group_id,purpose,created,'
                       'expires,state,reason,device_id,chain,chain_sha256,opened,updated) '
                       'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       (_native_token_sha(token), row['id'], row['user_id'],
                        _authority().group_id, EDITOR_PURPOSE, now, expires,
                        'issued', None, None, None, None, None, now))
        app.extensions['maintenance_content_sessions'].pop(row['id'], None)
        content_origin, maintenance_origin = _authority().origin, app.config['MAINTENANCE_ORIGIN']
        handoff = ('kiosk://roaming/editor#version=1&token=' + token
                   + '&expires=' + str(expires)
                   + '&content_origin=' + quote(content_origin, safe='')
                   + '&maintenance_origin=' + quote(maintenance_origin, safe=''))
        response = jsonify(version=1, token=token, expires=expires,
                           content_origin=content_origin,
                           maintenance_origin=maintenance_origin,
                           handoff=handoff)
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.post('/api/page/editor/open', endpoint='service.page_editor_open')
    @_guard
    def page_editor_open():
        value = body()
        fields(value, 'approval chain')
        token = _native_token()
        now = _now()
        with store.connection() as db:
            ticket = _editor_ticket(db, token, now)
            session = _editor_session(db, ticket, now)
            try:
                _, current, grant, signer = _publisher_chain(
                    db, value['chain'], ticket['user_id'])
            except MaintenanceError:
                _revoke_editor_ticket(db, ticket, now, 'revoked', 'editor_chain_refused')
                raise MaintenanceError('editor_chain_refused', 403) from None
            expected = dict(purpose=EDITOR_PURPOSE,
                            token_sha256=_native_token_sha(token),
                            maintenance_origin=app.config['MAINTENANCE_ORIGIN'],
                            content_origin=_authority().origin)
            try:
                opened = publisher_authority.verified(
                    value['approval'], signer, 'page-editor-open')
            except (TypeError, KeyError, ValueError):
                _revoke_editor_ticket(db, ticket, now, 'revoked', 'editor_open_refused')
                raise MaintenanceError('editor_open_refused', 403) from None
            if opened != expected:
                _revoke_editor_ticket(db, ticket, now, 'revoked', 'editor_open_refused')
                raise MaintenanceError('editor_open_refused', 403)
            device_id = publisher_authority.key_id(signer)
            scope = grant.get('scope')
            if (grant['user_id'] != ticket['user_id']
                    or grant['group_id'] != _authority().group_id
                    or grant['origin'] != _authority().origin
                    or (scope is not None and ('edit' not in scope['permissions']
                                               or _authority().group_id not in scope['groups']))):
                _revoke_editor_ticket(db, ticket, now, 'revoked', 'editor_scope_refused')
                raise MaintenanceError('editor_scope_refused', 403)
            admission_expires = min(int(session['expires']), int(session['idle_deadline']),
                                    int(grant['expires']), int(current['expires']))
            if admission_expires <= now:
                _revoke_editor_ticket(db, ticket, now, 'expired', 'editor_authority_expired')
                raise MaintenanceError('editor_authority_expired', 403)
            db.execute('UPDATE page_editor_tickets SET state=?,reason=NULL,device_id=?,'
                       'chain=?,chain_sha256=?,expires=?,opened=?,updated=? '
                       'WHERE token_sha256=?',
                       ('opened', device_id, encode(value['chain']),
                        sha(encode(value['chain'])), admission_expires, now, now,
                        ticket['token_sha256']))
        app.extensions['maintenance_content_sessions'].pop(ticket['session_id'], None)
        return jsonify(version=1, state='opened')

    @app.get('/api/page/editor/status', endpoint='service.page_editor_status')
    @_guard
    def page_editor_status():
        try:
            row = session_row(touch=False)
        except MaintenanceError:
            return jsonify(version=1, state='revoked', reason='editor_session_required')
        with store.connection() as db:
            state, reason = _editor_status(db, row, _now())
        return jsonify(version=1, state=state, reason=reason)

    @app.post('/api/page/native-ticket', endpoint='service.page_native_ticket')
    @_guard
    def page_native_ticket():
        value = body()
        fields(value, 'parents')
        row = require(permission=permissions.CONTENT_PUBLISH, group=_authority().group_id)
        parents = _native_parents(value['parents'])
        now = _now()
        token = secrets.token_hex(32)
        expires = min(now + NATIVE_TICKET_SECONDS, int(row['expires']),
                      int(row['idle_deadline']))
        if expires <= now:
            raise MaintenanceError('session_required', 401)
        with store.connection() as db:
            # Keep the latest approved distribution per owner for read-only status.
            # Expired rows never regain bearer authority and do not count as active tickets.
            db.execute("""DELETE FROM page_native_tickets AS old WHERE expires < ?
                AND (state!='approved' OR EXISTS (
                    SELECT 1 FROM page_native_tickets AS newer
                    WHERE newer.user_id=old.user_id AND newer.state='approved'
                      AND (newer.updated,newer.rowid) > (old.updated,old.rowid)))""", (now,))
            active = db.execute('SELECT COUNT(*) FROM page_native_tickets '
                                'WHERE expires>?', (now,)).fetchone()[0]
            mine = db.execute('SELECT COUNT(*) FROM page_native_tickets '
                              'WHERE expires>? AND user_id=?',
                              (now, row['user_id'])).fetchone()[0]
            if active >= MAX_NATIVE_TICKETS or mine >= MAX_NATIVE_TICKETS_USER:
                raise MaintenanceError('native_ticket_capacity', 429)
            db.execute(
                'INSERT INTO page_native_tickets '
                '(token_sha256,session_id,user_id,parents,created,expires,state,updated) '
                'VALUES (?,?,?,?,?,?,?,?)',
                (_native_token_sha(token), row['id'], row['user_id'], encode(parents),
                 now, expires, 'issued', now))
        content_origin, maintenance_origin = _authority().origin, app.config['MAINTENANCE_ORIGIN']
        handoff = ('kiosk://roaming/page#version=1&token=' + token
                   + '&expires=' + str(expires)
                   + '&content_origin=' + quote(content_origin, safe='')
                   + '&maintenance_origin=' + quote(maintenance_origin, safe=''))
        response = jsonify(version=1, token=token, expires=expires,
                           content_origin=content_origin,
                           maintenance_origin=maintenance_origin,
                           handoff=handoff)
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.post('/api/page/native/open', endpoint='service.page_native_open')
    @_guard
    def page_native_open():
        value = body()
        fields(value, 'approval chain')
        token = _native_token()
        now = _now()
        with store.connection() as db:
            ticket = _native_ticket(db, token, now)
            _native_session(db, ticket, now)
            policy_envelope, _, _, signer = _publisher_chain(
                db, value['chain'], ticket['user_id'])
            device_id = publisher_authority.key_id(signer)
            expected = dict(token_sha256=_native_token_sha(token),
                            content_origin=_authority().origin,
                            maintenance_origin=app.config['MAINTENANCE_ORIGIN'])
            try:
                opened = publisher_authority.verified(
                    value['approval'], signer, 'page-review-open')
            except (TypeError, KeyError, ValueError):
                raise MaintenanceError('native_open_refused', 403) from None
            if opened != expected:
                raise MaintenanceError('native_open_refused', 403)
            if ticket['state'] in ('opened', 'committing', 'approved'):
                if (ticket['device_id'] != device_id
                        or bytes(ticket['chain']) != encode(value['chain'])):
                    raise MaintenanceError('native_ticket_bound', 409)
                document = _native_content(ticket, value['chain'],
                    lambda secret: _content().page_candidate(secret, ticket['plan_id']))
            else:
                prepared = _native_content(ticket, value['chain'],
                    lambda secret: _content().page_prepare(
                        secret, _json_list(ticket['parents'])))
                document = prepared['document']
                plan = document.get('plan') or {}
                if (document.get('version') != 2
                        or plan.get('user_id') != ticket['user_id']
                        or plan.get('device_id') != device_id
                        or plan.get('group_id') != _authority().group_id
                        or plan.get('origin') != _authority().origin):
                    raise MaintenanceError('native_scope_refused', 403)
                db.execute(
                    'UPDATE page_native_tickets SET state=?,device_id=?,chain=?,'
                    'chain_sha256=?,plan_id=?,updated=? WHERE token_sha256=?',
                    ('opened', device_id, encode(value['chain']),
                     sha(encode(value['chain'])), plan['id'], now,
                     ticket['token_sha256']))
        return jsonify(version=1, document=document)

    @app.get('/api/page/native/package/<device_id>/<path:name>',
             endpoint='service.page_native_package')
    @_guard
    def page_native_package(device_id, name):
        text(device_id)
        token = _native_token()
        now = _now()
        with store.connection(write=False) as db:
            ticket = _native_ticket(db, token, now)
            _native_session(db, ticket, now)
            if ticket['state'] not in ('opened', 'approved') or not ticket['plan_id']:
                raise MaintenanceError('native_ticket_open_required', 409)
            chain, plan_id = _json_list(ticket['chain']), ticket['plan_id']
            # Bytes are only served while the same-user device chain still
            # verifies under the current policy, not merely because the ticket
            # hash was presented.
            _, _, _, signer = _publisher_chain(db, chain, ticket['user_id'])
            if ticket['device_id'] != publisher_authority.key_id(signer):
                raise MaintenanceError('native_ticket_bound', 409)

        def download(secret):
            document = _content().page_candidate(secret, plan_id)
            target = next((item for item in document['targets']
                           if item['device_id'] == device_id), None)
            if target is None:
                raise MaintenanceError('file_not_found', 404)
            entry = next((item for item in target['metadata']['publication']['package']['files']
                          if item['path'] == name), None)
            if entry is None:
                raise MaintenanceError('file_not_found', 404)
            payload = _content().page_artifact(secret, plan_id, device_id, name)
            if len(payload) != entry['size'] or sha(payload) != entry['sha256']:
                raise MaintenanceError('publication_integrity', 503)
            return Response(payload, mimetype='application/octet-stream',
                            headers={'Content-Length': str(len(payload))})

        return _native_content(ticket, chain, download)

    @app.post('/api/page/native/approve', endpoint='service.page_native_approve')
    @_guard
    def page_native_approve():
        value = body()
        fields(value, 'id approval chain')
        token = _native_token()
        now = _now()
        approval_sha = sha(encode(value['approval']))
        chain_raw = encode(value['chain'])
        # Phase 1: a short read transaction verifies the ticket, active session,
        # caller chain and native leaf. No Content call runs under this lock.
        with store.connection(write=False) as db:
            ticket = _native_ticket(db, token, now)
            _native_session(db, ticket, now)
            if ticket['state'] not in ('opened', 'committing', 'approved'):
                raise MaintenanceError('native_ticket_open_required', 409)
            if not ticket['plan_id']:
                raise MaintenanceError('native_ticket_open_required', 409)
            if value['id'] != ticket['plan_id']:
                raise MaintenanceError('native_ticket_required', 409)
            if bytes(ticket['chain']) != chain_raw:
                raise MaintenanceError('native_ticket_bound', 409)
            policy_envelope, _, _, signer = _publisher_chain(
                db, value['chain'], ticket['user_id'])
            if ticket['device_id'] != publisher_authority.key_id(signer):
                raise MaintenanceError('native_ticket_bound', 409)
            saved_approval = ticket['approval_sha256']
            saved_receipt = ticket['receipt']
            saved_key = ticket['acceptance_key']
            distribution = (decode(bytes(ticket['distribution']))
                            if ticket['distribution'] is not None else None)
            if ticket['state'] == 'approved' and distribution is not None:
                if saved_approval == approval_sha:
                    return jsonify(version=1, state='approved',
                                   distribution=distribution)
                raise MaintenanceError('native_approval_changed', 409)
            if saved_approval is not None and saved_approval != approval_sha:
                raise MaintenanceError('native_approval_changed', 409)
        receipt = None
        acceptance_key = None
        if saved_receipt is not None and saved_key is not None:
            receipt = decode(bytes(saved_receipt))
            acceptance_key = saved_key
        else:
            # Phase 2: remote candidate, independent byte re-derivation and the
            # exact signed plan check. The Maintenance receipt is persisted in
            # the next short transaction before any Content approval is sent.
            document = _native_content(ticket, value['chain'],
                lambda secret: _content().page_candidate(secret, ticket['plan_id']))
            try:
                plan, _ = publisher_authority.page_approval(
                    value['approval'], value['chain'], policy_envelope,
                    _authority().root, _authority().group_id, _authority().origin,
                    now, known_heads=(), ancestry=document.get('ancestry', []))
            except (TypeError, KeyError, ValueError):
                raise MaintenanceError('native_approval_refused', 403) from None
            if plan != document.get('plan'):
                raise MaintenanceError('native_plan_changed', 409)
            targets = _native_content(ticket, value['chain'], _content().page_targets)
            if ([item['device_id'] for item in targets]
                    != [item['device_id'] for item in plan['targets']]):
                raise MaintenanceError('native_targets_changed', 409)
            files = _native_content(ticket, value['chain'],
                lambda secret: _page_files(secret, document))
            review_module.validate_page(
                document, targets=targets, user_id=ticket['user_id'],
                group_id=_authority().group_id, origin=_authority().origin,
                now=now, files=files)
            with store.connection() as db:
                committing_at = _now()
                current = _native_ticket(db, token, committing_at)
                _native_session(db, current, committing_at)
                _, _, _, signer = _publisher_chain(db, value['chain'], ticket['user_id'])
                if current['device_id'] != publisher_authority.key_id(signer):
                    raise MaintenanceError('native_ticket_bound', 409)
                if current['approval_sha256'] is not None:
                    if current['approval_sha256'] != approval_sha:
                        raise MaintenanceError('native_approval_changed', 409)
                    if current['receipt'] is None:
                        raise MaintenanceError('native_approval_changed', 409)
                    receipt = decode(bytes(current['receipt']))
                    acceptance_key = current['acceptance_key']
                else:
                    signed = _authority().sign_page_receipt(
                        plan, value['approval'], plan['policy_version'],
                        secrets.token_hex(32), committing_at)
                    receipt = signed['receipt']
                    acceptance_key = signed['acceptance_key']
                    db.execute(
                        'UPDATE page_native_tickets SET state=?,approval_sha256=?,'
                        'receipt=?,acceptance_key=?,updated=? WHERE token_sha256=?',
                        ('committing', approval_sha, encode(receipt), acceptance_key,
                         committing_at, current['token_sha256']))
        # Phase 3: forward the exact durable response and never hold a
        # Maintenance transaction across the Content commit. A lost response is
        # safe: the retry reuses this same receipt and Content returns its
        # original generation.
        # Re-check the live session, current-group permission and same-user
        # device chain immediately before the Content commit. A logout,
        # blocking, revocation or scope loss between review and confirmation
        # must not publish even when a signed approval was already prepared.
        def forward(secret):
            with store.connection(write=False) as db:
                forwarding_at = _now()
                current = _native_ticket(db, token, forwarding_at)
                _native_session(db, current, forwarding_at)
                if bytes(current['chain']) != chain_raw:
                    raise MaintenanceError('native_ticket_bound', 409)
                _, _, _, signer = _publisher_chain(db, value['chain'], ticket['user_id'])
                if current['device_id'] != publisher_authority.key_id(signer):
                    raise MaintenanceError('native_ticket_bound', 409)
            return _content().page_approve(
                secret, ticket['plan_id'], value['approval'], value['chain'],
                receipt, acceptance_key)

        try:
            result = _native_content(ticket, value['chain'], forward)
        except ContentRefused as error:
            if error.status in (409, 410):
                raise MaintenanceError('native_plan_changed', 409) from None
            raise
        distribution = result['distribution']
        with store.connection() as db:
            current = _native_ticket(db, token, now)
            _native_session(db, current, now)
            if current['approval_sha256'] != approval_sha:
                raise MaintenanceError('native_approval_changed', 409)
            db.execute(
                'UPDATE page_native_tickets SET state=?,'
                'distribution=?,updated=? WHERE token_sha256=?',
                ('approved', encode(distribution), now, current['token_sha256']))
        return jsonify(version=1, state='approved', distribution=distribution)

    @app.get('/api/page/distribution', endpoint='service.page_distribution')
    @_guard
    def page_distribution():
        if account_feed_enabled():
            row = feed_session(permissions.CONTENT_PUBLISH, touch=False)
            with store.connection(write=False) as db:
                released = db.execute("""SELECT plan_id FROM reviews WHERE user_id=?
                    AND state='committed' AND json_extract(CAST(body AS TEXT), '$.version')=2
                    ORDER BY rowid DESC LIMIT 1""", (row['user_id'],)).fetchone()
            if released is not None:
                status = _content_page(row, lambda secret: _content().page_status(
                    secret, released['plan_id']), feed=True)
                return jsonify(version=1, activation=status['activation'])
            if not row['trusted']:
                return jsonify(version=1, activation=None)
        row = require(permission=permissions.CONTENT_PUBLISH, group=_authority().group_id,
                      touch=False)
        with store.connection(write=False) as db:
            released = db.execute("""SELECT * FROM page_native_tickets
                WHERE user_id=? AND state='approved' AND plan_id IS NOT NULL
                ORDER BY updated DESC,rowid DESC LIMIT 1""", (row['user_id'],)).fetchone()
            if released is None:
                return jsonify(version=1, activation=None), 200, {'Cache-Control': 'no-store'}
            chain = _json_list(released['chain'])
            _, _, _, signer = _publisher_chain(db, chain, row['user_id'])
            if released['device_id'] != publisher_authority.key_id(signer):
                raise MaintenanceError('native_ticket_bound', 409)
        # The current trusted session controls access; the old ticket supplies
        # only the verified public chain and the exact committed plan identity.
        subject = dict(released, session_id=row['id'])
        status = _native_content(subject, chain, lambda secret: _content().page_status(
            secret, released['plan_id']))
        return jsonify(version=1, activation=status['activation']), 200, {'Cache-Control': 'no-store'}

    @app.post('/api/page/publish', endpoint='service.page_publish')
    @_guard
    def page_publish():
        if not account_feed_enabled():
            raise MaintenanceError('native_approval_required', 409)
        account_feed_origin()
        value = body()
        fields(value, 'id confirm')
        if value['confirm'] is not True:
            raise MaintenanceError('explicit_publish_required', 400)
        row = feed_session(permissions.CONTENT_PUBLISH)
        identity = text(value['id'], 64)

        def checked_review(db):
            item = db.execute('SELECT * FROM reviews WHERE id=?', (identity,)).fetchone()
            if item is None:
                raise MaintenanceError('review_not_found', 404)
            if item['user_id'] != row['user_id'] or item['session_id'] != row['id']:
                raise MaintenanceError('review_scope_refused', 403)
            if item['expires'] <= _now():
                raise MaintenanceError('review_expired', 410)
            live = _publication_session(db, item, _now(), account_feed=True)
            account_feed_grant(db, live)
            return item

        def saved_signature(db, item):
            # Multiple sessions can review the same immutable plan. They may
            # only submit their own review and share the single commit nonce.
            if item['approval'] is not None:
                return item
            return db.execute('''SELECT * FROM reviews WHERE plan_id=? AND user_id=?
                AND state IN ('signed', 'committed') ORDER BY rowid LIMIT 1''',
                (item['plan_id'], item['user_id'])).fetchone()

        with store.connection(write=False) as db:
            item = checked_review(db)
            document = decode(bytes(item['body']))
            targets = _json_list(item['targets'])
            if document.get('version') != 2 or document['plan']['id'] != item['plan_id']:
                raise MaintenanceError('review_kind_refused', 409)
            digest = review_module.ticket_digest(document, targets, row['user_id'])
            if not hmac.compare_digest(digest, item['digest']):
                raise MaintenanceError('review_changed', 409)
            signed = saved_signature(db, item)
        plan = document['plan']
        if signed is None:
            def revalidate(secret):
                current = _content().page_candidate(secret, plan['id'])
                if current != document or _content().page_targets(secret) != targets:
                    raise MaintenanceError('review_changed', 409)
                account_feed_view(row, current, targets, _page_files(secret, current))

            _content_page(row, revalidate, feed=True)
            with store.connection() as db:
                item = checked_review(db)
                preexisting = saved_signature(db, item)
                if preexisting is None:
                    approval = _authority().sign_page_publication(
                        db, row['user_id'], plan, targets, _now())
                    receipt = _authority().sign_page_receipt(
                        plan, approval['approval'], plan['policy_version'], secrets.token_hex(32), _now())
                    db.execute("UPDATE reviews SET state='signed', approval=?, receipt=? WHERE id=?",
                               (encode(approval), encode(receipt), identity))
                    signed = db.execute('SELECT * FROM reviews WHERE id=?', (identity,)).fetchone()
                else:
                    signed = preexisting

        approval = decode(bytes(signed['approval']))
        receipt = decode(bytes(signed['receipt']))

        def forward(secret):
            with store.connection(write=False) as db:
                checked_review(db)
                grant = _authority().authorize_page_plan(db, row['user_id'], plan, targets, _now())
                if grant['chain'] != approval['chain']:
                    raise MaintenanceError('publication_policy_changed', 409)
            return _content().page_approve(secret, plan['id'], approval['approval'],
                                           approval['chain'], receipt['receipt'], receipt['acceptance_key'])

        distribution = _content_page(row, forward, feed=True)['distribution']
        with store.connection() as db:
            committed = db.execute("SELECT 1 FROM reviews WHERE plan_id=? AND state='committed'",
                                   (plan['id'],)).fetchone()
            db.execute("UPDATE reviews SET state='committed', approval=?, receipt=?, commit_reference=? "
                       "WHERE id=?", (signed['approval'], signed['receipt'], plan['id'], identity))
            if committed is None:
                store.audit(db, 'account_feed_published', row['user_id'], plan['id'])
        return jsonify(version=1, state='committed', distribution=distribution)

    @app.get('/api/page/review/<identity>/status', endpoint='service.page_review_status')
    @_guard
    def page_review_status(identity):
        managed = account_feed_enabled()
        row = feed_session(permissions.CONTENT_PUBLISH) if managed else require(trusted=False)
        with store.connection(write=False) as db:
            item = db.execute('SELECT * FROM reviews WHERE id=?', (identity,)).fetchone()
        if (item is None or item['user_id'] != row['user_id']
                or (managed and item['session_id'] != row['id'])):
            raise MaintenanceError('review_not_found', 404)
        return jsonify(version=1, state=item['state'], commit=item['commit_reference'])

    @app.get('/api/drafts', endpoint='service.drafts')
    @_guard
    def drafts():
        row = require(permission=permissions.CONTENT_EDIT)
        secret = _content_secret(row)
        value = _content().drafts(secret)
        return jsonify(version=1, objects=value['objects'], settings=value['settings'])

    @app.post('/api/draft', endpoint='service.draft_save')
    @_guard
    def draft_save():
        value = body()
        fields(value, 'identity expected_version payload dependencies')
        row = require(permission=permissions.CONTENT_EDIT, group=_authority().group_id)
        result = _content_page(row, lambda secret: _content().save_draft(
            secret, value['identity'], value['expected_version'], value['payload'],
            value['dependencies']))
        return jsonify(version=1, version_number=result['version_number'])

    @app.post('/api/draft/ready', endpoint='service.draft_ready')
    @_guard
    def draft_ready():
        value = body()
        fields(value, 'identity version')
        row = require(permission=permissions.CONTENT_EDIT, group=_authority().group_id)
        _content_page(row, lambda secret: _content().ready_draft(
            secret, value['identity'], value['version']))
        return jsonify(version=1, state='ready')

    @app.post('/api/settings', endpoint='service.settings_save')
    @_guard
    def settings_save():
        value = body()
        fields(value, 'expected_version values')
        row = require(permission=permissions.CONTENT_EDIT)
        secret = _content_secret(row)
        result = _content().save_settings(secret, value['expected_version'], value['values'])
        return jsonify(version=1, version_number=result['version_number'])

    @app.post('/api/review', endpoint='service.review')
    @_guard
    def start_review():
        value = body()
        fields(value, 'selected parents')
        row = require(permission=permissions.CONTENT_PUBLISH)
        secret = _content_secret(row)
        current = _content().targets(secret)
        with store.connection() as db:
            granted = _authority().grant(db, row['user_id'])
        scope = granted['grant'].get('scope')
        if scope is not None:
            if not {item['device_id'] for item in current} <= set(scope['targets']):
                raise MaintenanceError('publication_targets_outside_scope', 403)
        prepared = _content().prepare(secret, value['selected'], current, value['parents'])
        document = prepared['document']
        view = review_module.validate(document, targets=current, user_id=row['user_id'],
                                     group_id=_authority().group_id,
                                     origin=_authority().origin, now=_now())
        identity = secrets.token_hex(32)
        digest = review_module.ticket_digest(document, current, row['user_id'])
        expires = min(int(prepared['expires']), _now() + 15 * 60)
        with store.connection() as db:
            db.execute('INSERT INTO reviews VALUES (?,?,?,?,?,?,?,?,?,?,NULL,NULL,NULL)',
                       (identity, row['id'], row['user_id'], prepared['id'], digest,
                        encode(document), encode(current), _now(), expires, 'reviewed'))
        return jsonify(version=1, id=identity, review=view,
                       expires=expires, csrf=csrf_token())

    @app.get('/api/review/<identity>', endpoint='service.review_get')
    @_guard
    def get_review(identity):
        row = require(permission=permissions.CONTENT_PUBLISH)
        text(identity)
        with store.connection(write=False) as db:
            item = db.execute('SELECT * FROM reviews WHERE id=?', (identity,)).fetchone()
        if item is None:
            raise MaintenanceError('review_not_found', 404)
        if item['user_id'] != row['user_id']:
            raise MaintenanceError('review_scope_refused', 403)
        document = decode(bytes(item['body']))
        view = review_module.validate(document, targets=_json_list(item['targets']),
                                     user_id=row['user_id'],
                                     group_id=_authority().group_id,
                                     origin=_authority().origin, now=_now())
        return jsonify(version=1, id=identity, state=item['state'], review=view,
                       expires=item['expires'])

    @app.post('/api/publish', endpoint='service.publish')
    @_guard
    def publish():
        value = body()
        fields(value, 'id confirm')
        if value['confirm'] is not True:
            raise MaintenanceError('explicit_publish_required', 400)
        row = require(permission=permissions.CONTENT_PUBLISH)
        text(value['id'])
        with store.connection() as db:
            item = db.execute('SELECT * FROM reviews WHERE id=?', (value['id'],)).fetchone()
            if item is None:
                raise MaintenanceError('review_not_found', 404)
            if item['user_id'] != row['user_id'] or item['session_id'] != row['id']:
                raise MaintenanceError('review_scope_refused', 403)
            if item['expires'] <= _now():
                raise MaintenanceError('review_expired', 410)
            document = decode(bytes(item['body']))
            targets = _json_list(item['targets'])
            digest = review_module.ticket_digest(document, targets, row['user_id'])
            if not hmac.compare_digest(digest, item['digest']):
                raise MaintenanceError('review_changed', 409)
            view = review_module.validate(document, targets=targets, user_id=row['user_id'],
                                          group_id=_authority().group_id,
                                          origin=_authority().origin, now=_now())
            if item['approval'] is None:
                signed = _authority().sign_publication(db, row['user_id'],
                                                       document['plan'], targets, _now())
                nonce = secrets.token_hex(32)
                receipt = _authority().sign_receipt(document['plan'], signed['approval'],
                                                    document['plan']['policy_version'], nonce,
                                                    _now())
                db.execute('UPDATE reviews SET state=?, approval=?, receipt=? WHERE id=?',
                           ('signed', encode(signed), encode(receipt), value['id']))
                item = db.execute('SELECT * FROM reviews WHERE id=?', (value['id'],)).fetchone()
            signed = decode(bytes(item['approval']))
            receipt = decode(bytes(item['receipt']))
        try:
            result = _content().approve(document['plan']['id'], signed['approval'],
                                        signed['chain'], receipt['receipt'],
                                        receipt['acceptance_key'])
        except ContentRefused as error:
            with store.connection() as db:
                db.execute("UPDATE reviews SET state='signed' WHERE id=?", (value['id'],))
            return jsonify(version=1, state='signed', pending=True, error=error.code), 202
        with store.connection() as db:
            db.execute("UPDATE reviews SET state='committed', commit_reference=? WHERE id=?",
                       (result['distribution']['package_id'], value['id']))
        return jsonify(version=1, state='committed', confirmation=view['confirmation'],
                       distribution=result['distribution'])

    @app.get('/api/review/<identity>/status', endpoint='service.review_status')
    @_guard
    def review_status(identity):
        row = require(trusted=False)
        with store.connection(write=False) as db:
            item = db.execute('SELECT * FROM reviews WHERE id=?', (identity,)).fetchone()
        if item is None or item['user_id'] != row['user_id']:
            raise MaintenanceError('review_not_found', 404)
        return jsonify(version=1, state=item['state'], commit=item['commit_reference'])

    @app.post('/api/tls/renew', endpoint='service.tls_renew')
    @_guard
    def tls_renew():
        issuer = app.extensions.get('maintenance_tls_authority')
        if issuer is None:
            raise MaintenanceError('tls_issuer_unconfigured', 503)
        raw = request.get_data(cache=True)
        if len(raw) > 32768:
            raise MaintenanceError('request_limit', 413)
        issuer.authenticate(request.headers, raw, request.method, request.path)
        value = body(limit=32768)
        fields(value, 'csr')
        return jsonify(version=1, **issuer.issue('content', value['csr']))

    # -- maintenance cycle / relocation -------------------------------------
    @app.get('/api/maintenance/authority/request', endpoint='service.maintenance_authority_request')
    @_guard
    def maintenance_authority_request():
        from .offline import export_request

        actor = require(permission=permissions.SERVICE_RELOCATE)
        return jsonify(version=1, **export_request(app, actor['user_id']))

    @app.post('/api/maintenance/authority', endpoint='service.maintenance_authority')
    @_guard
    def maintenance_authority():
        actor = require(permission=permissions.SERVICE_RELOCATE)
        value = body()
        fields(value, 'user chain policy root_pin confirm' + (' lan' if isinstance(value, dict) and 'lan' in value else ''))
        # Human administrator authentication does not mint signing authority.
        # The supplied public package must authorize the retained endpoint key.
        from .offline import apply_public
        bundle = {name:value[name] for name in ('chain','policy','lan') if name in value}
        result = apply_public(app, value['user'], bundle, root_pin=value['root_pin'],
                              confirm=value['confirm'], actor=actor['user_id'])
        app.extensions['maintenance_content_sessions'].clear()
        with native_content_lock:
            native_content_sessions.clear()
        from .authority_delivery import flush
        try:
            delivered = flush(store, _content())
        except ContentRefused:
            delivered = False
        return jsonify(version=1, recovered=result, delivery_pending=not delivered), (200 if delivered else 202)

    @app.get('/api/maintenance', endpoint='service.maintenance')
    @_guard
    def maintenance():
        return jsonify(version=1, maintenance=cycle.status(store),
                       recovery=cycle.recovery(store),
                       authority_lifecycle=cycle.authority_status(store, app.config))

    @app.post('/api/maintenance/record', endpoint='service.maintenance_record')
    @_guard
    def maintenance_record():
        require(permission=permissions.SERVICE_RELOCATE)
        value = body()
        fields(value, 'confirm')
        if value['confirm'] is not True:
            raise MaintenanceError('confirmation_required')
        return jsonify(version=1, maintenance=cycle.record(store, _now()))

    @app.get('/api/relocate/manifest', endpoint='service.relocate_manifest')
    @_guard
    def relocate_manifest():
        placement = store.placement()
        with store.connection(write=False) as db:
            local = dict(
                placement=placement,
                users=[dict(row) for row in db.execute(
                    'SELECT id,role,blocked FROM users ORDER BY id')],
                grants=[dict(row) for row in db.execute(
                    'SELECT subject_type,subject_id,bundle,CAST(groups AS TEXT) AS groups '
                    'FROM grants ORDER BY id')],
                reviewer_keys=[dict(row) for row in db.execute(
                    'SELECT user_id,device_id,role,expires FROM keys ORDER BY user_id')],
                placement_generation=(placement or {}).get('generation'))
        local['digest'] = sha(encode(local))
        return jsonify(version=1, local=local, content=_content().manifest())

    @app.post('/api/relocate/fence', endpoint='service.relocate_fence')
    @_guard
    def relocate_fence():
        row = require(permission=permissions.SERVICE_RELOCATE)
        value = body()
        fields(value, 'generation origin reason')
        generation = int(value['generation'])
        placement = store.placement()
        if placement is None or placement['generation'] != generation:
            raise MaintenanceError('placement_generation_conflict', 409)
        # Only the moved side is fenced. Its counterpart keeps serving delivery and
        # storage; a content-side move fences the content service through its own API.
        local = store.fence(value['reason'], handoff=True)
        return jsonify(version=1, state='fenced', local=local, generation=generation,
                       origin=value['origin'])

    @app.post('/api/relocate/redeem', endpoint='service.relocate_redeem')
    @_guard
    def relocate_redeem():
        """Single-use cutover claim; reachable only at the fenced source."""
        value = body()
        fields(value, 'transfer secret destination')
        if not store.fenced():
            raise MaintenanceError('placement_not_fenced', 409)
        result = store.redeem_transfer(value['transfer'], value['secret'],
                                       value['destination'], _now())
        return jsonify(version=1, **result)

    @app.post('/api/relocate/activate', endpoint='service.relocate_activate')
    @_guard
    def relocate_activate():
        value = body()
        fields(value, 'generation fence origin')
        with store.connection() as db:
            live = db.execute('SELECT id FROM users WHERE blocked=0').fetchall()
        if not live:
            raise MaintenanceError('relocation_requires_accounts', 409)
        store.activate(value['generation'], value['fence'], value['origin'],
                       transfer=value.get('transfer'))
        return jsonify(version=1, state='active')

    from .diagnostics import configure as configure_diagnostics
    group = app.extensions['maintenance_authority'].group_id

    def require_diagnostics():
        # A current signing policy is unnecessary to read technical events.
        row = require()
        with store.connection() as db:
            permissions.require(db, row['user_id'], permissions.ACCOUNT_GRANT, group)

    configure_diagnostics(app, group, require_diagnostics, _guard)
    return app


if __name__ == '__main__':
    raise SystemExit('Use tools/kiosk_maintenance_setup.py to create a configured service.')
