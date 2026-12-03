"""Synthetic Windows lab observations with no transport or build subprocesses."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, Mock, patch

from tools import development_lab as lab


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.origin = 'https://192.0.2.20:25443'
        self.vm = dict(hostname='VM', user='Operator', services=[
            dict(role='maintenance', origin=self.origin)
        ], webview=dict(origin=self.origin))
        self.snapshot = dict(address='192.0.2.20', hostname='VM', account='vm\\operator',
                             sample_before=1000.0, sample_after=1000.2, utc=1000.1,
                             listeners=[25443], console='vm\\operator', task_user='Operator',
                             task_logon='Interactive', task_origins=[self.origin],
                             profile_owner='vm\\operator', profile_marker=lab.PROFILE_MARKER)

    def evaluate(self, snapshot, probe=None, ticket=None):
        probe = probe or Mock(return_value=(None, 200))
        checks = lab.evaluate({'vms': [self.vm]}, {'VM': snapshot}, True, ticket, probe)
        return {check['check']: check for check in checks}

    def test_reports_independent_failures_without_build_or_network(self):
        cases = [
            (dict(address='192.0.2.21'), 'maintenance_address', 'configured_https_address_stale'),
            (dict(listeners=[]), 'maintenance_listener', 'service_not_listening'),
            (dict(utc=1250), 'utc', 'utc_outside_confirm_time_window'),
            (dict(console=None), 'interactive_console', 'assigned_interactive_session_unavailable'),
            (dict(error='ssh_unreachable'), 'ssh_identity', 'ssh_unreachable'),
            (dict(error='ssh_pin_mismatch_or_missing_alias'), 'ssh_identity', 'ssh_pin_mismatch_or_missing_alias'),
        ]
        with patch.object(lab.subprocess, 'run', side_effect=AssertionError('must not spawn')):
            for overrides, check, reason in cases:
                with self.subTest(reason=reason):
                    snapshot = deepcopy(self.snapshot)
                    snapshot.update(overrides)
                    self.assertEqual(self.evaluate(snapshot)[check]['reason'], reason)

    def test_does_not_connect_to_the_old_https_address(self):
        probe = Mock()
        snapshot = dict(self.snapshot, address='192.0.2.21')
        results = self.evaluate(snapshot, probe)
        self.assertEqual(results['maintenance_https']['status'], 'NOT RUN')
        self.assertEqual(results['webview_address']['reason'], 'webview_address_stale')
        probe.assert_not_called()

    def test_attached_lan_uses_only_the_verified_guests_current_ipv4(self):
        service = self.vm['services'][0]
        service['attached_lan'] = {'leaf_spki_sha256': 'a' * 64}
        probe = Mock(return_value=(None, 200))
        snapshot = dict(self.snapshot, address='192.0.2.21')
        results = self.evaluate(snapshot, probe)
        probe.assert_called_once_with(service, attached_address='192.0.2.21')
        self.assertEqual(results['maintenance_address']['configured_host'], '192.0.2.20')
        self.assertEqual(results['maintenance_https']['tcp_address'], '192.0.2.21')
        self.assertEqual(results['maintenance_https']['status'], 'PASS')

        probe.reset_mock()
        self.evaluate(dict(snapshot, account='wrong'), probe)
        self.evaluate(dict(snapshot, listeners=[]), probe)
        probe.assert_not_called()

    def test_attached_lan_rejects_unpinned_or_arbitrary_routes(self):
        service = self.vm['services'][0]
        for value in (True, {}, {'leaf_spki_sha256': 'bad'},
                      {'leaf_spki_sha256': 'a' * 64, 'address': '192.0.2.22'}):
            with self.subTest(value=value):
                service['attached_lan'] = value
                probe = Mock()
                with self.assertRaises(lab.InputError):
                    self.evaluate(self.snapshot, probe)
                probe.assert_not_called()
        service['attached_lan'] = {'leaf_spki_sha256': 'a' * 64}
        service['origin'] = 'https://kiosk.example:25443'
        with self.assertRaises(lab.InputError):
            self.evaluate(self.snapshot)

    def test_peer_window_allows_request_latency_and_honors_expiry(self):
        with patch.object(lab.time, 'time', return_value=1020):
            passed = self.evaluate(self.snapshot, ticket={'issued': 1010, 'expires': 1040})
            expired = self.evaluate(self.snapshot, ticket={'issued': 1010, 'expires': 1020})
        self.assertEqual(passed['utc']['status'], 'PASS')
        self.assertEqual(expired['utc']['reason'], 'ticket_window_refused')

    def test_unreadable_native_time_cannot_pass_as_confirmed(self):
        self.vm['native_log'] = 'synthetic'
        self.assertEqual(self.evaluate(self.snapshot)['native_time']['reason'],
                         'native_time_observation_unavailable')

    def test_processing_time_is_removed_from_rtt_and_clock_step_is_blocking(self):
        sample = dict(self.snapshot, sample_after=1010.0, utc_at_output=1009.9)
        self.assertEqual(self.evaluate(sample)['utc']['offset_seconds'], [-0.1, 0.1])
        sample['utc_at_output'] = 998.0
        self.assertEqual(self.evaluate(sample)['utc']['reason'], 'utc_changed_during_probe')

    def test_profile_acl_mismatch_is_distinct_from_missing_marker(self):
        sample = dict(self.snapshot, profile_owner='BUILTIN\\Administrators')
        self.assertEqual(self.evaluate(sample)['webview_profile_owner']['reason'],
                         'webview_profile_acl_owner_mismatch')
        self.assertEqual(self.evaluate(dict(sample, profile_marker=None))['webview_profile_owner']['reason'],
                         'webview_profile_unreadable')

    def test_request_waits_for_valid_json_and_checks_freshness(self):
        expected = {'group': 'fixture-group', 'origin': self.origin, 'user': 'fixture-user'}
        doc = dict(device_key='aw==', device_id=hashlib.sha256(b'k').hexdigest(), action='add-device',
                   group_id=expected['group'], origin=self.origin, user_id=expected['user'], issued=1001, expires=1091)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'request.json'
            path.write_text('{"request":', encoding='utf-8')
            with (patch.object(lab, 'utc_reference', return_value=True),
                  patch.object(lab.time, 'time', return_value=1002),
                  patch.object(lab, 'verified', return_value=doc) as proof,
                  patch.object(lab.time, 'sleep', side_effect=lambda _: path.write_text(
                      json.dumps({'request': doc, 'proof': {}}), encoding='utf-8'))):
                result = lab.wait_request({'request': expected}, path, 1000)
            proof.assert_called_once()
        self.assertEqual(result['checks'][0]['status'], 'PASS')


class AttachedLanTlsTests(unittest.TestCase):
    def test_probe_verifies_logical_identity_and_independent_leaf_before_get(self):
        ca = lab.ssl.DER_cert_to_PEM_cert(b'fixture CA')
        pin = 'a' * 64
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'ca.pem'
            path.write_text(ca, encoding='ascii')
            service = dict(role='content', origin='https://192.0.2.20:25443', ca=path,
                           ca_sha256=hashlib.sha256(b'fixture CA').hexdigest(),
                           attached_lan={'leaf_spki_sha256': pin})
            context, client, raw = Mock(), MagicMock(), MagicMock()
            tls = context.wrap_socket.return_value
            tls.getpeercert.return_value = b'fixture leaf'
            client.getresponse.return_value.__enter__.return_value.status = 200
            with (patch.object(lab.ssl, 'SSLContext', return_value=context) as ssl_context,
                  patch.object(lab.http.client, 'HTTPSConnection', return_value=client) as http,
                  patch.object(lab.socket, 'create_connection', return_value=raw) as connect,
                  patch.object(lab, 'leaf_spki_sha256', return_value=pin) as leaf_sha):
                self.assertEqual(lab.probe_https(service, attached_address='192.0.2.21'), (None, 200))
                ssl_context.assert_called_once_with(lab.ssl.PROTOCOL_TLS_CLIENT)
                context.load_verify_locations.assert_called_once_with(cadata=ca)
                connect.assert_called_once_with(('192.0.2.21', 25443), timeout=4)
                context.wrap_socket.assert_called_once_with(raw.__enter__.return_value,
                                                            server_hostname='192.0.2.20')
                http.assert_called_once_with('192.0.2.20', 25443, context=context, timeout=4)
                leaf_sha.assert_called_once_with(lab.ssl.DER_cert_to_PEM_cert(b'fixture leaf'))
                self.assertIs(client.sock, tls)
                client.request.assert_called_once_with('GET', '/api/version')

                client.request.reset_mock()
                service['attached_lan']['leaf_spki_sha256'] = 'b' * 64
                self.assertEqual(lab.probe_https(service, attached_address='192.0.2.21'),
                                 ('attached_lan_leaf_pin_mismatch', None))
                client.request.assert_not_called()

                context.wrap_socket.side_effect = lab.ssl.SSLCertVerificationError('wrong name')
                self.assertEqual(lab.probe_https(service, attached_address='192.0.2.21'),
                                 ('tls_identity_or_validity_refused', None))
                client.request.assert_not_called()


class UtcReferenceTests(unittest.TestCase):
    inventory = {'utc_reference': dict(endpoint='assigned-transport-id', serial='physical-serial')}

    def test_fractional_reference_can_prove_offset_after_an_uncertain_sample(self):
        results = [Mock(returncode=0, stdout=value) for value in
                   ('physical-serial\n1\n', '101.007000000\n', '101.999000000\n')]
        with (patch.object(lab, 'run', side_effect=results) as run,
              patch.object(lab.time, 'time_ns', side_effect=[100_000_000_000, 100_070_000_000,
                                                             101_000_000_000, 101_060_000_000])):
            self.assertTrue(lab.utc_reference(self.inventory))
        self.assertEqual(run.call_args.args[0],
                         ['adb', '-s', 'assigned-transport-id', 'shell', 'date', '+%s.%N'])

    def test_never_accepts_an_offset_within_latency_of_exceeding_limit(self):
        results = [Mock(returncode=0, stdout='physical-serial\n1\n'),
                   *[Mock(returncode=0, stdout='101.001\n')] * 5]
        with (patch.object(lab, 'run', side_effect=results) as run,
              patch.object(lab.time, 'time_ns', side_effect=[100_000_000_000, 100_070_000_000] * 5)):
            self.assertFalse(lab.utc_reference(self.inventory))
        self.assertEqual(run.call_count, 6)

    def test_wrong_device_manual_time_and_integer_only_output_fail_closed(self):
        for identity in ('different-serial\n1\n', 'physical-serial\n0\n', 'physical-serial\n1\n'):
            results = [Mock(returncode=0, stdout=identity), Mock(returncode=0, stdout='100\n')]
            with (self.subTest(identity=identity), patch.object(lab, 'run', side_effect=results) as run):
                self.assertFalse(lab.utc_reference(self.inventory))
                self.assertEqual(run.call_count, 2 if identity == 'physical-serial\n1\n' else 1)


if __name__ == '__main__':
    unittest.main()
