from hashlib import sha256
from ipaddress import IPv4Address, IPv4Network
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding

from kiosk.delivery.state import DeliveryState
from kiosk.maintenance import site_setup as site
from kiosk.maintenance.deployment import DeploymentError
from kiosk.maintenance.setup import SetupError, _validate_new_authority
from kiosk.maintenance.store import MaintenanceStore


@unittest.skipUnless(os.name == 'nt', 'Windows installation and DPAPI')
class SiteSetupTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(prefix='kiosk-site-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / 'site'
        self.args = dict(address='192.168.10.11', group='fresh-site', password='isolatedFixture-1',
                         caddy=Path(temporary.name) / 'caddy.exe')
        for name, result in (
            ('verify_caddy', ''),
            ('attached_interfaces', ((IPv4Address(self.args['address']), IPv4Network('192.168.10.0/24')),)),
            ('_check_ports', None),
        ):
            self.enterContext(patch.object(site, name, return_value=result))

    def test_setup_activates_once_with_default_profiles_and_der_ca(self):
        original = site.prepare_site(self.root, **self.args)
        before = {path.relative_to(self.root): sha256(path.read_bytes()).digest()
                  for path in self.root.rglob('*') if path.is_file()}
        rerun = site.prepare_site(self.root, **dict(self.args, group='would-replace', password='ignore'))
        after = {path.relative_to(self.root): sha256(path.read_bytes()).digest()
                 for path in self.root.rglob('*') if path.is_file()}
        self.assertEqual(original, rerun)
        self.assertEqual(before, after)
        content = json.loads(site.config_path(self.root, 'content').read_bytes())
        self.assertTrue(content['ROAMING_WORKSPACE']['stage6_pages'])
        self.assertTrue(content['ROAMING_WORKSPACE']['mvp_feed'])
        self.assertEqual(content['KIOSK_ONBOARDING_PROFILES'], site.MODES)
        profiles = DeliveryState(content['DEVICE_DELIVERY_ROOT']).profiles_admin()['profiles']
        self.assertEqual({row['id']: row['mode'] for row in profiles},
                         {'site-kiosk': 'kiosk', 'site-tv': 'tv', 'events-default': 'local'})
        self.assertTrue(MaintenanceStore(self.root / 'maintenance/data/maintenance.sqlite').placement()['active'])
        ca_path = self.root / 'public/root-ca.pem'
        ca = x509.load_pem_x509_certificate(ca_path.read_bytes())
        self.assertEqual(ca.public_bytes(Encoding.DER), ca_path.with_suffix('.cer').read_bytes())

    def test_interruption_before_transfer_cannot_expose_an_incomplete_site(self):
        with patch.object(site.host, 'import_install', side_effect=RuntimeError('test interruption')):
            with self.assertRaisesRegex(RuntimeError, 'test interruption'):
                site.prepare_site(self.root, **self.args)
        self.assertFalse(self.root.exists())
        candidates = tuple(self.root.parent.glob('Kiosk-setup-*'))
        self.assertEqual(len(candidates), 1)
        pending = candidates[0] / 'install.json'
        first = pending.read_bytes()
        site.prepare_site(self.root, **self.args)
        self.assertEqual(pending.read_bytes(), first)
        self.assertTrue((self.root / 'install.json').is_file())

    def test_unrecognized_destination_is_never_reinitialized(self):
        self.root.mkdir()
        marker = self.root / 'owner-data.txt'
        marker.write_bytes(b'owner data')
        with self.assertRaises(FileNotFoundError):
            site.prepare_site(self.root, **self.args)
        self.assertEqual(list(self.root.iterdir()), [marker])
        self.assertEqual(marker.read_bytes(), b'owner data')

    def test_refuses_unavailable_lan_before_creating_state(self):
        with self.assertRaisesRegex(DeploymentError, 'site_address_unavailable'):
            site.prepare_site(self.root, **dict(self.args, address='192.168.11.11'))
        self.assertFalse(self.root.exists())

    def test_new_authority_validation_retries_live_clock_and_refuses_large_skew(self):
        refused = ValueError('publisher_authority_expired')
        install = Mock(side_effect=[refused, 'valid'])
        with patch('time.time', return_value=98), patch('time.sleep') as wait:
            self.assertEqual(_validate_new_authority(install, 100), 'valid')
        self.assertEqual(install.call_count, 2)
        wait.assert_called_once()
        install = Mock(side_effect=refused)
        with patch('time.time', return_value=30), patch('time.sleep') as wait:
            with self.assertRaisesRegex(SetupError, 'site_clock_unstable'):
                _validate_new_authority(install, 100)
        wait.assert_not_called()

    def test_logon_needs_a_saved_new_site_policy(self):
        self.root.mkdir()
        with patch.object(site, '_powershell') as shell:
            site.configure_logon(self.root, self.args['caddy'])
            site._write(self.root / site.LAUNCH_PROFILE, {'version': 1, 'start_on_login': False})
            site.configure_logon(self.root, self.args['caddy'])
            shell.assert_not_called()

    def test_readiness_probes_health_routes_instead_of_the_content_redirect(self):
        content = Mock(local_route='127.0.0.1', tls={'ca': 'example-ca.pem'})
        maintenance = Mock(local_route='127.0.0.1', tls={'ca': 'example-ca.pem'})
        content._local_https_status.side_effect = lambda path, _: 200 if path == '/api/version' else 302
        maintenance._local_https_status.return_value = 200
        with patch.object(site, 'Runtime', side_effect=(content, maintenance)), \
                patch('ssl.create_default_context') as context:
            self.assertTrue(site.health(self.root, self.args['caddy']))
            maintenance._local_https_status.assert_called_once_with('/api/health', context.return_value)


if __name__ == '__main__':
    unittest.main()
