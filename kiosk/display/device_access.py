"""Exchange an enrolled Windows device claim for a short-lived WebView voucher."""
import re
from pathlib import Path
from urllib.parse import urlsplit

from kiosk.delivery.protocol import decode, fields
from kiosk.publication.exporter import PackageError
from .delivery_authority import PrivateState
from .delivery_transport import Transport
from .inapp_publisher import MaintenanceError, load_config, probe_publisher


VOUCHER_PATH = '/api/device-access/native'
VOUCHER_LIMIT = 512
HEX = re.compile(r'[0-9a-f]{64}')


def native_voucher(root):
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
    except (OSError, ValueError, KeyError, TypeError):
        raise MaintenanceError('device_access_refused') from None

    config = load_config(root)
    _, _, scope = probe_publisher(config)
    if scope.get('origin') != anchor.get('origin') or scope.get('group_id') != anchor.get('group_id'):
        raise MaintenanceError('device_access_refused')

    origin = config.maintenance_origin
    normalized = origin if urlsplit(origin).port is not None else origin + ':443'
    try:
        transport = Transport({'origin': normalized, 'tls_ca_pem': config.ca_pem},
                              paths=(VOUCHER_PATH,))
        # This fixed native call has no audit output, redirect, or browser credential.
        with transport.response(VOUCHER_PATH, body={'credential': secret}, authenticated=False) as response:
            if response.status in (404, 405):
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
                    or not isinstance(voucher, str) or not HEX.fullmatch(voucher) or voucher == secret):
                raise PackageError('device_access_response_refused')
            return origin, voucher
    except (OSError, ValueError, TypeError):
        raise MaintenanceError('device_access_unavailable') from None
