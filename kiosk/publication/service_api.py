"""Authenticated content-service contract consumed by the Maintenance service.

Only the trusted Maintenance side calls these routes. Every request is bound to
this exact HTTPS origin, the service identity, a body digest, a timestamp and a
single-use nonce; the same contract is used for Combined and Separated placement
so a localhost arrangement gets no trust shortcut. The content service never
receives a reviewer private key and never signs a publication.
"""
from __future__ import annotations

import hashlib
import hmac
import base64
import binascii
import sqlite3
import time
import threading
from functools import wraps

from flask import Blueprint, Response, current_app, jsonify, request, send_from_directory

from kiosk.delivery.protocol import DeliveryError, MAX_METADATA_BYTES, PROFILE, decode, encode, fields, sha
from kiosk.diagnostics import request_refusal
from .workspace import WorkspaceError

service = Blueprint('content_service', __name__, url_prefix='/service/v1')

MAX_BODY = 6 * 1024 * 1024
CLOCK_SKEW_SECONDS = 60
_authority_lock = threading.RLock()


def serialized_authority(function):
    @wraps(function)
    def call(*args, **kwargs):
        with _authority_lock:
            return function(*args, **kwargs)
    return call


def store():
    return current_app.extensions['roaming_workspace']


def delivery():
    state = current_app.extensions.get('device_delivery')
    if state is None:
        raise WorkspaceError('delivery_unavailable', 503)
    return state


def service_config():
    config = current_app.config.get('MAINTENANCE_SERVICE')
    if not isinstance(config, dict) or not config.get('secret') or not config.get('service_id'):
        raise WorkspaceError('service_not_configured', 503)
    return config


def body(*, max_bytes=MAX_METADATA_BYTES):
    if request.mimetype != 'application/json':
        raise WorkspaceError('json_required', 415)
    raw = request.get_data(cache=True)
    if len(raw) > MAX_BODY:
        raise WorkspaceError('request_limit', 413)
    return decode(raw, max_bytes=max_bytes), raw


def authenticate():
    """Verify the trusted service request; messages contain no supplied bytes."""
    config = service_config()
    if not request.is_secure or request.host_url.rstrip('/') != store().origin:
        raise WorkspaceError('trusted_https_origin_required', 403)
    identity = request.headers.get('X-Kiosk-Service-Id', '')
    stamp = request.headers.get('X-Kiosk-Time', '')
    nonce = request.headers.get('X-Kiosk-Nonce', '')
    body_sha = request.headers.get('X-Kiosk-Body-SHA256', '')
    signature = request.headers.get('X-Kiosk-Signature', '')
    if identity != config['service_id'] or not isinstance(nonce, str) or len(nonce) != 64:
        raise WorkspaceError('service_identity_refused', 403)
    if not (stamp.isascii() and stamp.isdecimal()):
        raise WorkspaceError('service_identity_refused', 403)
    now = store().now()
    if abs(now - int(stamp)) > CLOCK_SKEW_SECONDS:
        raise WorkspaceError('service_time_refused', 403)
    raw = request.get_data(cache=True)
    try:
        digest = hashlib.sha256(raw).hexdigest()
    except Exception:
        raise WorkspaceError('service_identity_refused', 403) from None
    if not hmac.compare_digest(digest, body_sha):
        raise WorkspaceError('service_body_refused', 403)
    message = '\n'.join((identity, request.method, request.path, stamp, nonce, digest))
    expected = hmac.new(str(config['secret']).encode('utf-8'), message.encode('utf-8'),
                        hashlib.sha256).hexdigest()
    if not (len(signature) == 64 and signature.isascii() and
            hmac.compare_digest(expected, signature)):
        raise WorkspaceError('service_signature_refused', 403)
    store().remember_nonce(nonce, now)
    return config


def guarded(function):
    @wraps(function)
    def call(*args, **kwargs):
        try:
            authenticate()
            if request.endpoint != 'content_service.activate':
                require_active()
            response = current_app.make_response(function(*args, **kwargs))
        except WorkspaceError as error:
            request_refusal(error.code)
            response = jsonify(version=1, error=error.code)
            response.status_code = error.status
        except DeliveryError as error:
            response = jsonify(version=1, error=error.code)
            response.status_code = error.status
        except (OSError, KeyError, ValueError, TypeError):
            current_app.logger.exception('content service request failed')
            response = jsonify(version=1, error='content_service_unavailable')
            response.status_code = 503
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response
    return call


def require_active():
    placement = store().placement()
    if placement is not None and store().fenced():
        raise WorkspaceError('service_fenced', 409)


def _software_devices(state, device_id=None):
    """Project enrolled identities and current profile assignment only."""
    config = state.configuration()
    if config['origin'] != store().origin or config['group_id'] != store().group_id:
        raise WorkspaceError('update_group_refused', 403)
    with state.connection(write=False) as db:
        rows = db.execute("""
            SELECT d.device_id, p.id AS profile, c.body AS capability
            FROM devices d
            LEFT JOIN device_profiles s ON s.device_id=d.device_id
            LEFT JOIN display_profiles p ON p.id=coalesce(s.profile_id,'events-default')
            LEFT JOIN device_capabilities c ON c.device_id=d.device_id
            WHERE d.revoked=0 AND d.expires>?
              AND (? IS NULL OR d.device_id=?)
            ORDER BY d.device_id
        """, (int(state.clock()), device_id, device_id)).fetchall()
    return [dict(id=row['device_id'], group=config['group_id'], profile=row['profile'],
                 platform=decode(bytes(row['capability']))['platform'] if row['capability'] else None)
            for row in rows]


@service.post('/diagnostics/<operation>')
@guarded
def diagnostics(operation):
    from kiosk.diagnostics import MAX_BODY, batch, query_filters

    journal = current_app.extensions.get('diagnostic_store')
    if journal is None or operation not in ('snapshot', 'ingest'):
        raise WorkspaceError('diagnostics_unavailable', 404)
    if len(request.get_data(cache=True)) > MAX_BODY:
        raise WorkspaceError('diagnostics_limit', 413)
    value, _ = body()
    fields(value, 'group filters export' if operation == 'snapshot' else 'group events')
    group = store().group_id
    if group != value['group'] or group != delivery().configuration()['group_id']:
        raise WorkspaceError('diagnostics_group_refused', 403)
    try:
        if operation == 'ingest':
            events = batch({'events': value['events']}, 'maintenance')
            return jsonify(accepted=journal.accept(group, 'maintenance', events))
        if (type(value['export']) is not bool or not isinstance(value['filters'], dict)
                or set(value['filters']) - {'source', 'level', 'session', 'operation'}):
            raise WorkspaceError('diagnostics_filter', 400)
        filters = query_filters(value['filters'])
        return jsonify(journal.snapshot(group, filters, limit=1000 if value['export'] else 200))
    except (OSError, sqlite3.Error):
        raise WorkspaceError('diagnostics_storage_unavailable', 503) from None


@service.get('/software/devices')
@guarded
def software_devices():
    return jsonify(version=1, devices=_software_devices(delivery()))


@service.post('/software/device')
@guarded
def software_device():
    value, _ = body()
    fields(value, 'credential')
    state = delivery()
    enrolled = state.authenticate(value['credential'])
    devices = _software_devices(state, enrolled['device_id'])
    if not devices or not devices[0]['profile']:
        raise WorkspaceError('update_device_refused', 403)
    return jsonify(version=1, device=devices[0])


@service.post('/device-access')
@guarded
def device_access():
    value, _ = body()
    state = delivery()
    configuration = state.configuration()
    if configuration['group_id'] != store().group_id or configuration['origin'] != store().origin:
        raise WorkspaceError('device_access_group_refused', 403)
    if set(value) in ({'credential'}, {'credential', 'onboarding'}):
        device = state.authenticate(value['credential'])
    else:
        fields(value, 'device registration')
        with state.connection(write=False) as db:
            device = db.execute('SELECT * FROM devices WHERE device_id=? AND credential_id=? '
                                'AND revoked=0 AND expires>?',
                                (value['device'], value['registration'], int(state.clock()))).fetchone()
        if device is None:
            raise WorkspaceError('invalid_credential', 401)
    if 'onboarding' in value:
        with state.connection(write=False) as db:
            consumed = db.execute(
                "SELECT 1 FROM device_onboarding WHERE id=? AND device_id=? AND action='login' "
                "AND phase='consumed' AND expires>?", (value['onboarding'], device['device_id'],
                                                       int(state.clock()))).fetchone()
        if consumed is None:
            raise WorkspaceError('onboarding_login_refused', 403)
    return jsonify(version=1, device=device['device_id'], registration=device['credential_id'],
                   group=configuration['group_id'])


@service.post('/onboarding/<operation>')
@guarded
def device_onboarding(operation):
    coordinator = current_app.extensions.get('device_onboarding')
    if coordinator is None or operation not in ('review', 'approve'):
        raise WorkspaceError('onboarding_unavailable', 404)
    value, _ = body()
    return jsonify(getattr(coordinator, operation)(value))


@service.post('/tls-authority')
@guarded
@serialized_authority
def tls_authority():
    from kiosk.maintenance.tls_binding import accept
    value, _ = body()
    origin = accept(current_app, value)
    return jsonify(version=1, installed=True, origin=origin)


@service.post('/authority')
@guarded
@serialized_authority
def import_authority():
    """Install public renewals only after independent signature/scope validation.

    Replays are safe: policy and GroupTrust are monotonic and exact retries are
    accepted. A crash between the two stores leaves the durable sender pending.
    """
    import base64
    from kiosk.trust.lifecycle import verify_group_window
    from kiosk.publication.store import _atomic_write
    value, _ = body()
    fields(value, 'policy' + (' trust' if isinstance(value, dict) and 'trust' in value else ''))
    replacement = None
    if 'trust' in value:
        state = delivery()
        replacement = state.configuration()
        root = base64.b64decode(replacement['bootstrap']['group_spki_base64'], validate=True)
        old = verify_group_window(replacement['trust'], root)
        new = verify_group_window(value['trust'], root)
        if (new['group_id'] != old['group_id'] or new['servers'] != old['servers']
                or new['generation'] < old['generation']
                or not new['issued_at'] <= store().now() < new['expires_at']
                or (new['generation'] == old['generation'] and encode(value['trust']) != encode(replacement['trust']))):
            raise WorkspaceError('lan_authority_refused', 409)
        replacement['trust'] = value['trust']
        # Enrollment invitation retains the independently pinned roots/identity.
        # Only its time window follows this verified same-root GroupTrust.
        replacement['bootstrap'] = dict(replacement['bootstrap'], issued_at=new['issued_at'], expires_at=new['expires_at'])
    store().install_policy(value['policy'])
    if replacement is not None:
        _atomic_write(delivery().root / 'public.json', encode(replacement))
    return jsonify(version=1, installed=True)


def session():
    value, _ = body()
    fields(value, 'secret')
    store().authenticate(value['secret'])
    return value['secret']


@service.post('/session')
@guarded
def create_session():
    value, _ = body()
    fields(value, 'user_id chain')
    secret = store().create_service_session(value['user_id'], value['chain'])
    return jsonify(version=1, secret=secret)


@service.get('/targets')
@guarded
def targets():
    secret = request.headers.get('X-Kiosk-Content-Session', '')
    store().authenticate(secret)
    from kiosk.display.cache import renderer_identity
    return jsonify(version=1, targets=delivery().publisher_targets(renderer_identity()))


@service.get('/drafts')
@guarded
def drafts():
    secret = request.headers.get('X-Kiosk-Content-Session', '')
    return jsonify(version=1, objects=store().objects(secret),
                   settings=store().settings(secret))


@service.post('/draft')
@guarded
def save_draft():
    value, _ = body()
    fields(value, 'secret identity expected_version payload dependencies')
    version = store().save(value['secret'], value['identity'], value['expected_version'],
                           value['payload'], value['dependencies'])
    return jsonify(version=1, version_number=version)


@service.post('/draft/ready')
@guarded
def ready_draft():
    value, _ = body()
    fields(value, 'secret identity version')
    store().ready(value['secret'], value['identity'], value['version'])
    return jsonify(version=1, state='ready')


def feed_uploads():
    if not store().mvp_feed:
        raise WorkspaceError('feed_unavailable', 404)
    return current_app.extensions['feed_uploads']


@service.post('/feed/configure')
@guarded
def feed_configure():
    value, _ = body()
    fields(value, 'secret')
    feed_uploads()
    return jsonify(targets=store().configure_feed(
        value['secret'], [target['device_id'] for target in delivery().page_targets()]))


@service.get('/feed/targets')
@guarded
def feed_targets():
    feed_uploads()
    secret = request.headers.get('X-Kiosk-Content-Session', '')
    identity = store().authenticate(secret)
    scope = identity.get('scope')
    return jsonify(targets=[target for target in delivery().page_targets()
                            if scope is None or target['device_id'] in scope['targets']])


@service.post('/feed/draft')
@guarded
def feed_save():
    value, _ = body()
    creating = 'request_id' in value
    fields(value, 'secret identity expected_version payload public_name' +
           (' request_id' if creating else ''))
    uploads = feed_uploads()
    if not isinstance(value['payload'], dict) or not isinstance(value['public_name'], str):
        raise WorkspaceError('feed_draft_refused')
    if creating:
        if value['identity'] is not None:
            raise WorkspaceError('invalid_draft_request')
        return jsonify(store().create_feed(
            value['secret'], value['request_id'], value['expected_version'], value['payload'],
            value['public_name'], validate_media=uploads.validate_draft_media))
    uploads.validate_media(value['secret'], value['identity'], value['payload'])
    number = store().save_feed(value['secret'], value['identity'], value['expected_version'],
                               value['payload'], value['public_name'])
    return jsonify(version_number=number)


@service.post('/feed/ready')
@guarded
def feed_ready():
    value, _ = body()
    fields(value, 'secret identity version')
    feed_uploads()
    store().feed_ready(value['secret'], value['identity'], value['version'])
    return jsonify(state='ready')


@service.post('/feed/uploads')
@guarded
def feed_upload_begin():
    value, _ = body()
    fields(value, 'secret kind size')
    return jsonify(feed_uploads().begin(value['secret'], value['kind'], value['size']))


@service.post('/feed/uploads/<identity>')
@guarded
def feed_upload_write(identity):
    from .feed_uploads import CHUNK_BYTES
    encoded_chunk_bytes = (CHUNK_BYTES + 2) // 3 * 4
    # Leave space for the authenticated session, offset and JSON field names.
    value, _ = body(max_bytes=encoded_chunk_bytes + 4096)
    fields(value, 'secret offset data')
    try:
        if not isinstance(value['data'], str) or len(value['data']) > encoded_chunk_bytes:
            raise TypeError
        data = base64.b64decode(value['data'], validate=True)
    except (binascii.Error, ValueError, TypeError):
        raise WorkspaceError('media_chunk_refused') from None
    return jsonify(feed_uploads().write(value['secret'], identity, value['offset'], data))


@service.post('/feed/uploads/<identity>/finish')
@guarded
def feed_upload_finish(identity):
    value, _ = body()
    fields(value, 'secret')
    return jsonify(feed_uploads().finish(value['secret'], identity))


@service.get('/feed/uploads/<identity>')
@guarded
def feed_upload_status(identity):
    return jsonify(feed_uploads().status(request.headers.get('X-Kiosk-Content-Session', ''), identity))


@service.get('/feed/preview/<name>')
@guarded
def feed_preview_media(name):
    from .feed_uploads import NAME
    uploads = feed_uploads()
    if not NAME.fullmatch(name):
        raise WorkspaceError('media_not_found', 404)
    secret = request.headers.get('X-Kiosk-Content-Session', '')
    path = '/static/uploads/mvp/' + name
    with store().db() as db:
        owner = uploads._actor(db, secret)
        allowed = db.execute("SELECT 1 FROM feed_uploads WHERE name=? AND owner=? AND state='ready'",
                             (name, owner)).fetchone() is not None
        if not allowed:
            for row in db.execute('SELECT payload FROM objects'):
                data = decode(row['payload'])
                if path in data.get('gallery', []) or path == data.get('video'):
                    allowed = True
                    break
    if not allowed:
        raise WorkspaceError('media_not_found', 404)
    return send_from_directory(uploads.output, name)


@service.get('/feed/inbox')
@guarded
def feed_inbox():
    feed_uploads()
    identity = store().authenticate(request.headers.get('X-Kiosk-Content-Session', ''))
    if identity['role'] != 'administrator':
        raise WorkspaceError('administrator_required', 403)
    return jsonify(messages=current_app.extensions['feed_visitors'].inbox())


@service.get('/feed/legacy-preview/<path:name>')
@guarded
def feed_legacy_preview(name):
    from .exporter import _plain_path
    feed_uploads()
    token = request.headers.get('X-Kiosk-Content-Session', '')
    path = '/static/uploads/' + name
    with store().db() as db:
        feed_uploads()._actor(db, token)
        if not any(path in decode(row['payload']).get('images', []) for row in db.execute('SELECT payload FROM revisions')):
            raise WorkspaceError('media_not_found', 404)
    if name.startswith('mvp/') or name.rsplit('.', 1)[-1].lower() not in ('png', 'jpg', 'jpeg', 'webp', 'gif'):
        raise WorkspaceError('media_not_found', 404)
    root = current_app.config['PUBLIC_UPLOAD_DIR']
    if not _plain_path(root, name).is_file():
        raise WorkspaceError('media_not_found', 404)
    return send_from_directory(root, name)


@service.post('/settings')
@guarded
def save_settings():
    value, _ = body()
    fields(value, 'secret expected_version values')
    version = store().update_settings(value['secret'], value['expected_version'],
                                      value['values'])
    return jsonify(version=1, version_number=version)


@service.post('/prepare')
@guarded
def prepare():
    value, _ = body()
    fields(value, 'secret selected targets parents')
    from .materialize import prepare_publication
    from kiosk.display.cache import renderer_identity
    state = delivery()
    current = state.publisher_targets(renderer_identity())
    if value['targets'] != current:
        raise WorkspaceError('publisher_targets_changed', 409)
    document = prepare_publication(store(), value['secret'], value['selected'],
                                   value['targets'], value['parents'], state,
                                   current_app.config['PUBLIC_UPLOAD_DIR'],
                                   current_app.config['RESOURCE_DIR'] / 'kiosk')
    plan = document['plan']
    return jsonify(version=1, id=plan['id'], plan=plan,
                   package_id=document['publication']['package_id'],
                   revision=document['content_version'],
                   user=plan['user_id'], expires=plan['expires'],
                   document=document)


@service.get('/candidate/<identity>')
@guarded
def candidate(identity):
    return jsonify(version=1, document=store().candidate(identity))


def require_acceptance(document, receipt, approval):
    """Verify the trusted side's automatic acceptance evidence before storing it."""
    configured = current_app.config.get('MAINTENANCE_ACCEPTANCE_KEY')
    if not configured:
        raise WorkspaceError('acceptance_not_configured', 503)
    import base64
    import hashlib
    from kiosk.delivery.protocol import encode as canonical
    from kiosk.publication import authority as publication
    spki = base64.b64decode(configured)
    try:
        value = publication.verified(receipt, spki, 'acceptance')
        fields(value, 'version plan_id publication_sha256 dependencies_sha256 targets_sha256 '
                      'approver_user approver_device policy_version approval_sha256 '
                      'commit_nonce issued')
    except (ValueError, KeyError, TypeError):
        raise WorkspaceError('acceptance_receipt_refused', 403) from None
    plan = document['plan']
    if (value['version'] != 1 or value['plan_id'] != plan['id'] or
            value['publication_sha256'] != plan['publication_sha256'] or
            value['dependencies_sha256'] != plan['dependencies_sha256'] or
            value['targets_sha256'] != sha(canonical(plan['targets'])) or
            value['approver_user'] != plan['user_id'] or
            value['approver_device'] != plan['device_id'] or
            value['policy_version'] != plan['policy_version'] or
            value['approval_sha256'] != hashlib.sha256(canonical(approval)).hexdigest()):
        raise WorkspaceError('acceptance_receipt_refused', 403)
    return value


def require_page_acceptance(document, receipt, approval):
    """Verify the trusted side's version-2 page acceptance evidence."""
    configured = current_app.config.get('MAINTENANCE_ACCEPTANCE_KEY')
    if not configured:
        raise WorkspaceError('acceptance_not_configured', 503)
    import base64
    from kiosk.publication import authority as publication
    spki = base64.b64decode(configured)
    try:
        value = publication.verified(receipt, spki, 'acceptance')
        fields(value, 'version kind plan_id revision_sha256 dependencies_sha256 targets_sha256 '
                      'approver_user approver_device policy_version approval_sha256 '
                      'commit_nonce issued')
    except (ValueError, KeyError, TypeError):
        raise WorkspaceError('acceptance_receipt_refused', 403) from None
    plan = document['plan']
    if (value['version'] != 2 or value['kind'] != 'page-acceptance'
            or value['plan_id'] != plan['id']
            or value['revision_sha256'] != plan['revision_sha256']
            or value['dependencies_sha256'] != plan['dependencies_sha256']
            or value['targets_sha256'] != sha(encode(plan['targets']))
            or value['approver_user'] != plan['user_id']
            or value['approver_device'] != plan['device_id']
            or value['policy_version'] != plan['policy_version']
            or value['approval_sha256'] != sha(encode(approval))):
        raise WorkspaceError('acceptance_receipt_refused', 403)
    return value


# -- Stage 6 page publication ----------------------------------------------
# Stable trusted-service routes. Drafts and candidates are reachable only with a
# valid service MAC plus the owner's content session; a guessed publication ID
# from an unauthenticated or different user is indistinguishable from missing.
@service.get('/page/targets')
@guarded
def page_targets():
    secret = request.headers.get('X-Kiosk-Content-Session', '')
    store().authenticate(secret)
    return jsonify(version=1, targets=delivery().page_targets())


@service.post('/page/prepare')
@guarded
def page_prepare():
    value, _ = body()
    fields(value, 'secret parents')
    store().authenticate(value['secret'])
    from .page_materialize import PageMaterializeError, prepare_page_publication
    targets = delivery().page_targets()
    media = current_app.extensions.get('feed_uploads')
    try:
        document = prepare_page_publication(
            store(), delivery(), value['secret'], targets, value['parents'],
            current_app.config['PUBLIC_UPLOAD_DIR'],
            verify_media=media.verify_package_media if media else None)
    except PageMaterializeError as error:
        raise WorkspaceError(error.code, 409) from None
    return jsonify(version=1, id=document['plan']['id'], document=document,
                   targets=targets, settings_version=store().page_settings_version())


@service.get('/page/candidate/<identity>')
@guarded
def page_candidate(identity):
    secret = request.headers.get('X-Kiosk-Content-Session', '')
    return jsonify(version=1, document=store().page_candidate(secret, identity))


@service.get('/page/package/<identity>/<device_id>/<path:name>')
@guarded
def page_package(identity, device_id, name):
    secret = request.headers.get('X-Kiosk-Content-Session', '')
    document = store().page_candidate(secret, identity)
    from kiosk.publication import authority as publication
    target = next((item for item in document['targets']
                   if item['device_id'] == device_id), None)
    if target is None:
        raise WorkspaceError('file_not_found', 404)
    metadata = target['metadata']
    package = publication.validate_page_metadata(metadata)
    entry = next((item for item in package['package']['files']
                  if item['path'] == name), None)
    if entry is None:
        raise WorkspaceError('file_not_found', 404)
    from kiosk.delivery.publication import page_catalog
    root = page_catalog(delivery(), metadata) / 'package'
    payload = (root / entry['path']).read_bytes()
    if len(payload) != entry['size'] or sha(payload) != entry['sha256']:
        raise WorkspaceError('publication_integrity', 503)
    return Response(payload, mimetype='application/octet-stream',
                    headers={'Content-Length': str(len(payload))})


@service.post('/page/approve')
@guarded
def page_approve():
    value, _ = body()
    fields(value, 'secret id approval chain receipt acceptance_key')
    document = store().page_candidate(value['secret'], value['id'])
    require_page_acceptance(document, value['receipt'], value['approval'])
    configured = current_app.config.get('MAINTENANCE_ACCEPTANCE_KEY', '')
    if not configured or value['acceptance_key'] != configured:
        raise WorkspaceError('acceptance_key_mismatch', 403)
    from .distribution import promote_page
    result = promote_page(store(), delivery(), value['id'], value['approval'],
                          value['chain'], value['receipt'], value['acceptance_key'],
                          store().now())
    return jsonify(version=1, state='ready', distribution=result,
                   plan_id=value['id'])


@service.get('/page/status/<identity>')
@guarded
def page_status(identity):
    secret = request.headers.get('X-Kiosk-Content-Session', '')
    store().page_candidate(secret, identity)
    return jsonify(version=1, activation=delivery().page_activation(identity))


# -- Stage 6 Pages editor adapter ------------------------------------------
# Fixed typed operations for the trusted Maintenance editor. They reuse the
# existing workspace scope, version, dependency and module checks; none can
# sign, approve or return a service secret to the browser.
def preview_media(preview):
    """Only the already-approved public media references from a preview."""
    if preview.get('feed_version') == 1:
        from .page_release import media_paths
        prefix = 'static/uploads/'
        return {'/' + name: ('/api/feed/preview/' + name.rsplit('/', 1)[-1]
                              if name.startswith(prefix + 'mvp/')
                              else '/api/feed/legacy-preview/' + name.removeprefix(prefix))
                for name in sorted(media_paths(preview))}
    media = {}
    for event in preview.get('events', []):
        for field in ('image_tv', 'image_kiosk', 'image_thumb'):
            path = event.get(field) if isinstance(event, dict) else None
            if (isinstance(path, str) and path.startswith('/static/uploads/')
                    and '..' not in path and '\\' not in path
                    and '?' not in path and '#' not in path):
                media[path] = path[1:]
    return media


@service.get('/page/whoami')
@guarded
def page_whoami():
    secret = request.headers.get('X-Kiosk-Content-Session', '')
    identity = store().authenticate(secret)
    return jsonify(version=1, user_id=identity['user_id'], role=identity['role'])


@service.get('/page/objects')
@guarded
def page_editor_objects():
    secret = request.headers.get('X-Kiosk-Content-Session', '')
    return jsonify(version=1, objects=store().page_objects(secret))


@service.post('/page/object')
@guarded
def page_editor_save():
    value, _ = body()
    fields(value, 'secret identity expected_version payload dependencies')
    version = store().save_page(value['secret'], value['identity'],
                                value['expected_version'], value['payload'],
                                value['dependencies'])
    return jsonify(version=1, version_number=version)


@service.post('/page/object/ready')
@guarded
def page_editor_ready():
    value, _ = body()
    fields(value, 'secret identity version')
    store().ready_page(value['secret'], value['identity'], value['version'])
    return jsonify(version=1, state='ready')


@service.get('/page/plan')
@guarded
def page_editor_plan():
    secret = request.headers.get('X-Kiosk-Content-Session', '')
    return jsonify(version=1, plan=store().page_plan(secret))


@service.post('/page/preview')
@guarded
def page_editor_preview():
    secret = request.headers.get('X-Kiosk-Content-Session', '')
    value, _ = body()
    fields(value, 'device target revision_sha256')
    preview = store().page_target_preview(secret, value['device'], value['target'],
                                          value['revision_sha256'])
    return jsonify(version=1, preview=dict(preview, media=preview_media(preview)))


@service.get('/page/module/events')
@guarded
def page_editor_module():
    secret = request.headers.get('X-Kiosk-Content-Session', '')
    return jsonify(version=1, module=store().module_status(secret))


@service.post('/page/module/events')
@guarded
def page_editor_module_update():
    value, _ = body()
    fields(value, 'secret expected_version enabled')
    module = store().set_events_enabled(value['secret'], value['expected_version'],
                                        value['enabled'])
    return jsonify(version=1, module=module)


@service.post('/approve')
@guarded
def approve():
    value, _ = body()
    fields(value, 'id approval chain receipt acceptance_key')
    document = store().approve(value['id'], value['approval'], value['chain'])
    require_acceptance(document, value['receipt'], value['approval'])
    configured = current_app.config.get('MAINTENANCE_ACCEPTANCE_KEY', '')
    if value['acceptance_key'] != configured:
        raise WorkspaceError('acceptance_key_mismatch', 403)
    from .distribution import promote
    result = promote(store(), delivery(), value['id'], store().now(),
                     receipt=value['receipt'], acceptance_key=value['acceptance_key'])
    return jsonify(version=1, state='ready', distribution=result,
                   plan_id=document['plan']['id'])


@service.get('/status/<identity>')
@guarded
def status(identity):
    secret = request.headers.get('X-Kiosk-Content-Session', '')
    store().authenticate(secret)
    placement = store().placement()
    state = store().plan_state(identity)
    document = store().candidate(identity)
    distribution = delivery().publisher_distribution(document['plan']['publication_sha256'])
    return jsonify(version=1, approved=state['approved'], distribution=distribution,
                   placement=placement)


@service.get('/history')
@guarded
def history():
    secret = request.headers.get('X-Kiosk-Content-Session', '')
    store().authenticate(secret)
    return jsonify(version=1, history=store().history(),
                   preserve=store().preserve_report())


@service.get('/manifest')
@guarded
def manifest():
    """Logical state identity used to verify a relocation transfer."""
    with store().db() as db:
        counts = {name: db.execute('SELECT COUNT(*) FROM ' + name).fetchone()[0]
                  for name in ('objects', 'revisions', 'plans', 'heads', 'staged')}
        sequence = db.execute('SELECT content FROM sequence').fetchone()
        policy = db.execute('SELECT version FROM policy').fetchone()
    placements = store().placement()
    state = delivery()
    with state.connection(write=False) as db:
        delivered = {name: db.execute('SELECT COUNT(*) FROM ' + name).fetchone()[0]
                     for name in ('assignments', 'assignment_history', 'assignment_targets',
                                  'publisher_proofs', 'acceptance_receipts', 'devices', 'receipts')}
        row = db.execute('SELECT generation FROM assignments WHERE profile=?', (PROFILE,)).fetchone()
        generation = row['generation'] if row else None
    value = dict(version=1, counts=counts, delivered=delivered,
                 sequence=sequence['content'] if sequence else 0,
                 policy=policy['version'] if policy else 0,
                 assignment_generation=generation,
                 placement=placements, history=[item['id'] for item in store().history(500)])
    value['digest'] = sha(encode(value))
    return jsonify(version=1, manifest=value)


@service.post('/fence')
@guarded
def fence():
    value, _ = body()
    fields(value, 'reason')
    reason = value['reason']
    if not isinstance(reason, str) or not 1 <= len(reason) <= 64:
        raise WorkspaceError('placement_reason_refused')
    token = store().fence(reason)
    return jsonify(version=1, state='fenced', fence=token)


@service.post('/activate')
@guarded
def activate():
    value, _ = body()
    fields(value, 'generation fence origin')
    store().activate(value['generation'], value['fence'], value['origin'])
    return jsonify(version=1, state='active', generation=value['generation'])


def register(app):
    if app.config.get('MAINTENANCE_SERVICE') is None:
        return
    app.register_blueprint(service)
