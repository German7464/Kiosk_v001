import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from kiosk.display.delivery_transport import Transport
from kiosk.display.windows_diagnostics import WindowsDiagnostics, enrollment_scope


class FixtureTransport:
    def __init__(self, respond):
        self.respond = respond
        self.batches = []

    def diagnostics(self, events):
        self.batches.append(events)
        return self.respond(events)


class WindowsClientDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)

    def queue(self, scope='a' * 64):
        directory = self.root / scope
        directory.mkdir(exist_ok=True)
        return WindowsDiagnostics(directory)

    def test_scopes_bind_to_enrollments_not_rotating_credentials(self):
        state = {'bootstrap': {'server_id': 'server', 'group_id': 'group'},
                 'binding': {'device_id': 'screen', 'request_id': 'enrollment'},
                 'credential': {'expires_at': 1}, 'secret': 'one'}
        first = enrollment_scope(state)
        self.assertRegex(first, r'^[0-9a-f]{64}$')
        self.assertEqual(first, enrollment_scope({**state, 'credential': {'expires_at': 2}, 'secret': 'two'}))
        for field in ('device_id', 'request_id'):
            self.assertNotEqual(first, enrollment_scope({**state, 'binding': {**state['binding'], field: 'other'}}))
        for field in ('server_id', 'group_id'):
            self.assertNotEqual(first, enrollment_scope({**state, 'bootstrap': {**state['bootstrap'], field: 'other'}}))
        self.assertIsNone(enrollment_scope({**state, 'revoked': True}))
        self.queue(first).record('delivery_activated')
        self.assertFalse(self.queue('b' * 64).pending())

    def test_batches_survive_interruption_and_ack_only_matching_ids(self):
        queue = self.queue()
        for _ in range(20):
            queue.record('delivery_activated')
        forged = FixtureTransport(lambda events: {'accepted': ['f' * 32]})
        queue.flush(forged)
        self.assertEqual(len(forged.batches[0]), 16)
        queue = self.queue()
        partial = FixtureTransport(lambda events: {'accepted': [events[0]['id']]})
        queue.flush(partial)
        self.assertEqual(partial.batches[0], forged.batches[0])
        queue = self.queue()
        verified = FixtureTransport(lambda events: {'accepted': [item['id'] for item in events]})
        queue.flush(verified)
        self.assertEqual(len(verified.batches[0]), 16)
        self.assertNotIn(partial.batches[0][0]['id'], [item['id'] for item in verified.batches[0]])
        queue = self.queue()
        queue.flush(verified)
        self.assertEqual(len(verified.batches[1]), 3)
        self.assertFalse(queue.pending())

    def test_requires_fixed_native_fields_and_complete_lines(self):
        queue = self.queue()
        queue.record('delivery_activated')
        rows, _ = queue._state()
        base = rows[0]
        filename = queue.directory / 'native-admin-20261202.jsonl'
        with filename.open('w', encoding='utf-8', newline='\n') as stream:
            for bad in ({'reason': 'C:/private/trace.log'}, {'frames': ['http://example.test']},
                        {'token': 'secret'}):
                stream.write(json.dumps({**base, **bad, 'id': 'b' * 32}) + '\n')
            stream.write(json.dumps({**base, 'id': 'c' * 32}))
        accepted = FixtureTransport(lambda events: {'accepted': [item['id'] for item in events]})
        queue.flush(accepted)
        self.assertEqual([accepted.batches[0][0]['id']], [base['id']])

    def test_upload_does_not_hold_record_lock_or_start_a_second_sender(self):
        queue = self.queue()
        queue.record('delivery_activated')
        entered, release = threading.Event(), threading.Event()

        def respond(events):
            entered.set()
            release.wait(5)
            return {'accepted': [events[0]['id']]}

        sender = FixtureTransport(respond)
        queue.offer(lambda: sender)
        original = queue.worker
        try:
            self.assertTrue(entered.wait(5))
            queue.offer(lambda: sender)
            self.assertIs(queue.worker, original)
            queue.record('delivery_activated')
        finally:
            release.set()
            original.join(5)
        self.assertFalse(original.is_alive())
        self.assertEqual(len(sender.batches), 1)
        self.assertTrue(queue.pending())

    def test_native_operation_header_is_used_only_on_maintenance_route(self):
        response = Mock(status=200)
        response.getheaders.return_value = []
        response.getheader.side_effect = lambda name, default=None: default
        operation = 'a' * 32
        with patch('kiosk.display.delivery_transport.ssl.SSLContext'):
            transport = Transport({'origin': 'https://fixture.invalid:443', 'tls_ca_pem': ''},
                                  secret='local-fixture-token', diagnostic_operation=operation,
                                  paths=('/api/page/native/', '/api/v2/'))
        transport._peer_spkis = lambda _: ('fixture-pin', None)
        transport.pin, transport.pin_kind = 'fixture-pin', 'leaf'
        with patch('kiosk.display.delivery_transport.http.client.HTTPSConnection') as connection:
            connection.return_value.getresponse.return_value = response
            with transport.response('/api/page/native/open', body={}):
                pass
            headers = connection.return_value.request.call_args.kwargs['headers']
            self.assertEqual(headers['X-Kiosk-Diagnostic-Operation'], operation)
            with transport.response('/api/v2/client/diagnostics', body={'events': []}):
                pass
            headers = connection.return_value.request.call_args.kwargs['headers']
            self.assertNotIn('X-Kiosk-Diagnostic-Operation', headers)


if __name__ == '__main__':
    unittest.main()
