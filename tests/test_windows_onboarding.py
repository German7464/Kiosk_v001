"""Windows first-trust target, including bounded transcript and retained identity."""
from contextlib import contextmanager
import base64
from pathlib import Path
import queue
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from kiosk.delivery.protocol import PROFILE, decode, encode, sha
from kiosk.display import onboarding
from kiosk.display.delivery_authority import PrivateState
from kiosk.display.delivery_client import Client
from kiosk.display.delivery_transport import TransportError
from kiosk.publication.exporter import PackageError


FIXTURE = Path(__file__).parent / 'fixtures/device-delivery-v1-public.json'


def bundle(now):
    anchor = decode(FIXTURE.read_bytes())['bootstrap']
    anchor.update(issued_at=now - 20, expires_at=now + 180)
    group = anchor['group_id']
    return {
        'version': 1, 'id': 'a' * 32, 'device_id': 'b' * 32, 'group': group, 'expires': now + 120,
        'bootstrap': anchor, 'maintenance_origin': 'https://maintenance.example:8443',
        'maintenance_ca': anchor['tls_ca_pem'],
        'publisher_root': {'root_spki': anchor['group_spki_base64'], 'root_sha256': anchor['group_key_id'],
                           'origin': anchor['origin'], 'group_id': group},
        'ticket': 'e' * 64, 'modes': ['kiosk', 'tv'], 'login': {'name': 'Staff', 'ticket': 'f' * 64},
    }


class OnboardingProtocolTests(unittest.TestCase):
    def setUp(self):
        self.now = int(time.time())
        self.bundle = bundle(self.now)
        self.address = self.bundle['bootstrap']['origin']

    def test_bundle_requires_exact_site_target_roles_and_freshness(self):
        def validated(value):
            return onboarding.validate_bundle(encode(value), address=self.address, request_id='a' * 32,
                                              device_id='b' * 32, expected_group=self.bundle['group'],
                                              deadline=self.now + 150)
        self.assertEqual(validated(self.bundle), self.bundle)
        other_group = 'another-group'
        with self.assertRaises(PackageError):
            validated(dict(self.bundle, group=other_group,
                           bootstrap=dict(self.bundle['bootstrap'], group_id=other_group),
                           publisher_root=dict(self.bundle['publisher_root'], group_id=other_group)))
        for changes in (
                {'expires': self.now - 1}, {'id': '3' * 32}, {'device_id': '8' * 32},
                {'bootstrap': dict(self.bundle['bootstrap'], origin='https://other.example:8443')},
                {'publisher_root': dict(self.bundle['publisher_root'], root_sha256='0' * 64)},
                {'modes': ['kiosk', 'kiosk']}, {'modes': ['other']},
                {'modes': [], 'login': None}, {'login': {'name': 'Name\nUnsafe', 'ticket': '0' * 64}}):
            with self.subTest(fields=sorted(changes)):
                with self.assertRaises((ValueError, KeyError)):
                    validated(dict(self.bundle, **changes))

    def test_target_consumes_one_transcript_and_checks_tls_before_accepting(self):
        label, locator, password = 'Windows Lab', '07', 'K7XM'
        context = sha('\n'.join(('kiosk-onboarding-v2', 'a' * 32, 'b' * 32, locator, label,
                                self.bundle['group'])).encode('utf-8'))
        target, approver = 'target:' + context, 'approver:' + context
        key = HKDF(algorithm=hashes.SHA256(), length=32, salt=bytes.fromhex(context),
                   info=b'kiosk-onboarding-v1').derive(b'\x01')
        nonce = b'1' * 12
        ciphertext = AESGCM(key).encrypt(nonce, encode(self.bundle), context.encode('ascii'))
        sender = Mock()
        sender.process.wait.return_value = 0
        sender.read.side_effect = [target + ',1,2,3,4,5,6', target + ',1,2,3', target + ',-1', 'AQ==']
        relay = Mock(spki='d' * 64)
        relay.post.side_effect = [
            {'version': 2, 'state': 'reserved', 'locator': locator, 'group': self.bundle['group'],
             'expires': self.now + 120, 'interval': 3},
            {'version': 2, 'state': 'pending', 'expires': self.now + 120, 'interval': 3},
            {'version': 1, 'state': 'exchange', 'attempt': 'c' * 32,
             'round1': approver + ',1,2,3,4,5,6', 'round2': approver + ',1,2,3'},
            {'version': 1, 'round3': approver + ',1', 'nonce': base64.b64encode(nonce).decode('ascii'),
             'bundle': base64.b64encode(ciphertext).decode('ascii')},
        ]

        @contextmanager
        def peer(path, peer_context, peer_password, cancelled):
            self.assertEqual(relay.post.call_count, 1)
            self.assertEqual((peer_context, peer_password), (context, password))
            yield sender

        stop = Mock()
        stop.wait.return_value = stop.is_set.return_value = False
        show = Mock()
        with patch.object(onboarding, 'Relay', return_value=relay), patch.object(onboarding, 'Peer', peer), \
                patch.object(onboarding.secrets, 'token_hex', side_effect=('a' * 32, 'b' * 32)), \
                patch.object(onboarding.secrets, 'choice', side_effect=password) as choice, \
                patch.object(onboarding, '_strict_origin', return_value=self.now) as strict:
            self.assertEqual(onboarding.join(self.address, label, Path('peer.exe'), stop, show),
                             (self.bundle, self.now))
        strict.assert_called_once_with(self.address, self.bundle['bootstrap'], relay.spki)
        show.assert_called_once_with(locator + password, 'a' * 32)
        self.assertEqual([call.args[0] for call in relay.post.call_args_list],
                         [onboarding.START, onboarding.ARM, onboarding.POLL, onboarding.EXCHANGE])
        self.assertEqual(relay.post.call_args_list[0].args[1],
                         {'version': 2, 'id': 'a' * 32, 'device_id': 'b' * 32, 'label': label})
        self.assertEqual(relay.post.call_args_list[1].args[1], {'id': 'a' * 32, 'round1': target + ',1,2,3,4,5,6'})
        self.assertEqual(choice.call_count, 4)
        self.assertEqual(len(set(onboarding.CODE_ALPHABET)), 32)
        self.assertNotIn(password, repr(relay.post.call_args_list))
        self.assertEqual([call.args[0] for call in sender.write.call_args_list],
                         [approver + ',1,2,3,4,5,6', approver + ',1,2,3', approver + ',1'])

    def test_failed_proof_ends_request_instead_of_polling_another_attempt(self):
        stop = Mock()
        stop.wait.return_value = stop.is_set.return_value = False
        with patch.object(onboarding, 'Relay') as relay, patch.object(onboarding, 'Peer') as peer, \
                patch.object(onboarding.secrets, 'token_hex', side_effect=('a' * 32, 'b' * 32)):
            target = peer.return_value.__enter__.return_value
            target.read.return_value = 'unused'
            relay.return_value.post.side_effect = [
                {'version': 2, 'state': 'reserved', 'locator': '07', 'group': self.bundle['group'],
                 'expires': self.now + 120, 'interval': 3},
                {'version': 2, 'state': 'pending', 'expires': self.now + 120, 'interval': 3},
                PackageError('onboarding_code_refused'),
            ]
            with self.assertRaisesRegex(PackageError, '^onboarding_code_refused$'):
                onboarding.join(self.address, 'Windows', Path('peer.exe'), stop, Mock())
            self.assertEqual(relay.return_value.post.call_count, 3)

    def test_qr_is_versioned_plain_text_and_binds_the_full_id(self):
        identity, code = 'a' * 32, '07K7XM'
        self.assertEqual(onboarding.join_qr_text(code, identity), 'KIOSK JOIN 2\n' + identity + '\n' + code)
        for invalid in ('7K7XM', '07O1IL', '07 K7XM', '07K7XM\n'):
            with self.subTest(invalid=invalid), self.assertRaises(PackageError):
                onboarding.join_qr_text(invalid, identity)
        with self.assertRaises(PackageError):
            onboarding.join_qr_text(code, 'short-id')

    def test_setup_view_preserves_leading_zero_and_excludes_pairing_data_from_diagnostics(self):
        from kiosk.display.connect_ui import Window

        view = Window.__new__(Window)
        view.connection = Mock(busy=True, events=queue.Queue())
        view.root = Mock()
        view.code, view.status, view.show_join_qr = Mock(), Mock(), Mock()
        view._finish_maintenance_access = Mock()
        view.admin_session = view.maintenance_session = view.after_join = None
        view.updating = view.saved = view.restart_join = view.closing = False
        view.editables = view.join_actions = []
        view.join_buttons = view.facts = {}
        for button in ('mode_box', 'time_button', 'join_button', 'recover_button', 'cancel_button'):
            setattr(view, button, Mock())
        identity, code = 'a' * 32, '07K7XM'
        with tempfile.TemporaryDirectory() as temporary:
            view.events = Path(temporary) / 'connect-events.jsonl'
            view.connection.events.put({'state': 'onboarding_wait', 'code': code, 'join_request_id': identity})
            view.tick()
            view.code.set.assert_called_once_with('07 K7XM')
            view.show_join_qr.assert_called_once_with(code, identity)
            self.assertEqual(decode(view.events.read_bytes()), {'state': 'onboarding_wait'})

    def test_slot_capacity_error_survives_transport_and_connect_worker(self):
        from kiosk.display.connect import error_status

        relay = onboarding.Relay(self.address)
        response = Mock(status=429)
        response.getheader.side_effect = lambda name, default: {
            'Content-Type': 'application/json', 'Content-Encoding': 'identity'}.get(name, default)
        request = {'version': 2, 'id': 'a' * 32, 'device_id': 'b' * 32, 'label': 'Windows Lab'}
        connection = Mock()
        connection.getresponse.return_value.__enter__ = Mock(return_value=response)
        connection.getresponse.return_value.__exit__ = Mock(return_value=False)
        with patch.object(onboarding.http.client, 'HTTPSConnection', return_value=connection), \
                patch.object(onboarding, '_leaf_hostname'), patch.object(onboarding, 'certificate_spki',
                                                                         return_value=b'public'):
            connection.sock.getpeercert.return_value = b'public leaf'
            for failure in ('onboarding_slots_full', 'request_limit'):
                response.read.return_value = encode({'version': 1, 'error': failure})
                with self.assertRaises(PackageError) as error:
                    relay.post(onboarding.START, request)
                expected = failure if failure == 'onboarding_slots_full' else 'onboarding_refused'
                self.assertEqual(error_status(error.exception), expected)


class WindowsOnboardingPersistenceTests(unittest.TestCase):
    def test_lost_finish_recovers_same_native_bearer_and_clears_the_protected_finish(self):
        with tempfile.TemporaryDirectory() as temporary:
            client = Client.__new__(Client)
            folder = Path(temporary)
            client.native = PrivateState(folder)
            client.connect = Mock()
            now = int(time.time())
            approved = bundle(now)
            credential = {'version': 1, 'state': 'approved', 'device_id': approved['device_id'],
                          'profile': PROFILE, 'credential_id': '1' * 32, 'expires_at': now + 500,
                          'scopes': ['read_assignment', 'submit_receipt']}

            def server(path, **request):
                durable = PrivateState(folder).data
                self.assertEqual(durable['binding']['device_id'], approved['device_id'])
                self.assertEqual(durable['site_profile']['maintenance_origin'], approved['maintenance_origin'])
                if path == onboarding.FINISH:
                    self.assertFalse(request['authenticated'])
                    published = request['body']['secret_verifier']
                    self.assertEqual(published, sha(bytes.fromhex(durable['secret'])))
                    self.assertNotIn(durable['secret'], repr(request))
                    self.assertEqual(durable['onboarding_pending']['finish'], request['body'])
                    self.assertNotIn(approved['ticket'].encode('ascii'), (folder / 'native.dpapi').read_bytes())
                    raise TransportError('network_unavailable')
                self.assertEqual(path, onboarding.STATUS)
                self.assertFalse(request)
                return credential

            client.connect.return_value.json.side_effect = server
            self.assertEqual(client.finish_onboarding(approved, now, 'login'), ('login', 'f' * 64))
            latest = PrivateState(folder).data
            self.assertEqual(latest['credential'], credential)
            self.assertNotIn('onboarding_pending', latest)
            self.assertNotIn('f' * 64, repr(latest))
            with self.assertRaisesRegex(PackageError, 'onboarding_refused'):
                client.finish_onboarding(approved, now, 'kiosk')

    def test_strict_absence_replays_only_identical_finish_then_accepts(self):
        with tempfile.TemporaryDirectory() as temporary:
            client = Client.__new__(Client)
            client.native = PrivateState(Path(temporary))
            client.connect = Mock()
            now = int(time.time())
            approved = bundle(now)
            credential = {'version': 1, 'state': 'approved', 'device_id': approved['device_id'],
                          'profile': PROFILE, 'credential_id': '1' * 32, 'expires_at': now + 500,
                          'scopes': ['read_assignment', 'submit_receipt']}
            calls = client.connect.return_value.json
            calls.side_effect = (TransportError('network_unavailable'),
                                 TransportError('invalid_credential', 401), credential)
            self.assertEqual(client.finish_onboarding(approved, now, 'kiosk'), ('kiosk', None))
            self.assertEqual([call.args[0] for call in calls.call_args_list],
                             [onboarding.FINISH, onboarding.STATUS, onboarding.FINISH])
            self.assertEqual(calls.call_args_list[0], calls.call_args_list[2])
            self.assertEqual(client.native.data['ui_mode'], 'kiosk')
            self.assertNotIn('onboarding_pending', client.native.data)

    def test_only_confirmed_absence_clears_an_expired_empty_setup(self):
        with tempfile.TemporaryDirectory() as temporary:
            client = Client.__new__(Client)
            client.native = PrivateState(Path(temporary))
            client.connect = Mock()
            client.active_publication = Mock(return_value=None)
            now = int(time.time())
            approved = bundle(now)
            calls = client.connect.return_value.json
            calls.side_effect = TransportError('server_refused', 403)
            with self.assertRaises(TransportError):
                client.finish_onboarding(approved, now, 'tv')
            client.native.data['onboarding_pending']['expires'] = now - 1
            with self.assertRaisesRegex(PackageError, 'onboarding_status_pending'):
                client.discard_expired_onboarding()
            calls.side_effect = TransportError('invalid_credential', 401)
            client.active_publication.return_value = object()
            with self.assertRaisesRegex(PackageError, 'onboarding_refused'):
                client.discard_expired_onboarding()
            client.active_publication.return_value = None
            client.discard_expired_onboarding()
            self.assertEqual(PrivateState(Path(temporary)).data, {})

    def test_strict_preflight_sets_leaf_pin_and_fresh_date(self):
        from email.utils import formatdate
        transport = Mock()
        response = Mock(status=401)
        now = int(time.time())
        response.getheader.return_value = formatdate(now, usegmt=True)
        @contextmanager
        def respond(*args, **kwargs):
            yield response
        transport.response.side_effect = respond
        anchor = bundle(now)['bootstrap']
        with patch.object(onboarding, 'Transport', return_value=transport):
            self.assertEqual(onboarding._strict_origin(anchor['origin'], anchor, 'd' * 64), now)
        self.assertEqual(transport.pin, 'd' * 64)
        self.assertEqual(transport.pin_kind, 'leaf')
        transport.response.assert_called_once_with(onboarding.STATUS, authenticated=False)
