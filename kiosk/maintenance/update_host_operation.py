"""Connect the elevated, detached host updater to one reviewed rollout."""
from flask import current_app

from kiosk.core.update_release import DIGEST, ReleaseError
from kiosk.launcher.storage import safe_local_path
from .update_rollout import UpdateRollout
from .update_store import UpdateStore


def _host_config(config):
    root = config.get('SOFTWARE_UPDATE_HOST_ROOT')
    if not root:
        return None, None
    placement = config.get('MAINTENANCE_PLACEMENT') or {}
    if placement.get('mode') != 'combined' or placement.get('side') != 'maintenance':
        raise ReleaseError('update_host_placement_unsupported')
    return safe_local_path(root), 'host:' + placement['node']


def host_row(group):
    root, identity = _host_config(current_app.config)
    if root is None:
        return None
    from .update_host import HostUpdate

    try:
        installed = HostUpdate(root).review_identity()
    except OSError as error:
        raise ReleaseError('update_host_version_unavailable') from error
    return {'id': identity, 'group': group, 'profile': 'server',
            'installed': installed, 'platform': 'windows-server'}


def apply_host(config, root, group, operation):
    from .update_host import HostUpdate

    configured, identity = _host_config(config)
    if configured is None or safe_local_path(root) != configured:
        raise ReleaseError('update_host_root_refused')
    if not isinstance(operation, str) or not DIGEST.fullmatch(operation):
        raise ReleaseError('update_operation_invalid')
    store = UpdateStore(safe_local_path(config['SOFTWARE_UPDATE_ROOT']))
    rollout = UpdateRollout(store)
    installer = HostUpdate(configured, store=store)
    installed = installer.installed()
    offer = rollout.offer(group, identity, 'server', installed)
    if offer is None or offer['operation_id'] != operation or offer['target'] != 'windows-host':
        raise ReleaseError('update_host_offer_refused')

    claimed = False

    def authorize():
        nonlocal claimed
        rollout.report(group, operation, identity, 'server', 'ready', installed=installed)
        approval = rollout.report(group, operation, identity, 'server', 'installing',
                                  installed=installed)
        if approval['transitioned'] is not True:
            raise ReleaseError('update_activation_pending')
        claimed = True

    try:
        result = installer.activate(offer['release_id'], authorize=authorize)
    except Exception:
        if claimed:
            rollout.report(group, operation, identity, 'server', 'failed',
                           reason='update_host_activation_failed')
        raise
    if result.get('phase') != 'healthy' or not result.get('proof'):
        rollout.report(group, operation, identity, 'server', 'failed',
                       reason='update_host_health_missing')
        return result
    rollout.report(group, operation, identity, 'server', 'installed')
    rollout.report(group, operation, identity, 'server', 'healthy', proof=result['proof'])
    return result
