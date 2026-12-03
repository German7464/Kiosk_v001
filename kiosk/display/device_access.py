"""Exchange an enrolled Windows device claim for a short-lived WebView voucher."""
import re
from pathlib import Path
from urllib.parse import urlsplit

from kiosk.delivery.protocol import decode, fields
from kiosk.publication import authority
from kiosk.publication.exporter import PackageError
from .connect import error_status
from .delivery_authority import PrivateState
from .delivery_transport import Transport
from .inapp_publisher import MaintenanceError, load_config, probe_publisher
from .lan_maintenance import MaintenanceRoute


VOUCHER_PATH = '/api/device-access/native'
VOUCHER_LIMIT = 512
HEX = re.compile(r'[0-9a-f]{64}')


def _access_failure(error, fallback):
    if isinstance(error, PackageError) and error_status(error) == 'time_required':
        return MaintenanceError('time_required')
    return MaintenanceError(fallback)


def native_voucher(root, *, login_ticket=None):
    """Return (verified origin, voucher), or None when legacy login is needed."""
    # The display owner replaces DPAPI state atomically. Read a snapshot without
    # taking its long-lived display lease or changing the enrolled device.
    try:
        native = PrivateState(Path(root) / 'private')
        data = native.data
        credential, secret = data.get('credential'), data.get('secret')
        binding, anchor = data.get('binding'), data.get('bootstrap')
        if data.get('revoked'):
            raise MaintenanceError('device_access_refused')
        if credential is None:
            return None
        if (not isinstance(binding, dict) or not isinstance(anchor, dict)
                or not isinstance(credential, dict) or credential.get('state') != 'approved'
                or credential.get('device_id') != binding.get('device_id')
                or type(credential.get('expires_at')) is not int
                or not isinstance(secret, str) or not HEX.fullmatch(secret)
                or native.now() >= credential['expires_at']):
            raise MaintenanceError('device_access_refused')
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise _access_failure(error, 'device_access_refused') from None

    site = data.get('site_profile')
    if site is not None and (not isinstance(site, dict) or set(site) != {
            'group', 'content_origin', 'maintenance_origin', 'maintenance_ca'}):
        raise MaintenanceError('device_access_refused')
    device_only = bool(site)
    body = {'credential': secret}
    if login_ticket is not None:
        if not site or not isinstance(login_ticket, str) or not HEX.fullmatch(login_ticket):
            raise MaintenanceError('device_access_refused')
        body['login_ticket'] = login_ticket
    if site:
        if (site.get('content_origin') != anchor.get('origin') or site.get('group') != anchor.get('group_id')):
            raise MaintenanceError('device_access_refused')
        origin, ca = site['maintenance_origin'], site['maintenance_ca']
        # The authenticated site allows account access. If the owner later
        # installs a matching local signer, the ordinary publishing gates apply.
        try:
            config = load_config(root)
            if config.maintenance_origin == origin and config.ca_pem == ca:
                _, _, scope = probe_publisher(config)
                device_only = scope.get('origin') != anchor['origin'] or scope.get('group_id') != anchor['group_id']
        except MaintenanceError:
            pass
    else:
        config = load_config(root)
        _, _, scope = probe_publisher(config)
        if scope.get('origin') != anchor.get('origin') or scope.get('group_id') != anchor.get('group_id'):
            raise MaintenanceError('device_access_refused')
        origin, ca = config.maintenance_origin, config.ca_pem

    try:
        authority.origin(origin)
        normalized = origin if urlsplit(origin).port is not None else origin + ':443'
        route = MaintenanceRoute.enrolled(native.root, origin, ca, native=native)
        transport = (route.transport(paths=(VOUCHER_PATH,)) if route else
                     Transport({'origin': normalized, 'tls_ca_pem': ca}, paths=(VOUCHER_PATH,)))
        # This fixed native call has no audit output, redirect, or browser credential.
        with transport.response(VOUCHER_PATH, body=body, authenticated=False) as response:
            if response.status in (404, 405) and not site:
                return None
            if response.status in (401, 403):
                raise MaintenanceError('device_access_refused')
            if (response.status != 200
                    or response.getheader('Content-Type', '').split(';', 1)[0] != 'application/json'):
                raise PackageError('device_access_response_refused')
            raw = response.read(VOUCHER_LIMIT + 1)
            if len(raw) > VOUCHER_LIMIT:
                raise PackageError('device_access_response_refused')
            value = decode(raw)
            fields(value, 'version voucher')
            voucher = value['voucher']
            if (type(value['version']) is not int or value['version'] != 1
                    or not isinstance(voucher, str) or not HEX.fullmatch(voucher)
                    or voucher in body.values()):
                raise PackageError('device_access_response_refused')
            return (origin, voucher, True) if device_only else (origin, voucher)
    except (OSError, ValueError, TypeError) as error:
        raise _access_failure(error, 'device_access_unavailable') from None
