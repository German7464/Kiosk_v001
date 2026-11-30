"""Prepare approved Windows software updates using native delivery and the manual installer."""
from __future__ import annotations

import base64
import hashlib
import json
import shutil

from kiosk.core import update_owner
from kiosk.core.update import DATA_SCHEMA_VERSION
from kiosk.core.update_release import DIGEST, ReleaseError, compatibility, integer, verify_catalog
from kiosk.delivery.protocol import encode
from kiosk.launcher.storage import safe_local_path
from kiosk.publication.store import _atomic_write
from . import updater
from .delivery_capture import Capture
from .delivery_transport import Transport


MIN_FREE = 1024**3
PROFILE = 'software-update.json'
DEVICE_ROUTE = '/api/updates/device/'


def _read(path, limit):
    with safe_local_path(path).open('rb') as stream:
        raw = stream.read(limit + 1)
    if not raw or len(raw) > limit:
        raise ReleaseError('update_local_configuration_refused')
    return raw


def _configured_transport(client):
    private = safe_local_path(client.private)
    config = json.loads(_read(private / PROFILE, 4096))
    if (not isinstance(config, dict)
            or config.keys() != {'group', 'origin', 'tls_pin', 'pin_kind'}
            or config['pin_kind'] not in ('leaf', 'issuer')
            or not isinstance(config['tls_pin'], str)
            or not DIGEST.fullmatch(config['tls_pin'])):
        raise ReleaseError('update_local_configuration_refused')
    # Verify the enrollment and current Content authority before presenting its
    # bearer to the independently provisioned authority for this same group.
    client._online_authority()
    native = client.native.data
    if config['group'] != native['bootstrap']['group_id']:
        raise ReleaseError('update_group_refused')
    ca = _read(private / 'software-update-ca.pem', 16384).decode('ascii')
    public_key = _read(private / 'software-release-key.pem', 4096)
    transport = Transport({'origin': config['origin'], 'tls_ca_pem': ca},
                          secret=native['secret'], paths=(DEVICE_ROUTE,))
    transport.pin, transport.pin_kind = config['tls_pin'], config['pin_kind']
    return transport, public_key


def installed_identity():
    return dict(target='windows-client', version=updater.installed_version(),
                core_api=1, data_schema=DATA_SCHEMA_VERSION)


def _report(transport, operation, state, *, reason=None, proof=None):
    return transport.json(DEVICE_ROUTE + 'report/' + operation,
                          body={'state': state, 'reason': reason, 'proof': proof})['result']


def prepare(client, *, install=False):
    """Validate a live offer and obtain its exact bound legacy package."""
    cache = safe_local_path(client.private / 'software-updates')
    cache.mkdir(exist_ok=True)
    owner = update_owner.Owner(cache / 'download.owner')
    try:
        transport, key = _configured_transport(client)
        installed = installed_identity()
        answer = transport.json(DEVICE_ROUTE + 'offer', body=installed)
        offer = answer['offer']
        if offer is None:
            return {'state': 'no_offer'}
        operation = offer['operation_id']
        # Stable operation IDs are hex and cannot inject a route, query or path.
        if not isinstance(operation, str) or not DIGEST.fullmatch(operation):
            raise ReleaseError('update_offer_refused')
        raw = base64.b64decode(answer['catalog'], validate=True)
        signature = base64.b64decode(answer['signature'], validate=True)
        catalog = verify_catalog(raw, signature, key, now=client.native.now())
        release_id = hashlib.sha256(raw).hexdigest()
        target = catalog['targets']['windows-client']
        if (offer['release_id'] != release_id or offer['metadata'] != target
                or offer['sequence'] != catalog['sequence'] or offer['target'] != 'windows-client'):
            raise ReleaseError('update_offer_refused')
        reason = compatibility('windows-client', target, installed)
        if reason is not None:
            raise ReleaseError(reason)
        folder = cache_package(cache, release_id, catalog['sequence'], target,
                               operation, transport, offer['state'])
        nested = updater.verify(folder)
        if nested['version'] != target['version'] or nested.get('data_schema') != target['data_schema']:
            raise ReleaseError('update_package_identity_mismatch')
        _report(transport, operation, 'ready')
        if install:
            return _activate(client, cache, folder, transport, catalog, target, operation, release_id)
        return {'state': 'ready', 'operation': operation, 'release': release_id, 'package': str(folder),
                'version': target['version']}
    finally:
        owner.close()


def _activate(client, cache, folder, transport, catalog, target, operation, release):
    prior = client.active_publication()
    if prior is None:
        raise ReleaseError('update_publication_recovery_missing')
    if client.native.now() >= catalog['expires']:
        raise ReleaseError('release_expired_or_future')
    receipt = cache / 'activation.json'
    facts = {'operation': operation, 'release': release, 'retained': prior,
             'from_version': target['from_version'], 'to_version': target['version'],
             'binding': client.native.data['binding']['device_id']}
    if receipt.exists():
        existing = json.loads(_read(receipt, 8192))
        if existing.get('state') not in ('reported', 'failed'):
            raise ReleaseError('update_activation_pending')
    _atomic_write(receipt, encode({**facts, 'state': 'claimed'}))
    approval = _report(transport, operation, 'installing')
    if approval.get('state') != 'installing' or approval.get('transitioned') is not True:
        raise ReleaseError('update_activation_pending')
    try:
        result = updater.upgrade(folder, relaunch=False)
    except Exception:
        _report(transport, operation, 'failed', reason='windows_activation_refused')
        _atomic_write(receipt, encode({**facts, 'state': 'failed'}))
        raise
    _atomic_write(receipt, encode({**facts, 'state': 'handed_off',
                                   'transaction': result['transaction_id']}))
    return result


def report_runtime(client, ready_package):
    """Run after the existing native readiness + cache check, using its measured package."""
    cache = safe_local_path(client.private / 'software-updates')
    receipt = safe_local_path(cache / 'activation.json')
    if not receipt.is_file():
        return
    owner = update_owner.Owner(cache / 'download.owner')
    try:
        facts = json.loads(_read(receipt, 8192))
        if facts.get('state') not in ('handed_off', 'installed_reported'):
            return
        operation = facts['operation']
        if (not DIGEST.fullmatch(operation)
                or facts['binding'] != client.native.data['binding']['device_id']
                or facts['retained']['package_id'] != ready_package):
            return
        result = updater.upgrade_status()
        if result.get('state') == 'committed' and not result.get('transaction_id'):
            # The first status call may finalize the detached helper's journal.
            result = updater.upgrade_status()
        if result.get('transaction_id') != facts['transaction']:
            return
        transport, _ = _configured_transport(client)
        if result.get('state') in ('rolled_back', 'recovery-required'):
            _report(transport, operation, 'failed', reason='windows_activation_failed')
            _atomic_write(receipt, encode({**facts, 'state': 'failed'}))
            return
        identity = installed_identity()
        if result.get('state') != 'committed' or identity['version'] != facts['to_version']:
            return
        if facts['state'] == 'handed_off':
            _report(transport, operation, 'installed')
            facts['state'] = 'installed_reported'
            _atomic_write(receipt, encode(facts))
        _report(transport, operation, 'healthy', proof={
            'installed': identity, 'runtime_healthy': True, 'data_preserved': True,
        })
        _atomic_write(receipt, encode({**facts, 'state': 'reported'}))
    finally:
        owner.close()


def cache_package(cache, release, sequence, target, operation, transport, state):
    """Call the document-delivery Range verifier with a separate software cache."""
    floor = cache / 'accepted.json'
    if floor.is_file():
        prior = json.loads(_read(floor, 4096))
        if (not isinstance(prior, dict) or not integer(prior.get('sequence')) or sequence < prior['sequence']
                or sequence == prior['sequence'] and prior.get('release') != release):
            raise ReleaseError('release_sequence_refused')
    if not floor.is_file() or sequence > prior['sequence']:
        _atomic_write(floor, encode({'sequence': sequence, 'release': release}))
    content_id = hashlib.sha256(encode(target['files'])).hexdigest()
    directory = safe_local_path(cache / content_id)
    directory.mkdir(exist_ok=True)
    folder = safe_local_path(directory / 'package')
    folder.mkdir(exist_ok=True)
    if {item.name for item in folder.iterdir()} - target['files'].keys():
        raise ReleaseError('update_cache_refused')
    journal_path = directory / 'download.json'
    journal = json.loads(_read(journal_path, 4096)) if journal_path.is_file() else {'offsets': {}}
    capture = Capture(directory)
    missing = {name: entry for name, entry in target['files'].items()
               if not capture._valid(folder, name, entry)}
    if missing and shutil.disk_usage(folder).free < MIN_FREE + sum(item['size'] for item in missing.values()):
        raise ReleaseError('release_low_space')
    if state == 'queued':
        _report(transport, operation, 'downloading')
    for name, entry in missing.items():
        path = safe_local_path(folder / name)
        capture._download(path, name, entry, release, transport, journal, journal_path,
                          path_prefix=DEVICE_ROUTE + 'files/' + operation, authenticated=True)
    return folder
