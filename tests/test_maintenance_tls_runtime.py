"""Real pinned Caddy/Waitress loopback integration, no installation or OS trust."""
import hashlib
import json
import os
import socket
import ssl
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import request
from kiosk.display.delivery_transport import Transport
from kiosk.maintenance.serve import Runtime, verify_caddy
from kiosk.maintenance.setup import create_lab
from kiosk.publication.exporter import PackageError
from kiosk.trust.crypto import issue_tls_leaf, leaf_spki_sha256
from tools.development_lab import probe_https


@unittest.skipUnless(os.environ.get('KIOSK_STAGE5_TEST_CADDY'), 'Explicit pinned Caddy fixture required')
class TLSRuntimeTests(unittest.TestCase):
    def test_development_readiness_on_both_strict_https_services(self):
        with tempfile.TemporaryDirectory(prefix='kiosk-dev-ready-') as temporary:
            root = Path(temporary) / 'lab'
            with socket.socket() as content_socket, socket.socket() as maintenance_socket:
                content_socket.bind(('127.0.0.1', 0))
                maintenance_socket.bind(('127.0.0.1', 0))
                content = f'https://127.0.0.1:{content_socket.getsockname()[1]}'
                maintenance = f'https://127.0.0.1:{maintenance_socket.getsockname()[1]}'
            created = create_lab(root, content_origin=content, maintenance_origin=maintenance,
                                 group_id='preflight-test', admin_user='admin',
                                 admin_password='disposable-runtime-password')
            (root / 'logs').mkdir()
            ca = root / 'ca' / 'root-ca.pem'
            fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(ca.read_text())).hexdigest()
            runtimes = []
            try:
                for role, origin, expected in [('content', content, 404), ('maintenance', maintenance, 200)]:
                    runtime = Runtime(created[f'{role}_config'], role, caddy_path=os.environ['KIOSK_STAGE5_TEST_CADDY'])
                    runtimes.append(runtime)
                    runtime.start()
                    self.assertTrue(runtime.wait_ready(timeout=15))
                    service = dict(role=role, origin=origin, ca=ca, ca_sha256=fingerprint)
                    self.assertEqual(probe_https(service), (None, expected))
                    self.assertEqual(probe_https(dict(service, ca_sha256='0' * 64)),
                                     ('public_ca_fingerprint_mismatch', None))
                    reason, status = probe_https(dict(service, origin=origin.replace('127.0.0.1', 'localhost')))
                    self.assertIn(reason, ('tls_identity_or_validity_refused', 'tls_handshake_refused'))
                    self.assertIsNone(status)
            finally:
                for runtime in reversed(runtimes):
                    runtime.stop()

    def test_lan_reconnect_uses_new_socket_address_with_old_tls_and_http_identity(self):
        with tempfile.TemporaryDirectory(prefix='kiosk-reconnect-') as temporary:
            root = Path(temporary) / 'lab'
            with socket.socket() as listener:
                listener.bind(('127.0.0.1', 0))
                port = listener.getsockname()[1]
            content = f'https://192.0.2.124:{port}'
            created = create_lab(root, content_origin=content,
                                 maintenance_origin='https://127.0.0.1:25443',
                                 group_id='reconnect-test', admin_user='admin',
                                 admin_password='disposable-runtime-password')
            (root / 'logs').mkdir()
            config_path = Path(created['content_config'])
            config = json.loads(config_path.read_text())
            config['LAN_DISCOVERY'] = {'enabled': True, 'origin': content, 'label': 'Kiosk fixture'}
            config.pop('TLS_RENEWAL', None)
            config_path.write_text(json.dumps(config), encoding='utf-8')
            runtime = Runtime(config_path, 'content', caddy_path=os.environ['KIOSK_STAGE5_TEST_CADDY'])
            try:
                runtime.start()
                seen = []
                runtime.app.before_request(lambda: seen.append(request.path))
                with patch('kiosk.discovery.PORT', 0):
                    self.assertTrue(runtime.wait_ready(timeout=15))
                self.assertTrue(runtime.discovery.thread.is_alive())
                bootstrap = json.loads((root / 'group' / 'bootstrap.json').read_text())
                transport = Transport(bootstrap, route='127.0.0.1', paths=('/api/',))
                transport.pin = leaf_spki_sha256(Path(runtime.tls['cert']).read_text())
                transport.pin_kind = 'leaf'
                self.assertIn('content_version', transport.json('/api/version', authenticated=False))
                seen.clear()
                transport.pin = '0' * 64
                with self.assertRaisesRegex(PackageError, 'tls_publisher_pin_refused'):
                    transport.json('/api/version', authenticated=False)
                self.assertEqual(seen, [])
            finally:
                runtime.stop()

    def test_named_lan_combined_uses_exact_tls_over_loopback_in_both_directions(self):
        from cryptography import x509
        from kiosk.maintenance.content import ContentClient, ContentRefused

        with tempfile.TemporaryDirectory(prefix='kiosk-lan-dns-') as temporary:
            root = Path(temporary) / 'lab'
            with socket.socket() as first, socket.socket() as second:
                first.bind(('127.0.0.1', 0))
                second.bind(('127.0.0.1', 0))
                content = f'https://content.kiosk.test:{first.getsockname()[1]}'
                maintenance = f'https://maintenance.kiosk.test:{second.getsockname()[1]}'
            created = create_lab(root, content_origin=content, maintenance_origin=maintenance,
                                 group_id='named-lan-test', admin_password='disposable-runtime-password',
                                 networks=['192.168.10.0/24', '192.168.20.0/24'])
            (root / 'logs').mkdir()
            ca = root / 'ca' / 'root-ca.pem'
            runtimes = {}
            try:
                for side in ('maintenance', 'content'):
                    runtime = Runtime(created[f'{side}_config'], side,
                                      caddy_path=os.environ['KIOSK_STAGE5_TEST_CADDY'])
                    runtimes[side] = runtime
                    runtime.start()
                    with patch('kiosk.discovery.PORT', 0):
                        self.assertTrue(runtime.wait_ready(timeout=15))
                    self.assertIn('bind 0.0.0.0', (root / 'caddy' / f'{side}.caddyfile').read_text())
                    self.assertEqual(runtime.local_route, '127.0.0.1')

                maintenance_runtime = runtimes['maintenance']
                client = maintenance_runtime.app.extensions['maintenance_content']
                self.assertEqual(client.route, '127.0.0.1')
                self.assertEqual(client.origin, content)
                self.assertEqual(client.software_devices(), [])
                wrong_name = ContentClient(content.replace('content.', 'other.'), ca,
                                           'fixture', 'fixture', route='127.0.0.1')
                with self.assertRaisesRegex(ContentRefused, 'content_unavailable'):
                    wrong_name.software_devices()

                # Content sends a CSR to the named Maintenance issuer over the
                # same verified loopback transport. Both replacements retain SAN.
                for side, runtime in runtimes.items():
                    manager = runtime.tls_manager
                    record = manager.candidate()
                    runtime.rotate_edge(manager.select(record), record['spki'])
                    manager.commit(record)
                    cert = x509.load_pem_x509_certificate(Path(runtime.tls['cert']).read_bytes())
                    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
                    self.assertEqual(list(san), [x509.DNSName(side + '.kiosk.test')])
                self.assertEqual(client.software_devices(), [])
            finally:
                for runtime in reversed(tuple(runtimes.values())):
                    runtime.stop()

    def test_expired_maintenance_self_start_then_running_content_csr_rotation(self):
        caddy = Path(os.environ['KIOSK_STAGE5_TEST_CADDY'])
        verify_caddy(caddy)
        with tempfile.TemporaryDirectory(prefix='kiosk-s5-tls-') as temporary:
            root = Path(temporary) / 'lab'
            def port(host):
                with socket.socket() as probe:
                    probe.bind((host, 0))
                    return probe.getsockname()[1]
            content = 'https://127.0.0.1:' + str(port('127.0.0.1'))
            maintenance = 'https://127.0.0.2:' + str(port('127.0.0.2'))
            created = create_lab(root, content_origin=content, maintenance_origin=maintenance,
                                 group_id='tls-runtime-test', admin_user='admin',
                                 admin_password='disposable-runtime-password')
            (root / 'logs').mkdir()
            initial = {}
            for side, origin, remaining in (('maintenance', maintenance, -5),
                                             ('content', content, 2 * 86400 + 5)):
                from urllib.parse import urlsplit
                cert, key = issue_tls_leaf('pre-aged fixture',
                    (root / 'ca/issuer.pem').read_text(), (root / 'ca/issuer-key.pem').read_text(),
                    san_ips=[urlsplit(origin).hostname], san_dns=[], validity_days=7,
                    now=int(time.time()) - 7 * 86400 + remaining)
                folder = root / side / 'tls'
                (folder / 'chain.pem').write_text(cert + (root / 'ca/issuer.pem').read_text())
                (folder / 'key.pem').write_text(key)
                initial[side] = leaf_spki_sha256(cert)
            services = []
            try:
                trusted = Runtime(created['maintenance_config'], 'maintenance', caddy_path=caddy)
                services.append(trusted)
                trusted.start()
                trusted.wait_ready(timeout=15)
                self.assertNotEqual(initial['maintenance'], leaf_spki_sha256(Path(trusted.tls['cert']).read_text()))
                host = Runtime(created['content_config'], 'content', caddy_path=caddy)
                services.append(host)
                host.start()
                host.wait_ready(timeout=15)
                self.assertEqual(initial['content'], leaf_spki_sha256(Path(host.tls['cert']).read_text()))
                backend = host.thread
                deadline = time.monotonic() + 45
                while time.monotonic() < deadline and host.tls_manager.status['state'] != 'renewed':
                    time.sleep(.25)
                self.assertEqual(host.tls_manager.status['state'], 'renewed', host.tls_manager.status)
                self.assertNotEqual(initial['content'], leaf_spki_sha256(Path(host.tls['cert']).read_text()))
                self.assertIs(host.thread, backend)
                self.assertTrue(backend.is_alive())
                record = json.loads(host.tls_manager.pointer.read_text())
                self.assertEqual(record['spki'], leaf_spki_sha256(Path(host.tls['cert']).read_text()))
                host.wait_ready(timeout=5)
                host.stop()
                restored = Runtime(created['content_config'], 'content', caddy_path=caddy)
                services.append(restored)
                restored.start()
                restored.wait_ready(timeout=5)
                self.assertEqual(record['spki'], leaf_spki_sha256(Path(restored.tls['cert']).read_text()))
            finally:
                for service in reversed(services):
                    service.stop()
