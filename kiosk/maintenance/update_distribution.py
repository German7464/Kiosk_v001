"""Device-scoped update offers and HTTPS downloads, separate from publication."""
from __future__ import annotations

import base64
import json
from functools import wraps

from flask import current_app, g, jsonify, request

from kiosk.core.update_release import (
    CATALOG, DIGEST, MAX_CATALOG, PACKAGE, SIGNATURE, VERSION, ReleaseError, integer, shape,
)
from kiosk.delivery.protocol import DeliveryError, digest
from kiosk.delivery.transfer import ArtifactTransfers
from kiosk.launcher.storage import safe_local_path
from kiosk.trust.crypto import SIGNATURE_BYTES
from . import permissions
from .store import MaintenanceError
from .update_host_operation import host_row


_ADMISSION_FIELDS = {'target', 'data_schema', 'core_api', 'version'}
_ANDROID_FIELDS = {'application_id', 'version_code', 'apk_signer', 'sdk'}


def _installed(value, platform):
    if platform not in ('windows', 'android'):
        raise ReleaseError('update_capability_missing')
    expected = _ADMISSION_FIELDS | _ANDROID_FIELDS if platform == 'android' else _ADMISSION_FIELDS
    target = 'android' if platform == 'android' else 'windows-client'
    if (not shape(value, expected) or value['target'] != target
            or not integer(value['core_api'], 65535) or not integer(value['data_schema'], 65535)):
        raise ReleaseError('update_installed_identity_invalid')
    version = value['version']
    if (not isinstance(version, str) or not 1 <= len(version) <= 64
            or not version.isascii() or not version.isprintable()):
        raise ReleaseError('update_installed_identity_invalid')
    if platform == 'windows' and not VERSION.fullmatch(version):
        raise ReleaseError('update_installed_identity_invalid')
    if platform == 'android':
        name, signer = value['application_id'], value['apk_signer']
        if (not isinstance(name, str) or len(name) > 255 or not PACKAGE.fullmatch(name)
                or not isinstance(signer, str) or not DIGEST.fullmatch(signer)
                or not integer(value['sdk'], 255) or not integer(value['version_code'], 2100000000)):
            raise ReleaseError('update_installed_identity_invalid')
    return value


class DeviceInventory:
    def __init__(self, repository, content):
        self.repository = repository
        self.content = content
        with repository.connection(write=True) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS update_installed_devices (
                    id TEXT PRIMARY KEY, version BLOB NOT NULL, observed INTEGER NOT NULL
                )
            """)

    def authenticate(self, group_id):
        header = request.headers.get('Authorization', '')
        if not header.startswith('Bearer '):
            raise MaintenanceError('invalid_credential', 401)
        try:
            credential = digest(header[7:])
        except DeliveryError:
            raise MaintenanceError('invalid_credential', 401) from None
        device = self.content().software_device(credential)
        if device['group'] != group_id or not device['profile']:
            raise MaintenanceError('update_device_refused', 403)
        return device

    def record(self, device, identity):
        identity = _installed(identity, device['platform'])
        now = int(self.repository.clock())
        with self.repository.connection(write=True) as db:
            db.execute("""
                INSERT INTO update_installed_devices VALUES (?,?,?)
                ON CONFLICT(id) DO UPDATE SET version=excluded.version, observed=excluded.observed
            """, (device['id'], json.dumps(identity), now))
            db.execute('DELETE FROM update_installed_devices WHERE observed<?', (now - 90 * 86400,))
        return identity

    def reported(self, device):
        with self.repository.connection() as db:
            row = db.execute('SELECT version FROM update_installed_devices WHERE id=?',
                             (device['id'],)).fetchone()
        if row is None:
            return None
        return _installed(json.loads(row['version']), device['platform'])

    def rows(self, group_id):
        devices = self.content().software_devices()
        if any(device['group'] != group_id for device in devices):
            raise MaintenanceError('update_group_refused', 403)
        result = []
        with self.repository.connection() as db:
            reports = {row['id']: row for row in db.execute('SELECT * FROM update_installed_devices')}
            for device in devices:
                report = reports.get(device['id'])
                identity = None
                if report is not None:
                    try:
                        identity = _installed(json.loads(report['version']), device['platform'])
                    except ReleaseError:
                        pass
                # The profile and group are obtained again on every offer.
                result.append({**device, 'installed': identity,
                               'observed': report['observed'] if report is not None else None})
        return result


def register_distribution(app, repository, rollout, *, group_id, content, require, guard, body):
    inventory = DeviceInventory(repository, content)
    transfers = ArtifactTransfers()

    def bounded(function):
        @wraps(function)
        def action(*args, **kwargs):
            try:
                return function(*args, **kwargs)
            except ReleaseError as error:
                return jsonify(version=1, error=str(error)), 409
        return action

    def administrator(function):
        @guard
        @bounded
        @wraps(function)
        def action(*args, **kwargs):
            group = group_id()
            require(permissions.SOFTWARE_UPDATE, group=group)
            return function(group, *args, **kwargs)
        return action

    def enrolled(function):
        @guard
        @bounded
        @wraps(function)
        def action(*args, **kwargs):
            device = inventory.authenticate(group_id())
            return function(device, *args, **kwargs)
        return action

    @app.get('/api/updates/devices', endpoint='service.software_devices')
    @administrator
    def devices(group):
        rows = inventory.rows(group)
        node = host_row(group)
        if node is not None:
            rows.append(node)
        return jsonify(version=1, devices=rows)

    def enrolled_targets(group):
        rows = [{key: value for key, value in row.items() if key != 'observed' and key != 'platform'}
                for row in inventory.rows(group) if row['profile']]
        node = host_row(group)
        if node is not None:
            rows.append(node)
        return rows

    @app.post('/api/updates/preview', endpoint='service.software_preview')
    @administrator
    def preview(group):
        return jsonify(version=1, plan=rollout.preview(group, enrolled_targets(group), body()))

    @app.post('/api/updates/start', endpoint='service.software_start')
    @administrator
    def start(group):
        value = body()
        if not shape(value, {'policy', 'reviewed_id', 'confirm'}) or value['confirm'] is not True:
            raise MaintenanceError('update_confirmation_required', 400)
        operation = rollout.start(group, enrolled_targets(group), value['policy'], value['reviewed_id'])
        store = current_app.extensions['maintenance_store']
        with store.connection() as db:
            store.audit(db, 'software_rollout_confirmed', g.session_row['user_id'],
                        operation['operation_id'])
        return jsonify(version=1, operation=operation)

    @app.get('/api/updates/operation/<operation>', endpoint='service.software_operation')
    @administrator
    def operation_status(group, operation):
        return jsonify(version=1, operation=rollout.status(group, operation))

    @app.post('/api/updates/operation/<operation>/cancel', endpoint='service.software_cancel')
    @administrator
    def cancel(group, operation):
        result = rollout.cancel(group, operation)
        store = current_app.extensions['maintenance_store']
        with store.connection() as db:
            store.audit(db, 'software_rollout_cancelled', g.session_row['user_id'],
                        result['operation_id'])
        return jsonify(version=1, operation=result)

    @app.post('/api/updates/device/offer', endpoint='service.software_offer')
    @enrolled
    def offer(device):
        identity = inventory.record(device, body())
        result = rollout.offer(device['group'], device['id'], device['profile'], identity)
        if result is None:
            return jsonify(version=1, offer=None)
        root = safe_local_path(repository.root / result['release_id'])
        with (root / CATALOG).open('rb') as signed:
            raw = signed.read(MAX_CATALOG + 1)
        with (root / SIGNATURE).open('rb') as signed:
            signature = signed.read(SIGNATURE_BYTES + 1)
        return jsonify(version=1, offer=result,
                       catalog=base64.b64encode(raw).decode('ascii'),
                       signature=base64.b64encode(signature).decode('ascii'))

    @app.get('/api/updates/device/files/<operation>/<name>', endpoint='service.software_file')
    @enrolled
    def artifact(device, operation, name):
        installed = inventory.reported(device)
        permitted = None if installed is None else rollout.offer(
            device['group'], device['id'], device['profile'], installed)
        if permitted is None or permitted['operation_id'] != operation:
            raise MaintenanceError('update_assignment_refused', 404)
        entry = permitted['metadata']['files'].get(name)
        if entry is None:
            raise MaintenanceError('update_artifact_refused', 404)
        path = safe_local_path(repository.root / permitted['release_id'] / permitted['target'] / name)
        return transfers.response(path, entry)

    @app.post('/api/updates/device/report/<operation>', endpoint='service.software_report')
    @enrolled
    def report(device, operation):
        value = body()
        if not shape(value, {'state', 'proof', 'reason'}):
            raise MaintenanceError('update_report_invalid')
        return jsonify(version=1, result=rollout.report(
            device['group'], operation, device['id'], device['profile'],
            value['state'], proof=value['proof'], reason=value['reason'],
            installed=inventory.reported(device) if value['state'] in (
                'downloading', 'ready', 'installing') else None))
