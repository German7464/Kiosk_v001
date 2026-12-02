"""Native-only JSON API and existing-session/CSRF protected admin operations."""
import sqlite3
from functools import wraps

from flask import Blueprint, current_app, jsonify, request

from kiosk.core.request_security import AuthenticationLimiter
from kiosk.features.admin.routes import admin_required
from kiosk.publication.exporter import _plain_path
from .protocol import DeliveryError, PROFILE, decode, digest, encode, fields, sha

device_delivery = Blueprint('device_delivery', __name__, url_prefix='/api/v2')


def state():
    return current_app.extensions['device_delivery']


def guarded(function):
    @wraps(function)
    def call(*args, **kwargs):
        try:
            if not request.is_secure:
                raise DeliveryError('https_required', 403)
            response = current_app.make_response(function(*args, **kwargs))
        except DeliveryError as error:
            response = jsonify(version=1, error=error.code)
            response.status_code = error.status
        except (OSError, KeyError, ValueError):
            response = jsonify(version=1, error='delivery_unavailable')
            response.status_code = 503
        response.headers.setdefault('Cache-Control', 'no-store')
        response.headers['X-Content-Type-Options'] = 'nosniff'
        if response.status_code == 429:
            response.headers['Retry-After'] = '5'
        return response
    return call


def body():
    if request.mimetype != 'application/json':
        raise DeliveryError('json_required', 415)
    # Bound chunked bodies independently of Content-Length.
    from .protocol import MAX_METADATA_BYTES
    payload = request.stream.read(MAX_METADATA_BYTES + 1)
    return decode(payload)


def device():
    header = request.headers.get('Authorization', '')
    if not header.startswith('Bearer '):
        raise DeliveryError('invalid_credential', 401)
    secret = header[7:]
    try:
        digest(secret)
    except DeliveryError:
        raise DeliveryError('invalid_credential', 401) from None
    return state().authenticate(secret)


def decide(request_id, payload):
    # Both ordinary forms and the existing JSON route share the same guess budget.
    wait = current_app.extensions['device_decision_limiter'].reserve(request.remote_addr or 'unknown', request_id)
    if wait:
        raise DeliveryError('code_attempt_limit', 429)
    return state().approve(request_id, payload)


@device_delivery.before_request
def throttle():
    limiter = current_app.extensions.get('device_delivery_limiter')
    if limiter is None:
        # Created once at configuration; this branch is not an authority fallback.
        raise RuntimeError('delivery limiter not configured')
    wait = limiter.reserve(request.remote_addr or 'unknown', request.endpoint or 'unknown')
    if wait:
        response = jsonify(version=1, error='request_limit')
        response.status_code = 429
        response.headers['Retry-After'] = str(wait)
        response.headers['Cache-Control'] = 'no-store'
        return response


@device_delivery.post('/device/authorize')
@guarded
def authorize():
    return jsonify(state().begin(body()))


@device_delivery.post('/device/token')
@guarded
def token():
    result = state().poll(body())
    return jsonify(result), 202 if result['state'] == 'pending' else 200


@device_delivery.post('/onboarding/<operation>')
@guarded
def onboarding(operation):
    service = current_app.extensions.get('device_onboarding')
    if service is None or operation not in ('start', 'arm', 'poll', 'exchange', 'finish'):
        raise DeliveryError('onboarding_unavailable', 404)
    if request.host_url.rstrip('/') != state().configuration()['origin']:
        raise DeliveryError('onboarding_origin_refused', 403)
    if request.headers.get('Cookie') or request.headers.get('Origin'):
        raise DeliveryError('onboarding_native_required', 403)
    return jsonify(getattr(service, operation)(body()))


@device_delivery.post('/client/capabilities')
@guarded
def capabilities():
    owner = device()
    if request.mimetype != 'application/json':
        raise DeliveryError('json_required', 415)
    raw = request.stream.read(4097)
    if len(raw) > 4096:
        raise DeliveryError('capabilities_limit', 413)
    return jsonify(state().report_capabilities(owner, decode(raw)))


@device_delivery.get('/client/status')
@guarded
def status():
    return jsonify(state()._device(device()))


@device_delivery.post('/feed/<action>')
@guarded
def feed_visitor(action):
    workspace = current_app.extensions.get('roaming_workspace')
    if not workspace or not workspace.mvp_feed:
        raise DeliveryError('feed_unavailable', 404)
    if workspace.fenced():
        raise DeliveryError('feed_unavailable', 409)
    owner = device()
    value = body()
    fields(value, 'package payload')
    digest(value['package'])
    with state().connection(write=False) as db:
        row = db.execute('SELECT package_id,metadata_hash,configuration FROM page_assignments WHERE device_id=?',
                         (owner['device_id'],)).fetchone()
        if (row is None or value['package'] != row['package_id']
                or decode(bytes(row['configuration']))['mode'] != 'kiosk'):
            raise DeliveryError('feed_assignment_refused', 403)
    from .publication import page_variant
    root, metadata = page_variant(state(), row['package_id'], row['metadata_hash'])
    from kiosk.publication.page_release import PAGE_ENTRYPOINT, _decode_content
    raw = _plain_path(root / 'package', PAGE_ENTRYPOINT).read_bytes()
    if sha(raw) != metadata['content_sha256']:
        raise DeliveryError('feed_assignment_refused', 403)
    content = _decode_content(raw)
    if content.get('feed_version') != 1:
        raise DeliveryError('feed_assignment_refused', 403)
    posts = {str(event['id']) for event in content['events']}
    return jsonify(current_app.extensions['feed_visitors'].submit(
        owner['device_id'], action, value['payload'], allowed_posts=posts))


@device_delivery.post('/device/renew')
@guarded
def renew():
    # Bearer-authenticated automatic renewal without re-enrollment. The current
    # secret is re-read here (rather than through device()) so the renewal method
    # can re-verify possession and idempotency in one transaction.
    header = request.headers.get('Authorization', '')
    if not header.startswith('Bearer '):
        raise DeliveryError('invalid_credential', 401)
    secret = header[7:]
    digest(secret)
    return jsonify(state().renew(secret))


@device_delivery.get('/group/trust')
@guarded
def trust():
    device()
    return jsonify(state().configuration()['trust'])


@device_delivery.get('/client/assignment')
@guarded
def assignment():
    owner = device()
    display_protocol = request.args.get('display_protocol')
    page = state().page_assignment(owner, display_protocol,
                                   request.args.get('pages_renderer'),
                                   request.args.get('resource_profile'))
    if page is not None:
        return jsonify(page)
    if display_protocol == 'display-profile-v2':
        # A Pages-capable caller can still render the signed Events display
        # envelope. Keep the existing Events renderer/profile and signature gates.
        display_protocol = 'display-profile-v1'
    return jsonify(state().assignment(owner, request.args.get('renderer'),
                                      request.args.get('resource_profile'),
                                      display_protocol))


@device_delivery.get('/client/progress')
@guarded
def progress_target():
    return jsonify(state().progress_target(device()))


@device_delivery.post('/client/progress')
@guarded
def progress():
    from .progress import MAX_PROGRESS_BYTES
    owner = device()
    wait = current_app.extensions['device_progress_limiter'].reserve('devices', owner['device_id'])
    if wait:
        response = jsonify(version=1, error='progress_limit')
        response.status_code = 429
        response.headers['Retry-After'] = str(wait)
        return response
    if request.mimetype != 'application/json':
        raise DeliveryError('json_required', 415)
    raw = request.stream.read(MAX_PROGRESS_BYTES + 1)
    if len(raw) > MAX_PROGRESS_BYTES:
        raise DeliveryError('progress_limit', 413)
    return jsonify(state().progress(owner, decode(raw)))


@device_delivery.get('/publications/<package_id>/<group>/<path:name>')
@guarded
def artifact(package_id, group, name):
    owner = device()
    digest(package_id)
    if group not in ('package', 'kiosk', 'tv'):
        raise DeliveryError('file_not_found', 404)
    # Artifact fetches are restricted to the current assignment, not any known hash.
    with state().connection(write=False) as db:
        row = db.execute('SELECT * FROM assignments WHERE profile=? AND package_id=?', (owner['profile'], package_id)).fetchone()
        page = db.execute('SELECT * FROM page_assignments WHERE device_id=? AND package_id=?',
                          (owner['device_id'], package_id)).fetchone()
    if row is None and page is None:
        raise DeliveryError('assignment_changed', 409)
    if page is not None:
        # A v4 page catalog contains only the data-only package group; kiosk/tv
        # are empty and executable views are never exposed.
        if group != 'package':
            raise DeliveryError('file_not_found', 404)
        from .publication import page_variant
        root, metadata = page_variant(state(), page['package_id'], page['metadata_hash'])
        if (metadata.get('publication', {}).get('package_id') != package_id
                or metadata.get('destination') != page['destination']
                or metadata.get('revision_sha256') != page['revision_sha256']
                or metadata.get('publication', {}).get('renderer', {}).get('build_id')
                != page['renderer']):
            raise DeliveryError('publication_integrity', 503)
        entry = next((item for item in metadata['publication']['package']['files']
                      if item['path'] == name), None)
        if entry is None:
            raise DeliveryError('file_not_found', 404)
        return current_app.extensions['device_delivery_transfers'].response(
            _plain_path(root / 'package', name), entry)
    with state().connection(write=False) as db:
        configured = db.execute('SELECT reason FROM publication_configs WHERE generation=? AND device_id=?', (row['generation'], owner['device_id'])).fetchone()
    if configured and configured['reason'] != 'compatible':
        raise DeliveryError(configured['reason'], 409)
    root = state().root / 'publications' / package_id
    payload = (root / 'delivery.json').read_bytes()
    if sha(payload) != row['metadata_hash']:
        raise DeliveryError('publication_integrity', 503)
    metadata = decode(payload)
    entry = next((item for item in metadata[group]['files'] if item['path'] == name), None)
    if entry is None:
        raise DeliveryError('file_not_found', 404)
    return current_app.extensions['device_delivery_transfers'].response(
        _plain_path(root / group, name), entry)


@device_delivery.post('/client/receipts')
@guarded
def receipt():
    return jsonify(state().receipt(device(), body()))


@device_delivery.post('/client/diagnostics')
@guarded
def diagnostics():
    from kiosk.diagnostics import device_source, request_batch

    store = current_app.extensions.get('diagnostic_store')
    workspace = current_app.extensions.get('roaming_workspace')
    if store is None or workspace is None:
        raise DeliveryError('diagnostics_unavailable', 404)
    config = state().configuration()
    origin = config['origin']
    if (request.host_url.rstrip('/') not in (origin, origin.removesuffix(':443'))
            or config['group_id'] != workspace.group_id
            or request.headers.get('Cookie') or request.headers.get('Origin')):
        raise DeliveryError('diagnostics_native_required', 403)
    if workspace.fenced():
        raise DeliveryError('service_fenced', 409)
    owner = device()
    wait = current_app.extensions['device_diagnostic_limiter'].reserve('diagnostics', owner['device_id'])
    if wait:
        raise DeliveryError('diagnostics_request_limit', 429)
    events = request_batch('device')
    try:
        accepted = store.accept(workspace.group_id, device_source(owner['device_id']), events)
    except (OSError, sqlite3.Error):
        raise DeliveryError('diagnostics_storage_unavailable', 503) from None
    return jsonify(accepted=accepted)


def register_admin_routes(app):
    # The admin.* endpoint prefix makes the existing CSRF before_request apply.
    app.extensions['device_delivery_limiter'] = AuthenticationLimiter(account_limit=1200, source_limit=2400)
    app.extensions['device_progress_limiter'] = AuthenticationLimiter(account_limit=150, source_limit=15000, window=600)
    app.extensions['device_diagnostic_limiter'] = AuthenticationLimiter(account_limit=90, source_limit=9000, window=60)
    app.extensions['device_decision_limiter'] = AuthenticationLimiter(account_limit=5, source_limit=20, window=600)
    # Bounded pre-lookup budget so unknown-code guessing cannot bypass the
    # request-specific decision limit. Codes are 8 chars from a 32-char alphabet
    # and expire in 10 minutes; this source budget makes enumeration infeasible.
    app.extensions['pair_lookup_limiter'] = AuthenticationLimiter(account_limit=10, source_limit=30, window=600)

    @app.get('/admin/devices/bootstrap', endpoint='admin.delivery_bootstrap')
    @admin_required
    @guarded
    def bootstrap():
        return jsonify(state().configuration()['bootstrap'])

    @app.get('/admin/devices/pending', endpoint='admin.delivery_pending')
    @admin_required
    @guarded
    def pending():
        rows = state().pending()
        for row in rows:
            row['binding_sha256'] = sha(encode(row['binding']))
            # The admin compares device/group/profile/origin, not the verifier.
            del row['binding']['secret_verifier']
        return jsonify(version=1, requests=rows)

    @app.post('/admin/devices/pair/lookup', endpoint='admin.devices_pair_lookup')
    @admin_required
    @guarded
    def pair_lookup():
        payload = body()
        fields(payload, 'code')
        code = payload['code']
        if (not isinstance(code, str) or len(code) != 8
                or any(char not in 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789' for char in code)):
            raise DeliveryError('invalid_user_code', 400)
        wait = current_app.extensions['pair_lookup_limiter'].reserve(
            request.remote_addr or 'unknown', 'pair-lookup')
        if wait:
            raise DeliveryError('code_lookup_limit', 429)
        return jsonify(version=1, review=state().pair_review(code))

    @app.post('/admin/devices/<request_id>/decision', endpoint='admin.delivery_decision')
    @admin_required
    @guarded
    def decision(request_id):
        return jsonify(decide(request_id, body()))

    @app.post('/admin/devices/<device_id>/revoke', endpoint='admin.delivery_revoke')
    @admin_required
    @guarded
    def revoke(device_id):
        fields(body(), '')
        return jsonify(state().revoke(device_id))
