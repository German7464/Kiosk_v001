from ipaddress import IPv4Network
import unittest
from unittest.mock import patch

from kiosk.maintenance.lan import AttachedLan, PRIVATE_RANGES, lan_https, local_peer_route
from kiosk.maintenance.setup import SetupError, create_lab


class AttachedLanTests(unittest.TestCase):
    def test_move_replaces_allowed_subnet_without_replacing_https_identity(self):
        scope = AttachedLan()
        with patch('kiosk.maintenance.lan.attached_networks', side_effect=(
                (IPv4Network('192.168.10.0/24'),), (IPv4Network('10.30.0.0/24'),), OSError('unavailable'))):
            scope.refresh()
            self.assertTrue(scope.allows('192.168.10.31'))
            self.assertFalse(scope.allows('10.30.0.31'))
            scope.refresh()
            self.assertFalse(scope.allows('192.168.10.31'))
            self.assertTrue(scope.allows('10.30.0.31'))
            self.assertFalse(scope.allows('10.30.1.31'))
            scope.refresh()
            self.assertFalse(scope.allows('10.30.0.31'))
            self.assertTrue(scope.allows('127.0.0.1'))

    def test_automatic_profile_requires_a_bound_peer(self):
        peer = 'https://192.168.10.20:29553'
        config = {'LAN_HTTPS': {'attached': True, 'local_peer_origin': peer}}
        self.assertEqual(lan_https(config), (PRIVATE_RANGES, peer))
        self.assertEqual(local_peer_route(config, peer, 'combined'), '127.0.0.1')
        self.assertIsNone(local_peer_route(config, peer, 'separated'))
        for value in ({'attached': True}, {'attached': False, 'local_peer_origin': peer},
                      {'attached': True, 'local_peer_origin': peer, 'networks': ['192.168.0.0/16']}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                lan_https({'LAN_HTTPS': value})

    def test_additional_hosts_require_the_explicit_network_profile(self):
        with self.assertRaisesRegex(SetupError, 'lan_attached_requires_shared_host'):
            create_lab('unused-site', attached_lan=True, admin_password='unused-fixture-secret', group_id='lab',
                       content_origin='https://192.168.10.20:29543', maintenance_origin='https://192.168.10.21:29553')
