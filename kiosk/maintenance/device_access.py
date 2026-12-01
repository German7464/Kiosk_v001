"""Device-bound Maintenance access over the already verified site transport.

The native credential never enters the browser. A short-lived voucher attaches
one browser to the registration that minted it. Human codes only select a
pending login, and never authenticate a TLS peer or unlock any credential.
"""
from functools import wraps
import hashlib
import hmac
from pathlib import Path
import re
import secrets

from flask import current_app, g, jsonify, render_template, request, Response, session

from kiosk.delivery.onboarding import split_code
from kiosk.delivery.protocol import DeliveryError, fields
from kiosk.display.qr_pairing import qr_png_bytes
from . import permissions, sessions
from .content import ContentRefused
from .store import MaintenanceError

COOKIE = 'kiosk_device_access'
BROWSER_SECONDS = 86400
CODE_SECONDS = 300
VOUCHER_SECONDS = 60
REMEMBER_SECONDS = 30 * 86400
MAX_PENDING = 256
TOKEN = re.compile(r'[0-9a-f]{64}')
CODE = re.compile(r'[0-9]{10}')
JOIN_ID = re.compile(r'[0-9a-f]{32}')
SCHEMA = """
CREATE TABLE IF NOT EXISTS access_vouchers (
    digest TEXT PRIMARY KEY, device TEXT NOT NULL, registration TEXT NOT NULL,
    group_id TEXT NOT NULL, expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS access_browsers (
    digest TEXT PRIMARY KEY, terminal TEXT NOT NULL, device TEXT NOT NULL,
    registration TEXT NOT NULL, group_id TEXT NOT NULL, expires INTEGER NOT NULL,
    resume_until INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS access_sessions (
    session_id TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
    device TEXT NOT NULL, registration TEXT NOT NULL, group_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS access_requests (
    id TEXT PRIMARY KEY, browser TEXT NOT NULL, code TEXT NOT NULL UNIQUE,
    expires INTEGER NOT NULL, approved_by TEXT, consumed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS access_remembered (
    id TEXT NOT NULL UNIQUE, device TEXT NOT NULL, registration TEXT NOT NULL,
    group_id TEXT NOT NULL, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    epoch INTEGER NOT NULL, trusted INTEGER NOT NULL, expires INTEGER NOT NULL,
    PRIMARY KEY (device, registration, user_id)
);
CREATE TABLE IF NOT EXISTS access_join_offers (
    digest TEXT PRIMARY KEY, request_id TEXT NOT NULL, device TEXT NOT NULL,
    group_id TEXT NOT NULL, approved_by TEXT NOT NULL, expires INTEGER NOT NULL,
    consumed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS access_join_vouchers (
    digest TEXT PRIMARY KEY, offer TEXT NOT NULL
);
"""


def _digest(token):
    return hashlib.sha256(token.encode('ascii')).hexdigest()


def _token(value):
    if not isinstance(value, str) or not TOKEN.fullmatch(value):
        raise MaintenanceError('device_access_binding_required', 403)
    return value


def _store():
    return current_app.extensions['maintenance_store']


def _identity(proof):
    try:
        result = current_app.extensions['maintenance_content'].device_access(**proof)
    except ContentRefused as error:
        if error.status in (401, 403, 404):
            raise MaintenanceError('device_access_revoked', 401) from None
        raise
    authority = current_app.extensions['maintenance_authority']
    if result['group'] != authority.group_id:
        raise MaintenanceError('device_access_group_refused', 403)
    return result


def _verify(row):
    binding = (row['device'], row['registration'], row['group_id'])
    checked = getattr(g, 'device_access_checked', set())
    if binding not in checked:
        result = _identity(dict(device=binding[0], registration=binding[1]))
        if (result['device'], result['registration'], result['group']) != binding:
            raise MaintenanceError('device_access_revoked', 401)
        g.device_access_checked = checked | {binding}


def check_session(db, row):
    """Check all device bindings in the approval chain before using a session."""
    identity = row['id']
    seen = set()
    while identity and identity not in seen and len(seen) < 33:
        seen.add(identity)
        bound = db.execute('SELECT * FROM access_sessions WHERE session_id=?', (identity,)).fetchone()
        if bound is not None:
            _verify(bound)
            if bound['group_id'] not in permissions.groups_for(db, row['user_id']):
                raise MaintenanceError('device_access_group_refused', 403)
        if identity == row['id']:
            identity = row['parent']
        else:
            ancestor = db.execute('SELECT parent FROM sessions WHERE id=?', (identity,)).fetchone()
            identity = ancestor['parent'] if ancestor is not None else None
    if identity:
        raise MaintenanceError('device_access_binding_required', 403)


def browser(terminal, *, required=False):
    key = request.cookies.get(COOKIE, '')
    if not key:
        if required:
            raise MaintenanceError('device_access_binding_required', 403)
        return None
    with _store().connection(write=False) as db:
        row = db.execute('SELECT * FROM access_browsers WHERE digest=? AND terminal=?',
                         (_digest(_token(key)), terminal)).fetchone()
    if row is None or row['expires'] <= _store().now():
        raise MaintenanceError('device_access_binding_expired', 410)
    _verify(row)
    return row


def bind(db, row, device):
    if device is None:
        return
    if device['group_id'] not in permissions.groups_for(db, row['user_id']):
        raise MaintenanceError('device_access_group_refused', 403)
    binding = (device['device'], device['registration'], device['group_id'])
    old = db.execute('SELECT device,registration,group_id FROM access_sessions WHERE session_id=?',
                     (row['id'],)).fetchone()
    if old is not None and tuple(old) != binding:
        raise MaintenanceError('device_access_binding_required', 403)
    if old is None:
        db.execute('INSERT INTO access_sessions VALUES (?,?,?,?)', (row['id'], *binding))


def _approval(db, sid, now):
    row = db.execute('SELECT * FROM sessions WHERE id=?', (sid,)).fetchone()
    if (row is None or row['state'] != 'active' or not row['trusted']
            or sessions._invalid(db, row, now) is not None
            or not sessions._ancestors_valid(db, row, now)):
        raise MaintenanceError('device_access_approval_expired', 410)
    check_session(db, row)
    return row


def _active_user(db, user, group):
    row = db.execute('SELECT * FROM users WHERE id=? AND blocked=0', (user,)).fetchone()
    if row is None or group not in permissions.groups_for(db, user):
        raise MaintenanceError('device_access_group_refused', 403)
    return row


def _saved(db, device, now):
    if device is None:
        return []
    rows = db.execute(
        'SELECT a.*,u.display_name FROM access_remembered a JOIN users u ON a.user_id=u.id '
        'WHERE a.device=? AND a.registration=? AND a.expires>? AND a.epoch=u.auth_epoch '
        'AND u.blocked=0 ORDER BY u.display_name,u.id LIMIT 64',
        (device['device'], device['registration'], now))
    return [dict(id=row['id'], name=row['display_name'] or row['user_id']) for row in rows
            if row['group_id'] in permissions.groups_for(db, row['user_id'])]


def register(app, store, *, guard, body, terminal_id, csrf_token, require, discard_editor):
    with store.connection() as db:
        db.executescript(SCHEMA)

    def json_body(names=''):
        value = body(2048)
        fields(value, names)
        return value

    def sign_in(db, user, device, method, *, trusted, parent=None, lifetime=None):
        active = session.get('maintenance_secret')
        if active:
            sessions.end(store, db, active, 'account_switched')
        secret, created = sessions._create(
            db, user, terminal_id(), store.now(), method, trusted, temporary=True,
            parent=parent, connection=None, remote=request.remote_addr or '',
            agent=request.user_agent.string, lifetime=lifetime)
        bind(db, created, device)
        return secret

    def signed_in(secret):
        session.clear()
        session['maintenance_secret'] = secret
        return jsonify(version=1, state='signed_in', csrf=csrf_token())

    def route(path, method='POST'):
        def decorate(fn):
            return app.route('/api/device-access/' + path, methods=[method],
                             endpoint='device_access.' + fn.__name__)(guard(fn))
        return decorate

    @route('native')
    def native():
        value = body(2048)
        if not isinstance(value, dict) or set(value) not in (
                {'credential'}, {'credential', 'login_ticket'}):
            raise MaintenanceError('device_access_binding_required', 403)
        if request.headers.get('Cookie') or request.headers.get('Origin'):
            raise MaintenanceError('device_access_native_required', 403)
        now = store.now()
        proof = {'credential': _token(value['credential'])}
        offer = None
        if 'login_ticket' in value:
            secret = _digest(_token(value['login_ticket']))
            with store.connection(write=False) as db:
                offer = db.execute('SELECT * FROM access_join_offers WHERE digest=? AND expires>? '
                                   'AND consumed=0', (secret, now)).fetchone()
                if offer is None:
                    raise MaintenanceError('onboarding_login_refused', 403)
                _approval(db, offer['approved_by'], now)
            proof['onboarding'] = offer['request_id']
        found = _identity(proof)
        if offer is not None and (found['device'] != offer['device'] or found['group'] != offer['group_id']):
            raise MaintenanceError('onboarding_login_refused', 403)
        voucher = secrets.token_hex(32)
        with store.connection() as db:
            db.execute('DELETE FROM access_vouchers WHERE expires<=?', (now,))
            db.execute('DELETE FROM access_join_vouchers WHERE digest NOT IN (SELECT digest FROM access_vouchers)')
            if db.execute('SELECT COUNT(*) FROM access_vouchers').fetchone()[0] >= MAX_PENDING:
                raise MaintenanceError('device_access_capacity', 429)
            db.execute('INSERT INTO access_vouchers VALUES (?,?,?,?,?)',
                       (_digest(voucher), found['device'], found['registration'],
                        found['group'], now + VOUCHER_SECONDS))
            if offer is not None:
                db.execute('INSERT INTO access_join_vouchers VALUES (?,?)',
                           (_digest(voucher), offer['digest']))
        return jsonify(version=1, voucher=voucher)

    @app.get('/device-access/open', endpoint='device_access.open')
    def open_page():
        return render_template('device_access_open.html', csrf=csrf_token())

    @route('attach')
    def attach():
        voucher = _digest(_token(json_body('voucher')['voucher']))
        now = store.now()
        with store.connection(write=False) as db:
            found = db.execute('SELECT * FROM access_vouchers WHERE digest=? AND expires>?',
                               (voucher, now)).fetchone()
        if found is None:
            raise MaintenanceError('device_access_voucher_expired', 410)
        _verify(found)
        key = secrets.token_hex(32)
        old_id = None
        personal = None
        with store.connection() as db:
            if not db.execute('DELETE FROM access_vouchers WHERE digest=? AND expires>?',
                              (voucher, now)).rowcount:
                raise MaintenanceError('device_access_voucher_expired', 410)
            db.execute('DELETE FROM access_browsers WHERE expires<=? OR terminal=?',
                       (now, terminal_id()))
            if db.execute('SELECT COUNT(*) FROM access_browsers').fetchone()[0] >= 4096:
                raise MaintenanceError('device_access_capacity', 429)
            active = session.get('maintenance_secret')
            if active:
                row = db.execute('SELECT * FROM sessions WHERE secret_sha256=?',
                                 (_digest(active),)).fetchone()
                if row is not None:
                    bound = db.execute('SELECT * FROM access_sessions WHERE session_id=?',
                                       (row['id'],)).fetchone()
                    if (bound is None or bound['device'] != found['device']
                            or bound['registration'] != found['registration']):
                        sessions._end(db, row['id'], 'device_binding_changed')
                        old_id = row['id']
            db.execute('INSERT INTO access_browsers VALUES (?,?,?,?,?,?,?)',
                       (_digest(key), terminal_id(), found['device'], found['registration'],
                        found['group_id'], now + BROWSER_SECONDS, now + VOUCHER_SECONDS))
            linked = db.execute('SELECT offer FROM access_join_vouchers WHERE digest=?', (voucher,)).fetchone()
            if linked is not None:
                db.execute('DELETE FROM access_join_vouchers WHERE digest=?', (voucher,))
                offer = db.execute('SELECT * FROM access_join_offers WHERE digest=? '
                                   'AND expires>? AND consumed=0', (linked['offer'], now)).fetchone()
                if (offer is None or offer['device'] != found['device']
                        or offer['group_id'] != found['group_id']):
                    raise MaintenanceError('onboarding_login_refused', 403)
                parent = _approval(db, offer['approved_by'], now)
                user = _active_user(db, parent['user_id'], found['group_id'])
                lifetime = min(sessions.TEMPORARY_SECONDS, parent['expires'] - now)
                personal = sign_in(db, user, found, 'approved', trusted=True,
                                   parent=parent['id'], lifetime=lifetime)
                db.execute('UPDATE access_join_offers SET consumed=1 WHERE digest=?',
                           (offer['digest'],))
        if old_id is not None:
            discard_editor(old_id)
            session.clear()
        if personal is not None:
            session.clear()
            session['maintenance_secret'] = personal
        response = jsonify(version=1, csrf=csrf_token())
        response.set_cookie(COOKIE, key, secure=True, httponly=True, samesite='Strict')
        return response

    @route('state', 'GET')
    def status():
        device = browser(terminal_id())
        now = store.now()
        with store.connection(write=False) as db:
            saved = _saved(db, device, now) if device and device['resume_until'] > now else []
        return jsonify(version=1, connected=device is not None, saved=saved)

    @route('start')
    def start():
        json_body()
        device = browser(terminal_id(), required=True)
        now = store.now()
        with store.connection() as db:
            db.execute('DELETE FROM access_requests WHERE expires<=? OR browser=?',
                       (now, device['digest']))
            if db.execute('SELECT COUNT(*) FROM access_requests').fetchone()[0] >= MAX_PENDING:
                raise MaintenanceError('device_access_capacity', 429)
            for _ in range(10):
                code = f'{secrets.randbelow(10**10):010d}'
                if db.execute('SELECT 1 FROM access_requests WHERE code=?', (code,)).fetchone() is None:
                    break
            else:
                raise MaintenanceError('device_access_capacity', 429)
            identity = secrets.token_hex(32)
            db.execute('INSERT INTO access_requests(id,browser,code,expires) VALUES (?,?,?,?)',
                       (identity, device['digest'], code, now + CODE_SECONDS))
        return jsonify(version=1, id=identity, code=code, expires=now + CODE_SECONDS,
                       device=device['device'], group=device['group_id'])

    @route('qr/<identity>', 'GET')
    def qr(identity):
        device = browser(terminal_id(), required=True)
        with store.connection(write=False) as db:
            row = db.execute('SELECT * FROM access_requests WHERE id=? AND browser=? AND expires>? '
                             'AND approved_by IS NULL AND consumed=0',
                             (_token(identity), device['digest'], store.now())).fetchone()
        if row is None:
            raise MaintenanceError('device_access_request_expired', 410)
        return Response(qr_png_bytes('kiosk-device-access:' + row['code']), mimetype='image/png')

    def request_for_phone(db, value, user, now):
        code = value['code']
        if not isinstance(code, str) or not CODE.fullmatch(code):
            raise MaintenanceError('device_access_code_refused', 403)
        target = db.execute(
            'SELECT a.id AS request_id,a.expires AS code_expires,a.approved_by,b.* '
            'FROM access_requests a JOIN access_browsers b ON a.browser=b.digest '
            'WHERE a.code=? AND a.expires>? AND b.expires>? AND a.consumed=0',
            (code, now, now)).fetchone()
        if target is None:
            raise MaintenanceError('device_access_code_refused', 403)
        if target['approved_by'] is not None:
            raise MaintenanceError('device_access_code_used', 409)
        _active_user(db, user['user_id'], target['group_id'])
        _verify(target)
        origin = db.execute('SELECT device FROM access_sessions WHERE session_id=?',
                            (user['id'],)).fetchone()
        if target['terminal'] == user['terminal_id'] or (origin and origin['device'] == target['device']):
            raise MaintenanceError('device_access_self_approval_refused', 403)
        return target

    def limited(approver):
        limiter = app.extensions['device_access_code_limiter']
        if limiter.reserve(request.remote_addr or 'unknown', approver['user_id']):
            raise MaintenanceError('device_access_attempt_limit', 429)

    def phone_join(code, approver, identity=None):
        try:
            locator, _ = split_code(code)
        except DeliveryError as error:
            raise MaintenanceError(error.code, error.status) from None
        selector = dict(locator=locator)
        if identity is not None:
            if not isinstance(identity, str) or not JOIN_ID.fullmatch(identity):
                raise MaintenanceError('onboarding_input_refused')
            selector['id'] = identity
        content = current_app.extensions['maintenance_content']
        exact = content.device_onboarding('review', selector)
        if exact['group'] != current_app.extensions['maintenance_authority'].group_id:
            raise MaintenanceError('device_access_group_refused', 403)
        with store.connection(write=False) as db:
            permissions.require(db, approver['user_id'], permissions.DEVICE_ENROLL, exact['group'])
        return exact

    @route('onboarding/review')
    def join_review():
        authority = current_app.extensions['maintenance_authority']
        approver = require(permissions.DEVICE_ENROLL, group=authority.group_id)
        limited(approver)
        value = body(2048)
        fields(value, 'code id' if 'id' in value else 'code')
        if 'id' in value and value['id'] is None:
            raise MaintenanceError('onboarding_input_refused')
        return jsonify(phone_join(value['code'], approver, value.get('id')))

    @route('onboarding/approve')
    def join_approve():
        value = json_body('code id allow_login')
        if (type(value['allow_login']) is not bool or not isinstance(value['id'], str)
                or not JOIN_ID.fullmatch(value['id'])):
            raise MaintenanceError('onboarding_input_refused')
        authority = current_app.extensions['maintenance_authority']
        approver = require(permissions.DEVICE_ENROLL, group=authority.group_id)
        limited(approver)
        exact = phone_join(value['code'], approver, value['id'])
        if not hmac.compare_digest(exact['id'], value['id']):
            raise MaintenanceError('device_access_binding_refused', 403)
        ca_path = Path(app.config.get('ONBOARDING_MAINTENANCE_CA_FILE') or app.config['CONTENT_CA_FILE'])
        ca = ca_path.read_text(encoding='ascii')
        if len(ca) > 8192 or ca.count('-----BEGIN CERTIFICATE-----') != 1:
            raise MaintenanceError('onboarding_site_refused', 503)
        site = dict(maintenance_origin=app.config['MAINTENANCE_ORIGIN'], maintenance_ca=ca,
                    publisher_root=authority.public)
        ticket = None
        now = store.now()
        login = None
        if value['allow_login']:
            with store.connection() as db:
                parent = _approval(db, approver['id'], now)
                user = _active_user(db, parent['user_id'], exact['group'])
                ticket = secrets.token_hex(32)
                login = dict(name=(user['display_name'] or user['id'])[:80], ticket=ticket)
                db.execute('DELETE FROM access_join_offers WHERE expires<=?', (now,))
                if db.execute('SELECT COUNT(*) FROM access_join_offers').fetchone()[0] >= MAX_PENDING:
                    raise MaintenanceError('device_access_capacity', 429)
                db.execute('INSERT INTO access_join_offers VALUES (?,?,?,?,?,?,0)', (
                    _digest(ticket), exact['id'], exact['device_id'], exact['group'],
                    parent['id'], exact['expires']))
        try:
            content = current_app.extensions['maintenance_content']
            result = content.device_onboarding('approve', dict(id=exact['id'], code=value['code'],
                                                               site=site, login=login))
        except ContentRefused as error:
            if ticket is not None and 400 <= error.status < 500:
                with store.connection() as db:
                    db.execute('DELETE FROM access_join_offers WHERE digest=?', (_digest(ticket),))
            raise
        with store.connection() as db:
            store.audit(db, 'device_join_confirmed', approver['user_id'], exact['device_id'])
        return jsonify(result)

    @route('review')
    def review():
        user = require()
        limited(user)
        value = json_body('code')
        with store.connection(write=False) as db:
            target = request_for_phone(db, value, user, store.now())
        return jsonify(version=1, id=target['request_id'], device=target['device'],
                       group=target['group_id'], expires=target['code_expires'])

    @route('approve')
    def approve():
        user = require()
        limited(user)
        value = json_body('id code')
        with store.connection() as db:
            _approval(db, user['id'], store.now())
            target = request_for_phone(db, value, user, store.now())
            if not hmac.compare_digest(_token(value['id']), target['request_id']):
                raise MaintenanceError('device_access_binding_refused', 403)
            db.execute('UPDATE access_requests SET approved_by=? WHERE id=?',
                       (user['id'], target['request_id']))
            store.audit(db, 'device_access_approved', user['user_id'], target['device'])
        return jsonify(version=1, state='approved')

    def pending(db, device, identity, now):
        row = db.execute('SELECT * FROM access_requests WHERE id=? AND browser=? AND expires>? AND consumed=0',
                         (_token(identity), device['digest'], now)).fetchone()
        if row is None:
            raise MaintenanceError('device_access_request_expired', 410)
        return row

    @route('poll')
    def poll():
        value = json_body('id')
        device = browser(terminal_id(), required=True)
        now = store.now()
        with store.connection(write=False) as db:
            row = pending(db, device, value['id'], now)
            if row['approved_by'] is None:
                return jsonify(version=1, state='pending')
            parent = _approval(db, row['approved_by'], now)
            user = _active_user(db, parent['user_id'], device['group_id'])
        return jsonify(version=1, state='approved', name=user['display_name'] or user['id'])

    @route('choose')
    def choose():
        value = json_body('id remember')
        if type(value['remember']) is not bool:
            raise MaintenanceError('device_access_option_refused')
        device = browser(terminal_id(), required=True)
        now = store.now()
        with store.connection() as db:
            row = pending(db, device, value['id'], now)
            parent = _approval(db, row['approved_by'], now)
            user = _active_user(db, parent['user_id'], device['group_id'])
            lifetime = min(sessions.TEMPORARY_SECONDS, parent['expires'] - now)
            secret = sign_in(db, user, device, 'approved', trusted=True,
                             parent=parent['id'], lifetime=lifetime)
            db.execute('UPDATE access_requests SET consumed=1 WHERE id=?', (row['id'],))
            if value['remember']:
                save(db, user, device, True, now)
        return signed_in(secret)

    @route('cancel')
    def cancel():
        value = json_body('id')
        device = browser(terminal_id(), required=True)
        with store.connection() as db:
            db.execute('DELETE FROM access_requests WHERE id=? AND browser=?',
                       (_token(value['id']), device['digest']))
        return jsonify(version=1, state='cancelled')

    def save(db, user, device, trusted, now):
        db.execute('DELETE FROM access_remembered WHERE expires<=?', (now,))
        if db.execute('SELECT COUNT(*) FROM access_remembered').fetchone()[0] >= 4096:
            raise MaintenanceError('device_access_capacity', 429)
        db.execute('INSERT INTO access_remembered VALUES (?,?,?,?,?,?,?,?) '
                   'ON CONFLICT(device,registration,user_id) DO UPDATE SET expires=excluded.expires,'
                   'epoch=excluded.epoch,trusted=excluded.trusted',
                   (secrets.token_hex(32), device['device'], device['registration'], device['group_id'],
                    user['id'], user['auth_epoch'], int(trusted), now + REMEMBER_SECONDS))

    @route('remember')
    def remember():
        json_body()
        row = require(trusted=False)
        device = browser(terminal_id(), required=True)
        now = store.now()
        with store.connection() as db:
            user = _active_user(db, row['user_id'], device['group_id'])
            save(db, user, device, bool(row['trusted']), now)
        return jsonify(version=1, state='remembered')

    @route('resume')
    def resume():
        identity = _token(json_body('id')['id'])
        device = browser(terminal_id(), required=True)
        now = store.now()
        with store.connection() as db:
            if (identity not in {row['id'] for row in _saved(db, device, now)}
                    or not db.execute('UPDATE access_browsers SET resume_until=0 '
                                      'WHERE digest=? AND resume_until>?',
                                      (device['digest'], now)).rowcount):
                raise MaintenanceError('device_access_remembered_refused', 403)
            grant = db.execute('SELECT * FROM access_remembered WHERE id=?', (identity,)).fetchone()
            user = _active_user(db, grant['user_id'], device['group_id'])
            secret = sign_in(db, user, device, 'remembered', trusted=bool(grant['trusted']))
        return signed_in(secret)

    @route('saved', 'GET')
    def saved():
        row = require(trusted=False)
        with store.connection(write=False) as db:
            grants = db.execute('SELECT id, device, group_id, expires FROM access_remembered '
                                'WHERE user_id=? AND epoch=? AND expires>? ORDER BY device',
                                (row['user_id'], row['epoch'], store.now())).fetchall()
        return jsonify(version=1, grants=[dict(grant) for grant in grants])

    @route('revoke')
    def revoke():
        value = json_body('id')
        row = require(trusted=False)
        with store.connection() as db:
            db.execute('DELETE FROM access_remembered WHERE user_id=? AND id=?',
                       (row['user_id'], _token(value['id'])))
        return jsonify(version=1, state='revoked')

    @route('forget')
    def forget():
        json_body()
        row = require(trusted=False)
        device = browser(terminal_id(), required=True)
        with store.connection() as db:
            db.execute('DELETE FROM access_remembered WHERE device=? AND registration=? AND user_id=?',
                       (device['device'], device['registration'], row['user_id']))
            sessions.end(store, db, session.get('maintenance_secret', ''), 'signed_out')
        discard_editor(row['id'])
        session.clear()
        return jsonify(version=1, state='forgotten', csrf=csrf_token())
