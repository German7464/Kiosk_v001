"""Exercise the Windows MVP request/result boundary without a device enrollment."""
from pathlib import Path
from types import SimpleNamespace
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from kiosk.delivery.protocol import decode, encode, sha
from kiosk.display import page_view
from kiosk.display.coordinator import DisplayRun
from kiosk.display.delivery_client import Client
from kiosk.publication import authority
from kiosk.publication.exporter import PackageError


class WindowsVisitorTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.key = 'a' * 64
        self.package = 'b' * 64
        self.view = self.root / self.key / 'index.html'
        self.view.parent.mkdir()
        (self.view.parent / 'view.json').write_bytes(encode({'package_sha256': self.package}))
        self.send = Mock(return_value={'liked': True})
        self.run = DisplayRun(SimpleNamespace(pid=99, poll=lambda: None), self.view, False,
                              profile=self.root, session='c' * 32, visitor=self.send)
        self.command = self.root / 'feed-visitor-request.json'
        self.result = self.root / 'feed-visitor-result.json'
        self.status = {
            'session_id': self.run.session, 'process_id': 99, 'package_sha256': self.package,
            'view_key': self.key, 'mode': 'kiosk', 'renderer_ready': True, 'navigation_success': True,
            'startup_failed': False, 'feed_version': 1, 'web_messages': True,
        }
        self.request = {
            'session_id': self.run.session, 'process_id': 99, 'package': self.package,
            'view': self.key, 'action': 'react',
            'payload': {'session': 'd' * 32, 'request_id': 'e' * 32, 'post_id': '1', 'liked': True},
        }

    def provide(self, sequence=1, **overrides):
        (self.root / 'display-status.json').write_bytes(encode(self.status))
        envelope = dict(self.request, sequence=sequence, created_ms=int(time.time() * 1000))
        envelope.update(overrides)
        self.command.write_bytes(encode(envelope))

    def test_consumes_once_and_response_uses_the_same_session_and_sequence(self):
        self.provide()
        self.run.poll_visitor()
        self.send.assert_called_once_with(self.package, 'react', self.request['payload'])
        self.assertFalse(self.command.exists())
        self.assertEqual(decode(self.result.read_bytes()), {
            'session_id': self.run.session, 'process_id': 99, 'sequence': 1, 'result': {'liked': True}})
        self.provide()
        self.run.poll_visitor()
        self.assertEqual(self.send.call_count, 1)
        self.assertFalse(self.command.exists())

    def test_malformed_offline_and_wrong_scope_do_not_send(self):
        for sequence, (field, value) in enumerate((
                ('package', 'f' * 64), ('process_id', 100), ('session_id', 'f' * 32),
                ('action', 'approve'), ('view', 'f' * 64), ('created_ms', 1),
                ('payload', {'text': '<b>', 'session': 'd' * 32})), start=1):
            with self.subTest(field=field):
                self.provide(sequence, **{field: value})
                self.run.poll_visitor()
                self.assertFalse(self.command.exists())
                self.send.assert_not_called()
        self.provide(8)
        self.run.poll_visitor(online=False)
        self.assertIsNone(decode(self.result.read_bytes())['result'])
        for sequence, (field, value) in enumerate((
                ('mode', 'tv'), ('feed_version', 0), ('web_messages', False),
                ('view_key', 'f' * 64), ('renderer_ready', False)), start=9):
            old = self.status[field]
            with self.subTest(status_field=field):
                self.status[field] = value
                self.provide(sequence)
                self.run.poll_visitor()
                self.assertIsNone(decode(self.result.read_bytes())['result'])
                self.status[field] = old
        self.send.assert_not_called()

    def test_timeout_and_unknown_command_never_schedule_follow_up(self):
        self.send.side_effect = PackageError('network_unavailable')
        self.provide()
        self.run.poll_visitor()
        self.run.poll_visitor()
        self.assertEqual(self.send.call_count, 1)
        self.assertIsNone(decode(self.result.read_bytes())['result'])
        self.command.write_bytes(b'{"sequence":1,"sequence":2}')
        self.run.poll_visitor()
        self.assertEqual(self.send.call_count, 1)
        self.command.write_bytes(b'{' * 9000)
        self.run.poll_visitor()
        self.assertEqual(self.send.call_count, 1)
        self.assertFalse(self.command.exists())

    def test_waiting_switch_reuses_command_until_renderer_reports_ready(self):
        target = self.root / ('f' * 64) / 'index.html'
        token = '0' * 32
        self.run.pending = (token, target, self.package, 'kiosk')
        status = dict(self.status, switch_request_id=token, switch_state='waiting')
        (self.root / 'display-status.json').write_bytes(encode(status))
        self.assertFalse(self.run.switch_to_active(timeout=.2))
        self.assertEqual(self.run.pending[0], token)
        self.assertEqual(self.run.view, self.view)
        status.update(switch_state='ready', view_key=target.parent.name)
        (self.root / 'display-status.json').write_bytes(encode(status))
        with patch('kiosk.display.coordinator._save_ready') as save:
            self.assertTrue(self.run.switch_to_active(timeout=.2))
        save.assert_called_once()
        self.assertIsNone(self.run.pending)
        self.assertEqual(self.run.view, target)


class WindowsVisitorTransportTests(unittest.TestCase):
    def test_submit_checked_package_current_registration_and_strict_response(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        client = Client.__new__(Client)
        client.store = Path(temporary.name)
        client.route_address = '192.0.2.1'
        state = {'credential': {'expires_at': 200}, 'trust': {'expires_at': 200, 'tls_pin': 'f' * 64}}
        client.native = SimpleNamespace(accepted=lambda package: {'kind': 'pages', 'display': {'mode': 'kiosk'}},
                                        data=state, now=lambda: 100)
        raw = encode({'resource_contract': 2})
        package = sha(raw)
        revision = client.store / 'pages' / 'revisions' / package
        revision.mkdir(parents=True)
        (revision / 'manifest.json').write_bytes(raw)
        client.connect = Mock()
        response = client.connect.return_value.json
        response.return_value = {'accepted': True}
        message = {'text': 'Anonymous', 'session': 'a' * 32, 'request_id': 'b' * 32}
        self.assertEqual(client._submit_visitor(package, 'feedback', message), {'accepted': True})
        client.connect.assert_called_once_with(route='192.0.2.1')
        response.assert_called_once_with('/api/v2/feed/feedback', body={'package': package, 'payload': message})

        response.return_value = {'accepted': False}
        with self.assertRaisesRegex(PackageError, 'visitor_result_refused'):
            client._submit_visitor(package, 'feedback', message)
        state['revoked'] = True
        with self.assertRaisesRegex(PackageError, 'visitor_scope_refused'):
            client._submit_visitor(package, 'feedback', message)
        self.assertEqual(response.call_count, 2)


class WindowsRendererCompatibilityTests(unittest.TestCase):
    def test_cache_pairs_are_exact_and_old_view_cannot_claim_feed_abi(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            package = '0' * 64
            assets = {
                'index.html': b'known-index', 'page_bootstrap.js': b'known-bootstrap',
                'page_display.js': b'old-js', 'page_display.css': b'old-css',
            }
            descriptor = {
                'schema_version': 1, 'renderer': 'pages-v1', 'revision': '1',
                'package_sha256': package, 'mode': 'kiosk', 'files': [],
            }
            for name, value in assets.items():
                (root / name).write_bytes(value)
                descriptor['files'].append(dict(path=name, size=len(value), sha256=sha(value)))
            (root / 'view.json').write_bytes(encode(descriptor))
            pair = (sha(assets['page_display.js']), sha(assets['page_display.css']))
            current = (sha(b'new-js'), sha(b'new-css'))
            with patch.object(page_view, 'ALLOWED_CACHE_RENDERERS', {pair, current}):
                build = authority.page_renderer_build_id(*pair)
                self.assertEqual(page_view.verify_page_view(root, package_identity=package, mode='kiosk',
                    expected_renderer=build, return_build=True), build)
                with self.assertRaisesRegex(PackageError, 'cached_renderer_mismatch'):
                    page_view.verify_page_view(root, package_identity=package, mode='kiosk',
                        expected_renderer=authority.page_renderer_build_id(*current))
                descriptor['feed_version'] = 1
                (root / 'view.json').write_bytes(encode(descriptor))
                with self.assertRaisesRegex(PackageError, 'invalid_cached_view'):
                    page_view.verify_page_view(root, package_identity=package, mode='kiosk')
                with patch.object(page_view, 'ALLOWED_FEED_CACHE_RENDERERS', {pair, current}):
                    self.assertEqual(page_view.verify_page_view(root, package_identity=package,
                        mode='kiosk', expected_renderer=build, return_build=True), build)
