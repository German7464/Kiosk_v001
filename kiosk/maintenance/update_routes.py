"""Maintenance-only release import, under the existing session and CSRF gates."""
from functools import wraps
import zipfile

from flask import abort, current_app, g, jsonify, request

from kiosk.core.update_release import ReleaseError
from . import permissions
from .update_distribution import register_distribution
from .update_rollout import UpdateRollout
from .update_store import UPLOAD_CHUNK, UpdateStore


def register_update_routes(app, group_id, require, guard, body, content):
    configured = app.config.get('SOFTWARE_UPDATE_ROOT')
    if not configured:
        return
    repository = UpdateStore(configured, clock=app.extensions['maintenance_clock'])
    rollout = UpdateRollout(repository)
    repository.admission_guard = rollout.require_import_slot
    register_distribution(app, repository, rollout, group_id=group_id, content=content,
                          require=require, guard=guard, body=body)

    def update_action(function):
        @guard
        @wraps(function)
        def view(*args, **kwargs):
            row = require(permissions.SOFTWARE_UPDATE, group=group_id())
            try:
                return function(row['id'], *args, **kwargs)
            except ReleaseError as error:
                code = str(error)
                status = {
                    'release_low_space': 507,
                    'release_upload_busy': 409,
                    'release_upload_refused': 404,
                    'release_sequence_refused': 409,
                    'release_chunk_offset': 409,
                    'release_trust_unconfigured': 409,
                    'release_expired_or_future': 409,
                    'update_rollout_busy': 409,
                }.get(code, 400)
                return jsonify(version=1, error=code), status
            except (OSError, zipfile.BadZipFile):
                return jsonify(version=1, error='release_storage_unavailable'), 503
        return view

    @app.get('/api/updates', endpoint='service.updates')
    @update_action
    def current(_owner):
        operation = rollout.latest(group_id())
        try:
            release_id, catalog = repository.current()
        except ReleaseError as error:
            return jsonify(version=1, release_id=None, catalog=None, operation=operation,
                           rollout=False, reason=str(error))
        return jsonify(version=1, release_id=release_id, catalog=catalog,
                       operation=operation, rollout=True)

    @app.post('/api/updates/import', endpoint='service.update_import')
    @update_action
    def start(owner):
        value = body()
        if not isinstance(value, dict) or value.keys() != {'size'}:
            raise ReleaseError('release_size_limit')
        with repository.connection() as db:
            rollout.require_import_slot(db)
        return jsonify(version=1, **repository.start_upload(owner, value['size']))

    @app.put('/api/updates/import/<identity>', endpoint='service.update_upload')
    @update_action
    def append(owner, identity):
        offset = request.headers.get('X-Kiosk-Offset', '')
        if (request.mimetype != 'application/octet-stream' or not offset.isascii()
                or not offset.isdecimal() or len(offset) > 10):
            raise ReleaseError('release_chunk_invalid')
        request.max_content_length = UPLOAD_CHUNK + 1
        data = request.stream.read(UPLOAD_CHUNK + 1)
        if len(data) > UPLOAD_CHUNK:
            abort(413)
        received = repository.append(owner, identity, int(offset), data)
        return jsonify(version=1, received=received)

    @app.post('/api/updates/import/<identity>', endpoint='service.update_finish')
    @update_action
    def finish(owner, identity):
        release_id = repository.finish_upload(owner, identity)
        store = current_app.extensions['maintenance_store']
        with store.connection() as db:
            store.audit(db, 'software_release_imported', g.session_row['user_id'], release_id)
        return jsonify(version=1, release_id=release_id)

    @app.delete('/api/updates/import/<identity>', endpoint='service.update_cancel')
    @update_action
    def cancel(owner, identity):
        repository.cancel_upload(owner, identity)
        return jsonify(version=1, cancelled=True)
