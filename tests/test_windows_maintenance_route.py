import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from kiosk.display.lan_maintenance import MaintenanceRoute
from kiosk.display.maintenance_broker import MaintenanceBroker
from kiosk.publication.exporter import PackageError


ORIGIN = 'https://192.168.10.20:29553'
CONTENT = 'https://192.168.10.20:29543'


class RouteTests(unittest.TestCase):
    def setUp(self):
        # A minimal DER blob is enough for the scope comparison. Network
        # certificate validation itself is exercised with live TLS.
        self.ca = '-----BEGIN CERTIFICATE-----\nY2E=\n-----END CERTIFICATE-----\n'
        self.native = SimpleNamespace(now=lambda: 10, data={
            'bootstrap': {'origin': CONTENT, 'tls_ca_pem': self.ca, 'group_id': 'lab'},
            'binding': {'device_id': 'device'}, 'credential': {'state': 'approved', 'device_id': 'device', 'expires_at': 40},
            'trust': {'pin_kind': 'issuer', 'tls_pin': 'issuer', 'expires_at': 40}, 'secret': 'private',
            'site_profile': {'content_origin': CONTENT, 'group': 'lab', 'maintenance_origin': ORIGIN,
                             'maintenance_ca': self.ca},
        })

    def test_only_exact_cohosted_issuer_profile_is_eligible(self):
        self.assertIsNotNone(MaintenanceRoute.enrolled('private', ORIGIN, self.ca, self.native))
        self.assertIsNone(MaintenanceRoute.enrolled('private', 'https://192.168.10.21:29553', self.ca, self.native))
        self.assertIsNone(MaintenanceRoute.enrolled('private', 'https://192.168.10.20:29554', self.ca, self.native))
        self.native.data['trust']['pin_kind'] = 'leaf'
        self.assertIsNone(MaintenanceRoute.enrolled('private', ORIGIN, self.ca, self.native))

    def test_public_and_unverified_discovery_replies_do_not_open_maintenance(self):
        route = MaintenanceRoute.enrolled('private', ORIGIN, self.ca, self.native)
        connection = object()

        def verify(native, address):
            if address == '192.168.10.21':
                raise PackageError('wrong signed group')

        with patch.object(route, '_transport') as transport, patch.object(route, '_peer_verified', side_effect=verify) as peer:
            with patch('kiosk.display.lan_maintenance.search_lan', return_value=['8.8.8.8', '192.168.10.21', '192.168.10.22']):
                transport.return_value.open_https.side_effect = [OSError('old address down'), connection]
                address, chosen = route._open(self.native, route._scope(self.native))
        self.assertEqual(address, '192.168.10.22')
        self.assertIs(chosen, connection)
        self.assertEqual([item.args[1] for item in peer.call_args_list], ['192.168.10.21', '192.168.10.22'])
        self.assertEqual([item.args[1] for item in transport.call_args_list], [None, '192.168.10.22'])


class BrokerTests(unittest.TestCase):
    def test_exact_application_headers_through_private_loopback_only(self):
        received = []

        class Upstream(BaseHTTPRequestHandler):
            def do_POST(self):
                received.append((self.path, self.headers['Origin'], self.headers['Cookie'],
                                 self.headers.get('X-Kiosk-Offset'), self.headers.get('Content-Type'),
                                 self.headers.get('X-Kiosk-Broker-Key'), self.rfile.read(int(self.headers['Content-Length']))))
                self.send_response(201)
                self.send_header('Set-Cookie', 'first=value1; HttpOnly; Secure')
                self.send_header('Set-Cookie', 'second=value2; HttpOnly; Secure')
                self.send_header('Location', ORIGIN + '/published')
                self.send_header('Connection', 'close, X-Remove-Me')
                self.send_header('X-Remove-Me', 'not end to end')
                self.end_headers()
                self.wfile.write(b'created')

            def log_message(self, *_):
                pass

        server = ThreadingHTTPServer(('127.0.0.1', 0), Upstream)
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .1}, daemon=True)
        thread.start()

        def open_connection():
            connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=3)
            connection.connect()
            return None, None, connection

        broker = MaintenanceBroker(SimpleNamespace(connect=open_connection))
        try:
            port = int(broker.environment()['KIOSK_MAINTENANCE_BROKER_PORT'])
            client = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
            try:
                client.request('POST', '/publish', b'blocked')
                with client.getresponse() as refused:
                    self.assertEqual(refused.status, 403)
                    self.assertFalse(received)
                key = broker.environment()['KIOSK_MAINTENANCE_BROKER_KEY']
                chunk = b'\x00\xff\x80draft'
                client.request('POST', '/api/feed/uploads/test-upload', chunk, {
                    'X-Kiosk-Broker-Key': key, 'Origin': ORIGIN, 'Cookie': 'saved=1',
                    'X-Kiosk-Offset': '1048576', 'Content-Type': 'application/octet-stream',
                })
                with client.getresponse() as accepted:
                    self.assertEqual(accepted.status, 201)
                    self.assertEqual(accepted.getheader('Location'), ORIGIN + '/published')
                    self.assertIsNone(accepted.getheader('X-Remove-Me'))
                    self.assertEqual(len([value for name, value in accepted.getheaders() if name == 'Set-Cookie']), 2)
                    self.assertEqual(accepted.read(), b'created')
                self.assertEqual(received, [('/api/feed/uploads/test-upload', ORIGIN, 'saved=1',
                                             '1048576', 'application/octet-stream', None, chunk)])
            finally:
                client.close()
        finally:
            broker.close()
            server.shutdown()
            server.server_close()
            thread.join()
