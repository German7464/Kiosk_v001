"""Affected native trust/capture/outbox boundaries; not VM renderer acceptance."""
from contextlib import contextmanager
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import secrets
import tempfile
import time
import unittest
from unittest.mock import call, patch, Mock

from kiosk.delivery.protocol import DeliveryError, PROFILE, encode, sha
from kiosk.delivery.publication import publish
from kiosk.delivery.state import DeliveryState
from kiosk.display.delivery_authority import PrivateState, bootstrap, origin
from kiosk.display.delivery_capture import Capture, validate_metadata, verify_captured
from kiosk.display.delivery_client import Client
from kiosk.display.delivery_transport import Transport, TransportError
from kiosk.display.native_crypto import b64, protect, verify_signature, certificate_spki
from kiosk.publication.exporter import PackageError
from kiosk.publication.store import PublicationStore
from tests import test_publication_export as fixtures

PUBLIC = Path(__file__).parent / 'fixtures/device-delivery-v1-public.json'


class NativeAuthorityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.public = json.loads(PUBLIC.read_text())
        self.anchor = self.public['bootstrap']
        self.now = self.anchor['issued_at'] + 60
        self.clock = patch('kiosk.display.delivery_authority.time.time', return_value=self.now)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.state = PrivateState(self.root)
        self.state.data['bootstrap'] = self.anchor
        self.state.confirm_time(self.now)
        import base64
        payload = json.loads(base64.b64decode(self.public['trust']['payload_base64']))
        self.pin = payload['servers'][0]['tls_spki_sha256']

    def test_real_cng_signature_dpapi_restart_and_secrets_not_plaintext(self):
        self.state.data['secret'] = 'a' * 64
        self.state.verify_trust(self.public['trust'], self.pin)
        persisted = PrivateState(self.root)
        self.assertEqual(persisted.data, self.state.data)
        self.assertNotIn(b'a' * 64, (self.root / 'native.dpapi').read_bytes())

    def test_lan_hint_survives_restart_but_requires_current_group_trust(self):
        device_id = 'route-device'
        credential = {'version': 1, 'state': 'approved', 'device_id': device_id, 'profile': PROFILE,
                      'credential_id': 'route-credential', 'expires_at': self.now + 172800,
                      'scopes': ['read_assignment', 'submit_receipt']}
        binding = {'device_id': device_id, 'request_id': 'route-request'}
        self.state.data.update(binding=binding, credential=credential, secret='b' * 64)
        self.state.verify_trust(self.public['trust'], self.pin)
        saved_origin = self.anchor['origin']
        address = '192.168.10.32'
        direct = Mock(host=origin(saved_origin)[0], pin=self.pin, secret='b' * 64)
        direct.json.side_effect = TransportError('network_unavailable')
        route = Mock(observed_pin=self.pin, observed_issuer_pin=None)

        def client_from_disk():
            client = Client.__new__(Client)
            client.native = PrivateState(self.root)
            client.route_address = None
            client.next_lan_search = 0
            client.connect = Mock(side_effect=lambda **kw: route if kw.get('route') == address else direct)
            return client

        route.json.side_effect = [self.public['trust'], credential]
        first = client_from_disk()
        with patch('kiosk.display.delivery_client.search_lan', return_value=[address]) as search:
            self.assertIs(first._online_authority(), route)
        search.assert_called_once()
        self.assertEqual(first.route_address, address)
        first_binding = PrivateState(self.root).data['binding']
        self.assertEqual(first_binding, binding)
        self.assertNotIn(address.encode(), (self.root / 'native.dpapi').read_bytes())

        fresh = client_from_disk()
        self.assertIsNone(fresh.route_address)
        self.assertEqual(fresh.native.data['bootstrap']['origin'], saved_origin)
        self.assertEqual(fresh._saved_lan_route(), address)
        route.json.reset_mock(side_effect=True)
        route.json.side_effect = [self.public['trust'], credential]
        with patch('kiosk.display.delivery_client.search_lan') as search:
            self.assertIs(fresh._online_authority(), route)
        search.assert_not_called()
        self.assertEqual(route.json.call_args_list, [call('/api/v2/group/trust'), call('/api/v2/client/status')])

        route.json.reset_mock(side_effect=True)
        route.json.side_effect = [{**self.public['trust'], 'key_id': '0' * 64}]
        wrong = client_from_disk()
        with patch('kiosk.display.delivery_client.search_lan', return_value=[address]):
            with self.assertRaisesRegex(PackageError, 'network_unavailable'):
                wrong._online_authority()
        self.assertIsNone(wrong.route_address)
        route.json.assert_called_once_with('/api/v2/group/trust')
        self.assertIsNone(wrong.recovery())
        wrong.native.data['binding'] = {**binding, 'request_id': 'another-registration'}
        self.assertIsNone(wrong._saved_lan_route())

    def test_unknown_key_signature_payload_and_group_server_origin_tls_binding(self):
        for field, value in [('key_id', '0' * 64), ('signature_base64', 'A' * 512), ('payload_base64', 'e30=')]:
            envelope = deepcopy(self.public['trust'])
            envelope[field] = value
            with self.subTest(field=field), self.assertRaises(PackageError):
                self.state.verify_trust(envelope, self.pin)
        for field in ('group_id', 'server_id', 'origin'):
            original = self.state.data['bootstrap'][field]
            self.state.data['bootstrap'][field] = 'different' if field != 'origin' else 'https://localhost:19443'
            with self.subTest(field=field), self.assertRaises(PackageError):
                self.state.verify_trust(self.public['trust'], self.pin)
            self.state.data['bootstrap'][field] = original
        with self.assertRaisesRegex(PackageError, 'server_refused'):
            self.state.verify_trust(self.public['trust'], '0' * 64)

    def test_trust_rollback_and_equal_generation_payload_conflict(self):
        self.state.verify_trust(self.public['trust'], self.pin)
        self.state.verify_trust(self.public['trust'], self.pin)
        self.state.data['trust']['generation'] = 2
        with self.assertRaisesRegex(PackageError, 'rollback'):
            self.state.verify_trust(self.public['trust'], self.pin)
        self.state.data['trust']['generation'] = 1
        self.state.data['trust']['payload_sha256'] = '0' * 64
        with self.assertRaisesRegex(PackageError, 'conflict'):
            self.state.verify_trust(self.public['trust'], self.pin)

    def test_clock_reboot_backward_expiry_and_explicit_confirmation(self):
        self.state.verify_trust(self.public['trust'], self.pin)
        original = deepcopy(self.state.data['clock'])
        self.state.data['clock']['boot'] = 'different'
        with self.assertRaisesRegex(PackageError, 'confirmation_required'):
            self.state.now()
        self.state.confirm_time(self.now)
        with patch('kiosk.display.delivery_authority.time.time', return_value=self.now - 301):
            with self.assertRaisesRegex(PackageError, 'uncertain_time'):
                self.state.now()
        with patch('kiosk.display.delivery_authority.time.time', return_value=self.now + 8 * 86400):
            with self.assertRaisesRegex(PackageError, 'time_refused'):
                self.state.verify_trust(self.public['trust'], self.pin)
        self.assertEqual(original['boot'], self.state.data['clock']['boot'])

    def test_five_minute_wall_clock_lag_preserves_the_trusted_time_floor(self):
        clock = self.state.data['clock']
        self.state.data['highest_time'] = self.now + 90
        with patch('kiosk.display.delivery_authority.boot_clock',
                   return_value=(clock['boot'], clock['tick'] + 120_000)), patch(
                       'kiosk.display.delivery_authority.time.time', return_value=self.now - 180) as wall:
            self.assertEqual(self.state.now(), self.now + 120)
            wall.return_value -= 1
            with self.assertRaisesRegex(PackageError, 'uncertain_time'):
                self.state.now()

            wall.return_value = self.now
            self.state.data['highest_time'] = self.now + 121
            with self.assertRaisesRegex(PackageError, 'uncertain_time'):
                self.state.now()

    def test_lagging_wall_clock_cannot_extend_signed_trust(self):
        import base64
        trust = self.public['trust']
        expiry = json.loads(base64.b64decode(trust['payload_base64']))['expires_at']
        clock = self.state.data['clock']
        with patch('kiosk.display.delivery_authority.boot_clock',
                   return_value=(clock['boot'], clock['tick'] + (expiry - self.now) * 1000)), patch(
                       'kiosk.display.delivery_authority.time.time', return_value=expiry - 120):
            with self.assertRaisesRegex(PackageError, 'time_refused'):
                self.state.verify_trust(trust, self.pin)

    def test_bootstrap_bounds_key_digest_expiry_and_origin(self):
        self.assertEqual(bootstrap(self.anchor, self.now), self.anchor)
        with self.assertRaisesRegex(PackageError, 'expired'):
            bootstrap(self.anchor, self.anchor['expires_at'])
        for value in ('http://localhost:8443', 'https://localhost', 'https://user@localhost:8443',
                      'https://localhost:8443/', 'https://localhost:8443?x=1', 'https://localhost:8443#x'):
            with self.subTest(value=value), self.assertRaises(PackageError):
                origin(value)
        bad = deepcopy(self.anchor)
        bad['group_key_id'] = '0' * 64
        with self.assertRaisesRegex(PackageError, 'key_mismatch'):
            bootstrap(bad, self.now)

    def test_offline_association_exact_facts_without_new_authority(self):
        self.state.data.update(binding={'device_id': 'device', 'request_id': 'request', 'profile': PROFILE},
                               credential={'expires_at': self.now + 30})
        self.state.verify_trust(self.public['trust'], self.pin)
        metadata = {'package_id': 'c' * 64}
        assignment = {'version': 1, 'group_id': self.anchor['group_id'], 'device_id': 'device', 'profile': PROFILE,
                      'generation': 1, 'metadata_sha256': sha(encode(metadata)), 'publication': metadata}
        self.state.accept(assignment)
        self.state.data.update(revoked=True, clock={'boot': 'wrong'})
        self.assertEqual(self.state.accepted('c' * 64)['generation'], 1)
        with self.assertRaises(PackageError):
            self.state.accept(assignment)
        self.state.data['binding']['request_id'] = 'another'
        with self.assertRaisesRegex(PackageError, 'association_refused'):
            self.state.accepted('c' * 64)

    def test_assignment_durable_rollback_conflict_and_binding(self):
        self.state.data['binding'] = {'device_id': 'device', 'profile': PROFILE}
        value = {'version': 1, 'group_id': self.anchor['group_id'], 'device_id': 'device', 'profile': PROFILE,
                 'generation': 2, 'metadata_sha256': sha(encode({})), 'publication': {}}
        self.state.validate_assignment(value)
        self.state = PrivateState(self.root)
        for changed in ({'generation': 1}, {'device_id': 'other'}, {'metadata_sha256': '0' * 64},
                        {'publication': {'changed': True}, 'metadata_sha256': sha(encode({'changed': True}))}):
            with self.subTest(changed=changed), self.assertRaises(PackageError):
                self.state.validate_assignment({**value, **changed})

    def test_published_display_profile_negotiation_persistence_and_conflict(self):
        self.state.data['binding'] = {'device_id': 'device', 'profile': PROFILE}
        self.state.verify_trust(self.public['trust'], self.pin)
        self.state.data['credential'] = {'expires_at': self.now + 300}
        publication = {'package_id': 'c' * 64}
        legacy = {'version': 1, 'group_id': self.anchor['group_id'], 'device_id': 'device', 'profile': PROFILE,
                  'generation': 1, 'metadata_sha256': sha(encode(publication)), 'publication': publication}
        self.state.validate_assignment(legacy)
        default = {'version': 1, 'profile_id': 'events-default', 'revision': 1, 'mode': 'local'}
        self.state.validate_assignment({**legacy, 'version': 2, 'display': default})
        value = {**legacy, 'version': 2, 'generation': 2,
                 'display': {'version': 1, 'profile_id': 'shared', 'revision': 1, 'mode': 'kiosk'}}
        self.state.accept(value)
        reopened = PrivateState(self.root)
        self.assertEqual(reopened.accepted('c' * 64)['display'], value['display'])
        with self.assertRaisesRegex(PackageError, 'rollback_or_conflict'):
            reopened.validate_assignment({**value, 'display': {**value['display'], 'mode': 'tv'}})
        with self.assertRaisesRegex(PackageError, 'unsupported_display_profile'):
            reopened.validate_assignment({**value, 'generation': 3, 'display': {**value['display'], 'mode': 'touch'}})
        self.assertEqual(PrivateState(self.root).accepted('c' * 64)['display'], value['display'])


class Response(BytesIO):
    def __init__(self, payload, status=200, headers=None, interrupt=False):
        super().__init__(payload)
        self.status, self.headers, self.interrupt = status, headers or {}, interrupt

    def getheader(self, name, default=None):
        return self.headers.get(name, default)

    def read(self, size=-1):
        if self.interrupt and self.tell() >= 65536:
            raise TransportError('controlled_interruption')
        return super().read(size)


class ArtifactTransport:
    def __init__(self, root):
        self.root, self.requests = root, []
        self.interrupt, self.change_headers, self.full_after_range, self.fail_status = False, {}, False, 0

    @contextmanager
    def response(self, path, headers=None, *, authenticated=True):
        self.requests.append((path, headers))
        relative = path.split('/', 5)[5]
        payload = (self.root / relative).read_bytes()
        offset = int(headers.get('Range', 'bytes=0-')[6:-1])
        status = 206 if offset else 200
        if self.full_after_range:
            status, offset = 200, 0
        if self.fail_status:
            status = self.fail_status
        response_headers = {'ETag': '"' + sha(payload) + '"', 'Accept-Ranges': 'bytes',
                            'Content-Length': str(len(payload) - offset), 'Content-Type': 'application/octet-stream'}
        if status == 206:
            response_headers['Content-Range'] = f'bytes {offset}-{len(payload)-1}/{len(payload)}'
        response_headers.update(self.change_headers)
        yield Response(payload[offset:], status, response_headers, self.interrupt)


class NativeCaptureTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.ExportTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.export()
        self.root = self.fixture.root
        state = DeliveryState(self.root / 'delivery')
        self.metadata = publish(state, self.fixture.destination)
        self.source = state.root / 'publications' / self.metadata['package_id']
        self.assignment = {'version': 1, 'group_id': 'group', 'device_id': 'device', 'profile': PROFILE,
                           'generation': 1, 'metadata_sha256': sha(encode(self.metadata)), 'publication': self.metadata}
        self.capture_root = self.root / 'capture'
        self.capture_root.mkdir()
        self.capture = Capture(self.capture_root)
        self.transport = ArtifactTransport(self.source)

    def test_complete_capture_verification_and_unchanged_no_download(self):
        package = self.capture.fetch(self.assignment, self.transport)
        count = len(self.transport.requests)
        self.assertTrue((package / 'manifest.json').exists())
        self.capture.fetch(self.assignment, self.transport)
        self.assertEqual(len(self.transport.requests), count)

    def test_verified_reuse_never_changes_original_bytes(self):
        self.capture.reuse_roots = (self.source,)
        before = {p: p.read_bytes() for p in self.source.rglob('*') if p.is_file()}
        self.capture.fetch(self.assignment, self.transport)
        self.assertEqual(self.transport.requests, [])
        self.assertGreater(self.capture.stats['reused_bytes'], 0)
        self.assertTrue(all(p.read_bytes() == data for p, data in before.items()))

    def test_measured_image_time_refuses_without_claiming_decoder_cancellation(self):
        with patch('kiosk.display.delivery_capture.time.monotonic', side_effect=[0, 0, 6]):
            with self.assertRaisesRegex(PackageError, 'image_elapsed_budget'):
                verify_captured(self.source, self.metadata)

    def _large(self):
        # Transport boundary only; final package admission must reject the arbitrary added file.
        payload = secrets.token_bytes(200000)
        path = self.source / 'package/large.bin'
        path.write_bytes(payload)
        entry = {'path': 'large.bin', 'size': len(payload), 'sha256': sha(payload)}
        return payload, entry

    def test_interrupted_durable_prefix_fresh_capture_resume_and_hash(self):
        payload, entry = self._large()
        target = self.capture_root / 'large.bin'
        journal = {'offsets': {}}
        jp = self.capture_root / 'prefix.json'
        self.transport.interrupt = True
        with self.assertRaises(TransportError):
            self.capture._download(target, 'package/large.bin', entry, self.metadata['package_id'], self.transport, journal, jp)
        self.assertEqual(target.stat().st_size, 65536)
        self.assertEqual(json.loads(jp.read_text())['offsets']['package/large.bin'], 65536)
        fresh = Capture(self.capture_root)
        self.transport.interrupt = False
        fresh._download(target, 'package/large.bin', entry, self.metadata['package_id'], self.transport, json.loads(jp.read_text()), jp)
        self.assertEqual(target.read_bytes(), payload)
        self.assertEqual(fresh.stats['resumed_offsets'], [65536])

    def test_200_after_range_replaces_prefix_and_crash_length_reconciles(self):
        payload, entry = self._large()
        target = self.capture_root / 'large.bin'
        target.write_bytes(payload[:70000])
        journal = {'offsets': {'package/large.bin': 65536}}
        self.transport.full_after_range = True
        self.capture._download(target, 'package/large.bin', entry, self.metadata['package_id'], self.transport, journal, self.capture_root/'prefix.json')
        self.assertEqual(target.read_bytes(), payload)
        self.assertEqual(self.capture.stats['restarts'], ['full_200_after_range'])

    def test_bad_validator_range_length_and_416_are_bounded(self):
        payload, entry = self._large()
        for headers in ({'ETag': '"wrong"'}, {'Content-Range': 'bytes 0-0/1'}, {'Content-Length': '1'}):
            target = self.capture_root / 'large.bin'
            target.write_bytes(payload[:65536])
            self.transport.change_headers = headers
            with self.subTest(headers=headers), self.assertRaises(PackageError):
                self.capture._download(target, 'package/large.bin', entry, self.metadata['package_id'], self.transport,
                                       {'offsets': {'package/large.bin': 65536}}, self.capture_root/'prefix.json')
        self.transport.change_headers, self.transport.fail_status = {}, 416
        self.transport.requests.clear()
        with self.assertRaises(TransportError):
            self.capture._download(target, 'package/large.bin', entry, self.metadata['package_id'], self.transport,
                                   {'offsets': {'package/large.bin': 65536}}, self.capture_root/'prefix.json')
        self.assertEqual(len(self.transport.requests), 1)

    def test_budget_disk_reserve_and_full_hash_failure_preserve_old_store(self):
        item = deepcopy(self.metadata)
        item['package']['files'] = [{'path': f'file-{i}', 'size': 64*1024*1024, 'sha256': 'a'*64} for i in range(4)]
        with self.assertRaisesRegex(PackageError, 'capture_limit'):
            validate_metadata(item)
        with patch('kiosk.display.delivery_capture.shutil.disk_usage', return_value=Mock(free=0)):
            with self.assertRaisesRegex(PackageError, 'disk_full'):
                self.capture.fetch(self.assignment, self.transport)
        payload, entry = self._large()
        target = self.capture_root/'hash.bin'
        wrong = {**entry, 'sha256': 'a'*64}
        # The server falsely echoes the claimed validator but sends different bytes.
        self.transport.change_headers = {'ETag': '"' + wrong['sha256'] + '"'}
        with self.assertRaisesRegex(PackageError, 'hash_refused'):
            self.capture._download(target, 'package/large.bin', wrong, self.metadata['package_id'], self.transport,
                                   {'offsets': {}}, self.capture_root/'prefix.json')
        self.assertEqual(self.capture.stats['restarts'], ['hash_mismatch', 'hash_mismatch'])
        self.assertEqual(target.stat().st_size, 0)

    def test_assignment_change_full_resync_and_unowned_capture(self):
        self.capture.fetch(self.assignment, self.transport)
        self.transport.requests.clear()
        changed = {**self.assignment, 'generation': 2}
        self.capture.fetch(changed, self.transport)
        self.assertGreater(len(self.transport.requests), 0)
        self.transport.requests.clear()
        self.capture.fetch(changed, self.transport, full_resync=True)
        self.assertGreater(len(self.transport.requests), 0)
        (self.capture_root / 'owner.json').write_text('{}')
        with self.assertRaisesRegex(PackageError, 'unowned_capture'):
            self.capture.reset()

    def test_incompatible_and_alias_inventory_refused_before_network(self):
        variants = []
        for key, value in [('resource_profile', 'other'), ('limits', {}), ('renderer', {}), ('package_id', 'bad')]:
            item = deepcopy(self.metadata)
            item[key] = value
            variants.append(item)
        item = deepcopy(self.metadata)
        item['package']['files'].append(dict(item['package']['files'][0]))
        variants.append(item)
        for item in variants:
            with self.subTest(item=item.get('resource_profile')), self.assertRaises((PackageError, DeliveryError)):
                self.capture.fetch({**self.assignment, 'publication': item}, self.transport)
        self.assertEqual(self.transport.requests, [])

    def test_missing_corrupt_file_and_activation_failure_preserve_active(self):
        store = PublicationStore(self.root/'store')
        store.install(self.fixture.destination)
        before = (store.root/'active.json').read_bytes()
        self.transport.fail_status = 409
        with self.assertRaises(TransportError):
            self.capture.fetch(self.assignment, self.transport)
        self.assertEqual((store.root/'active.json').read_bytes(), before)
        self.transport.fail_status = 0
        self.capture.fetch(self.assignment, self.transport)
        (self.capture_root/'work/package/data/events.json').write_bytes(b'corrupt')
        with self.assertRaises(PackageError):
            store.install(self.capture_root/'work/package')
        self.assertEqual((store.root/'active.json').read_bytes(), before)


class NativeClientTests(unittest.TestCase):
    def test_lan_reconnect_keeps_failed_authority_off_the_active_route(self):
        client = Client.__new__(Client)
        client.route_address = None
        client.next_lan_search = 0
        client.native = Mock()
        saved_origin = 'https://192.168.1.124:24443'
        client.native.data = {'bootstrap': {'origin': saved_origin},
                              'trust': {'tls_pin': 'a' * 64}, 'secret': 'b' * 64}
        original = Mock(host='192.168.1.124', pin='a' * 64, secret='b' * 64)
        original.json.side_effect = TransportError('network_unavailable')
        rejected = Mock()
        rejected.json.side_effect = ({'invalid': True},)
        accepted = Mock()
        accepted.json.side_effect = ({'valid': True}, {})
        client.connect = Mock(side_effect=(original, rejected, accepted))
        client.native.verify_trust.side_effect = (PackageError('trust_binding_or_time_refused'), None)
        with patch('kiosk.display.delivery_client.search_lan',
                   return_value=['192.168.1.200', '192.168.1.208']) as search:
            transport, _, address, verified = client._authority_connection()
        self.assertIs(transport, accepted)
        self.assertEqual(address, '192.168.1.208')
        self.assertTrue(verified)
        self.assertIsNone(client.route_address)
        self.assertEqual(client.native.data['bootstrap']['origin'], saved_origin)
        self.assertEqual(search.call_args.kwargs['trusted_origin'], saved_origin)

    def test_dns_prefers_normal_resolution_over_saved_ip(self):
        client = Client.__new__(Client)
        client.next_lan_search = 0
        client.route_address = '192.0.2.19'
        client.native = Mock()
        client.native.data = {'bootstrap': {'origin': 'https://content.kiosk.test:24443'},
                              'credential': {'credential_id': 'test'},
                              'binding': {'device_id': 'device'}}
        client._remember_lan_route(client.route_address)
        direct = Mock(host='content.kiosk.test', pin='a' * 64, secret='b' * 64)
        client.connect = Mock(return_value=direct)
        with patch('kiosk.display.delivery_client.search_lan') as search:
            transport, _, address, verified = client._authority_connection()
        self.assertIs(transport, direct)
        self.assertIsNone(address)
        self.assertFalse(verified)
        client.connect.assert_called_once_with()
        search.assert_not_called()

    def test_unavailable_outbox_route_recovers_with_the_same_receipt(self):
        client = Client.__new__(Client)
        client.route_address = '192.0.2.19'
        body = {'receipt_id': 'existing-render-confirmation'}
        client.native = Mock()
        client.native.data = {'outbox': [body]}
        stale = Mock()
        stale.json.side_effect = TransportError('network_unavailable')
        current = Mock()
        current.json.return_value = {'version': 1, 'receipt_id': body['receipt_id'], 'state': 'recorded'}
        client.connect = Mock(return_value=stale)
        client._online_authority = Mock(return_value=current)
        client.flush_ready()
        client._online_authority.assert_called_once_with()
        self.assertEqual(stale.json.call_args, current.json.call_args)
        self.assertEqual(client.native.data['outbox'], [])

    def test_alternate_tcp_does_not_replace_tls_hostname_or_send_on_wrong_pin(self):
        anchor = json.loads(PUBLIC.read_text())['bootstrap']
        name, port = origin(anchor['origin'])
        route = '192.0.2.19'
        with self.assertRaisesRegex(PackageError, 'invalid_native_route_address'):
            Transport(anchor, route='bad.example')
        transport = Transport(anchor, secret='a' * 64, route=route)
        transport.pin = 'b' * 64
        transport.pin_kind = 'leaf'
        connection = Mock()
        with patch('kiosk.display.delivery_transport.http.client.HTTPSConnection', return_value=connection) as https, \
                patch('kiosk.display.delivery_transport.socket.create_connection') as tcp, \
                patch.object(transport, '_peer_spkis', return_value=('c' * 64, None)):
            with self.assertRaisesRegex(PackageError, 'tls_publisher_pin_refused'):
                transport.json('/api/v2/client/status')
            connection._create_connection((name, port), 3, None)
        self.assertEqual(https.call_args.args, (name, port))
        tcp.assert_called_once_with((route, port), 3, None)
        connection.request.assert_not_called()

    def test_enrollment_secret_precedes_request_and_lost_responses_recover_same_credential(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            public = json.loads(PUBLIC.read_text())
            bootstrap_path = root/'bootstrap.json'
            bootstrap_path.write_bytes(encode(public['bootstrap']))
            now = public['bootstrap']['issued_at'] + 60
            server = DeliveryState(root/'server', clock=lambda: now)
            (server.root/'public.json').write_bytes(encode(public))
            client = Client.__new__(Client)
            (root/'private').mkdir()
            client.native = PrivateState(root/'private')
            fake = Mock()
            lost = {'authorize': True, 'token': True, 'approval_pending': False}

            def call(path, *, body=None, **kwargs):
                state = PrivateState(root/'private').data
                self.assertEqual(state['secret'], client.native.data['secret'])
                if path.endswith('/status'):
                    if lost['approval_pending']:
                        raise TransportError('pending_before_operator_decision', 401)
                    try:
                        return server._device(server.authenticate(state['secret']))
                    except DeliveryError:
                        raise TransportError('unauthorized', 401)
                if path.endswith('/authorize'):
                    result = server.begin(body)
                    if lost['authorize']:
                        lost['authorize'] = False
                        raise TransportError('lost_authorize_response')
                    return result
                if lost['approval_pending']:
                    binding = client.native.data['binding']
                    pending = client.native.data['pending']
                    server.approve(binding['request_id'], {'decision': 'approve', 'user_code': pending['user_code'],
                                                         'binding_sha256': sha(encode(binding))})
                    lost['approval_pending'] = False
                result = server.poll(body)
                if result['state'] == 'approved' and lost['token']:
                    lost['token'] = False
                    raise TransportError('lost_token_response')
                return result

            fake.json.side_effect = call
            client.connect = lambda: fake
            with patch('kiosk.display.delivery_authority.time.time', return_value=now) as authority_clock:
                with self.assertRaisesRegex(TransportError, 'lost_authorize'):
                    client.enroll(bootstrap_path, sha(bootstrap_path.read_bytes()), now)
                original = deepcopy(client.native.data)
                pending = client.enroll()
                binding = client.native.data['binding']
                lost['approval_pending'] = True
                client.native.data['next_poll'] = now - 1
                with self.assertRaisesRegex(TransportError, 'lost_token'):
                    client.enroll()
                # /status recovers the same approved metadata even if the token reply was lost.
                # Honor the existing persisted polling deadline after a lost reply.
                now += 6
                authority_clock.return_value = now
                approved = client.enroll()
                self.assertEqual(approved['result'], 'approved')
                self.assertEqual(original['secret'], client.native.data['secret'])
                self.assertEqual(original['binding'], client.native.data['binding'])
                identity = client.native.data['credential']['credential_id']
                self.assertEqual(client.enroll()['result'], 'approved')
                self.assertEqual(client.native.data['credential']['credential_id'], identity)

    def test_stale_native_status_cannot_queue_ready(self):
        client = Client.__new__(Client)
        client.native = Mock()
        native = Mock()
        native.process.poll.return_value = None
        native.process.pid = 123
        native.pending, native.receipt_pending, native.session = None, False, 'fresh'
        with patch('kiosk.display.delivery_client._view_identity', return_value='a'*64), \
                patch('kiosk.display.delivery_client._read_json', return_value={'session_id': 'stale'}):
            with self.assertRaisesRegex(PackageError, 'not_confirmed'):
                client.queue_ready(native)
        client.native.save.assert_not_called()

    def test_actual_redirect_and_tls_failure_are_rejected_before_content(self):
        transport = Transport(json.loads(PUBLIC.read_text())['bootstrap'], secret='a' * 64)
        connection = Mock()
        response = Mock(status=302)
        connection.getresponse.return_value = response
        with patch('kiosk.display.delivery_transport.http.client.HTTPSConnection', return_value=connection), \
                patch('kiosk.display.delivery_transport.certificate_spki', return_value=b'public-spki'):
            with self.assertRaisesRegex(TransportError, 'redirect_refused'):
                transport.json('/api/v2/group/trust')
        connection.close.assert_called_once()
        connection.request.assert_called_once()
        import ssl
        connection.reset_mock()
        connection.connect.side_effect = ssl.SSLCertVerificationError('controlled wrong chain/name')
        with patch('kiosk.display.delivery_transport.http.client.HTTPSConnection', return_value=connection):
            with self.assertRaisesRegex(TransportError, 'network_unavailable'):
                transport.json('/api/v2/group/trust')
        connection.request.assert_not_called()

    def test_outbox_lost_ack_retries_exact_body_and_id(self):
        client = Client.__new__(Client)
        client.route_address = None
        body = {'receipt_id': 'stable-real-session-id'}
        client.native = Mock()
        client.native.data = {'outbox': [body]}
        client.native.save.side_effect = [OSError('controlled durable-write failure'), None]
        transport = Mock()
        transport.json.return_value = {'version': 1, 'receipt_id': body['receipt_id'], 'state': 'recorded'}
        client.connect = lambda: transport
        with self.assertRaises(OSError):
            client.flush_ready()
        # Simulated fresh process loads the durable pre-ack queue.
        client.native.data = {'outbox': [deepcopy(body)]}
        client.flush_ready()
        self.assertEqual(transport.json.call_args_list[0], transport.json.call_args_list[1])
        self.assertEqual(client.native.data['outbox'], [])

    def test_expired_or_revoked_status_stops_new_authority(self):
        client = Client.__new__(Client)
        client.native = Mock()
        client.native.data = {'revoked': True}
        client.connect = Mock()
        with self.assertRaisesRegex(PackageError, 'revoked'):
            client._online_authority()
        client.connect.assert_not_called()

    def test_redirect_and_scope_have_no_http_fallback(self):
        anchor = json.loads(PUBLIC.read_text())['bootstrap']
        transport = Transport(anchor, secret='a' * 64)
        self.assertTrue(transport.context.check_hostname)
        import ssl
        self.assertEqual(transport.context.verify_mode, ssl.CERT_REQUIRED)
        for path in ('http://attacker.invalid/', '/admin/devices/pending', '/api/v2/x\r\nX: value'):
            with self.subTest(path=path), self.assertRaises(PackageError):
                with transport.response(path):
                    pass

class WindowsDeviceAccessTests(unittest.TestCase):
    def setUp(self):
        from kiosk.display import device_access
        self.module = device_access
        self.native = Mock()
        self.native.now.return_value = 120
        self.native.data = {
            'bootstrap': {'origin': 'https://content.example:8443', 'group_id': 'group'},
            'binding': {'device_id': 'desktop'},
            'credential': {'state': 'approved', 'device_id': 'desktop', 'expires_at': 240},
            'secret': 'a' * 64,
        }
        self.config = Mock(maintenance_origin='https://maintenance.example', ca_pem='configured-ca')
        self.transport = Mock()
        self.response = Mock(status=200)
        self.response.getheader.return_value = 'application/json; charset=utf-8'
        self.response.read.return_value = encode({'version': 1, 'voucher': 'b' * 64})

        @contextmanager
        def respond(*args, **kwargs):
            yield self.response

        self.transport.response.side_effect = respond
        self.transport_constructor = Mock(return_value=self.transport)
        scopes = self.native.data['bootstrap']
        self.group = dict(scopes)
        for attribute, value in {
                'PrivateState': Mock(return_value=self.native),
                'load_config': Mock(return_value=self.config),
                'probe_publisher': Mock(return_value=(None, None, self.group)),
                'Transport': self.transport_constructor}.items():
            scope = patch.object(self.module, attribute, value)
            scope.start()
            self.addCleanup(scope.stop)

    def test_device_secret_goes_only_to_fixed_verified_maintenance_endpoint(self):
        self.assertEqual(self.module.native_voucher(Path('site')), (self.config.maintenance_origin, 'b' * 64))
        self.transport_constructor.assert_called_once_with(
            {'origin': 'https://maintenance.example:443', 'tls_ca_pem': self.config.ca_pem},
            paths=('/api/device-access/native',))
        self.transport.response.assert_called_once_with('/api/device-access/native',
            body={'credential': self.native.data['secret']}, authenticated=False)
        self.response.read.assert_called_once_with(self.module.VOUCHER_LIMIT + 1)

    def test_legacy_is_available_only_without_enrollment_or_native_server_route(self):
        credential = self.native.data['credential']
        self.native.data['credential'] = None
        self.assertIsNone(self.module.native_voucher(Path('site')))
        self.transport_constructor.assert_not_called()
        self.native.data['credential'] = credential
        for status in (404, 405):
            with self.subTest(status=status):
                self.response.status = status
                self.assertIsNone(self.module.native_voucher(Path('site')))

    def test_revocation_expiry_and_other_group_fail_closed(self):
        from kiosk.display.inapp_publisher import MaintenanceError
        self.native.data['revoked'] = True
        with self.assertRaisesRegex(MaintenanceError, '^device_access_refused$'):
            self.module.native_voucher(Path('site'))
        self.native.data.pop('revoked')
        self.native.now.return_value = 241
        with self.assertRaisesRegex(MaintenanceError, '^device_access_refused$'):
            self.module.native_voucher(Path('site'))
        self.native.now.return_value = 120
        self.group['group_id'] = 'another-group'
        with self.assertRaisesRegex(MaintenanceError, '^device_access_refused$'):
            self.module.native_voucher(Path('site'))
        self.transport_constructor.assert_not_called()
        self.group['group_id'] = 'group'
        for status in (401, 403):
            with self.subTest(status=status):
                self.response.status = status
                with self.assertRaisesRegex(MaintenanceError, '^device_access_refused$'):
                    self.module.native_voucher(Path('site'))

    def test_native_clock_refusals_do_not_request_a_voucher(self):
        from kiosk.display.inapp_publisher import MaintenanceError
        for code in ('time_confirmation_required', 'uncertain_time'):
            with self.subTest(code=code):
                self.native.now.side_effect = PackageError(code)
                with self.assertRaisesRegex(MaintenanceError, '^time_required$'):
                    self.module.native_voucher(Path('site'))
        self.module.load_config.assert_not_called()
        self.transport_constructor.assert_not_called()
        self.transport.response.assert_not_called()
        self.native.now.side_effect = None
        self.assertEqual(self.module.native_voucher(Path('site')), (self.config.maintenance_origin, 'b' * 64))

    def test_maintenance_route_clock_refusal_does_not_fall_back(self):
        from kiosk.display.inapp_publisher import MaintenanceError
        route = Mock()
        route.transport.side_effect = PackageError('uncertain_time')
        with patch.object(self.module.MaintenanceRoute, 'enrolled', return_value=route):
            with self.assertRaisesRegex(MaintenanceError, '^time_required$'):
                self.module.native_voucher(Path('site'))
        self.transport_constructor.assert_not_called()
        self.transport.response.assert_not_called()

    def test_malformed_redirected_or_reflected_response_fails_closed(self):
        from kiosk.display.inapp_publisher import MaintenanceError
        for raw in (
                encode({'version': True, 'voucher': 'b' * 64}),
                encode({'version': 1, 'voucher': self.native.data['secret']}),
                encode({'version': 1, 'voucher': 'b' * 64, 'secret': 'unexpected'}),
                b' ' * (self.module.VOUCHER_LIMIT + 1),
                b'{"version":1,"version":1}'):
            with self.subTest(length=len(raw)):
                self.response.read.return_value = raw
                with self.assertRaisesRegex(MaintenanceError, '^device_access_unavailable$'):
                    self.module.native_voucher(Path('site'))
        self.transport.response.side_effect = TransportError('redirect_refused', 302)
        with self.assertRaisesRegex(MaintenanceError, '^device_access_unavailable$'):
            self.module.native_voucher(Path('site'))

    def test_webview_launch_uses_private_pipe_and_does_not_change_legacy_argv(self):
        import subprocess
        from kiosk.display.inapp_publisher import MaintenanceError, MaintenanceSession

        class Pipe:
            def __init__(self):
                self.values = []
                self.closed = False

            def __enter__(self):
                return self

            def __exit__(self, *_):
                self.closed = True

            def write(self, data):
                self.values.append(data)

        pipe = Pipe()
        process = Mock(stdin=pipe)
        spawn = Mock(return_value=process)
        origin = self.config.maintenance_origin
        command = ['shell.exe', '--admin', '--origin', origin, '--profile', 'known']
        with patch('kiosk.display.inapp_publisher.maintenance_command', return_value=command):
            session = MaintenanceSession(Path('shell.exe'), Path('site'), popen=spawn)
            session.open(device_access=(origin, 'b' * 64))
            args, kwargs = spawn.call_args
            self.assertEqual(args, (command,))
            self.assertEqual(kwargs['stdin'], subprocess.PIPE)
            self.assertEqual(kwargs['env']['KIOSK_DEVICE_ACCESS_STDIN'], '1')
            self.assertNotIn('b' * 64, kwargs['env'].values())
            self.assertEqual(pipe.values, [b'b' * 64 + b'\n'])
            self.assertTrue(pipe.closed)
            session = MaintenanceSession(Path('shell.exe'), Path('site'), popen=spawn)
            session.open()
            self.assertEqual(spawn.call_args.args, (command,))
            self.assertEqual(spawn.call_args.kwargs['stdin'], subprocess.DEVNULL)
            self.assertNotIn('env', spawn.call_args.kwargs)
            session = MaintenanceSession(Path('shell.exe'), Path('site'), popen=spawn)
            with self.assertRaisesRegex(MaintenanceError, '^device_access_unavailable$'):
                session.open(device_access=('https://other.example', 'b' * 64))
            self.assertEqual(spawn.call_count, 2)

    def test_loaded_bootstrap_keeps_exact_bytes_until_preview_is_edited(self):
        from kiosk.display.connect_ui import Window
        window = object.__new__(Window)
        file_bytes = b'{\r\n"version": 1\r\n}\r\n'
        preview = file_bytes.decode('utf-8').replace('\r\n', '\n')
        window.public = Mock()
        window.public.get.return_value = preview
        window.file_payload = file_bytes, preview
        self.assertEqual(window._public_bytes(), file_bytes)
        window.public.get.return_value = '{"version": 2}'
        self.assertEqual(window._public_bytes(), b'{"version": 2}')

    def test_interactive_transport_preserves_routed_address(self):
        import threading
        from kiosk.display.connect import InteractiveClient
        client = InteractiveClient.__new__(InteractiveClient)
        client.stop = threading.Event()
        transport = Mock()
        with patch.object(Client, 'connect', return_value=transport) as connect:
            self.assertIs(client.connect(route='192.0.2.19'), transport)
        connect.assert_called_once_with(route='192.0.2.19')
