"""Synthetic Windows lab observations with no transport or build subprocesses."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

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


if __name__ == '__main__':
    unittest.main()
