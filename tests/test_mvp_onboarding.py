"""Cross-process J-PAKE enrollment using the exact Windows peer candidate."""
import base64
import hashlib
import os
from pathlib import Path
import secrets
from unittest import skipUnless

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from kiosk.delivery.onboarding import ApproverPeer, Onboarding, exchange_context
from kiosk.delivery.protocol import decode
from tests import test_stage6_server_release as fixture

PATH = '/api/v2/onboarding/'
PHONE = '/api/device-access/onboarding/'
PEER = os.environ.get('KIOSK_FIXTURE_ONBOARDING_PEER')


@skipUnless(PEER and Path(PEER).is_file(),
            'Local Windows qualification needs the built Bouncy Castle peer.')
class OnboardingTests(fixture.Stage6ServerReleaseFixture):
    def setUp(self):
        super().setUp()
        self.device_secrets = self._devices()
        self.content.extensions['device_onboarding'] = Onboarding(
            self.state, {'kiosk': 'kiosk-profile', 'tv': 'tv-profile'}, PEER)
        self.inprocess.device_onboarding = lambda operation, value: self.inprocess._call(
            'POST', '/service/v1/onboarding/' + operation, value).get_json()
        self.inprocess.device_access = lambda **value: self.inprocess._call(
            'POST', '/service/v1/device-access', value).get_json()
        self.phone, self.phone_csrf = self._browser()
        self.native = self.content.test_client()
        self.counter = self.state.clock()
        self.state.clock = lambda: self.counter

    def send(self, operation, value, status=200, origin=fixture.CONTENT_ORIGIN):
        response = self.native.post(PATH + operation, json=value, base_url=origin)
        self.assertEqual(response.status_code, status, response.get_json())
        return response.get_json()

    def phone_call(self, operation, value, status=200, user_ip='127.0.0.1'):
        response = self.phone.post(PHONE + operation, json=value,
                                   base_url=fixture.MAINTENANCE_ORIGIN,
                                   headers={'X-CSRF-Token': self.phone_csrf},
                                   environ_overrides={'REMOTE_ADDR': user_ip})
        self.assertEqual(response.status_code, status, response.get_json())
        return response.get_json()

    def target(self, *, short=False, label='Fresh Kiosk'):
        value = dict(id=secrets.token_hex(16), device_id=secrets.token_hex(16),
                     label=label)
        if short:
            value['version'] = 2
            reservation = self.send('start', value)
            self.assertEqual(self.send('start', value), reservation)
            fields = dict(value, locator=reservation['locator'], group=reservation['group'])
            password = ''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZ23456789') for _ in range(4))
        else:
            value['locator'] = f'{secrets.randbelow(10**6):06d}'
            fields = value
            password = f'{secrets.randbelow(10**8):08d}'
        context = exchange_context(fields)
        # The adapter's transport helpers do not implement PAKE. Both sides
        # execute the same pinned upstream BC algorithm and validate round 3.
        peer = ApproverPeer.__new__(ApproverPeer)
        from queue import Queue
        import subprocess
        import threading
        peer.process = subprocess.Popen([PEER], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, encoding='ascii', text=True)
        peer.responses = Queue(maxsize=6)
        threading.Thread(target=peer._read, daemon=True).start()
        self.addCleanup(peer.close)
        peer._send('target', context, password)
        frame = peer._response()
        if short:
            armed = self.send('arm', dict(id=value['id'], round1=frame))
            self.assertEqual(self.send('arm', dict(id=value['id'], round1=frame)), armed)
            self.send('arm', dict(id=value['id'], round1=frame + '1'), 409)
        else:
            value['round1'] = frame
            self.send('start', value)
        return value, peer, context, fields['locator'] + password

    def exchange(self, identity, peer, *, status=200):
        offer = self.send('poll', {'id': identity})
        self.assertEqual(offer['state'], 'exchange')
        peer._send(offer['round1'])
        round2 = peer._response()
        peer._send(offer['round2'])
        round3 = peer._response()
        answer = self.send('exchange', dict(id=identity, attempt=offer['attempt'],
                                           round2=round2, round3=round3), status)
        if status != 200:
            return answer
        peer._send(answer['round3'])
        return answer, base64.b64decode(peer._response(), validate=True)

    def test_login_kiosk_and_tv_are_distinct_choices(self):
        for action in ('login', 'kiosk', 'tv'):
            with self.subTest(action=action):
                fresh, peer, context, code = self.target()
                review = self.phone_call('review', {'code': code})
                self.assertEqual((review['id'], review['device_id'], review['group']),
                                 (fresh['id'], fresh['device_id'], fixture.GROUP))
                self.phone_call('approve', dict(id=fresh['id'], code=code, allow_login=True))
                sealed, raw_key = self.exchange(fresh['id'], peer)
                key = HKDF(algorithm=hashes.SHA256(), length=32, info=b'kiosk-onboarding-v1',
                           salt=bytes.fromhex(context)).derive(raw_key)
                profile = decode(AESGCM(key).decrypt(base64.b64decode(sealed['nonce']),
                                                      base64.b64decode(sealed['bundle']),
                                                      context.encode('ascii')))
                self.assertEqual(profile['bootstrap'], self.state.configuration()['bootstrap'])
                self.assertEqual(profile['maintenance_origin'], fixture.MAINTENANCE_ORIGIN)
                self.assertEqual(profile['publisher_root']['group_id'], fixture.GROUP)
                self.assertEqual(profile['modes'], ['kiosk', 'tv'])
                native_secret = secrets.token_hex(32)
                request = dict(id=fresh['id'], ticket=profile['ticket'], action=action,
                               secret_verifier=hashlib.sha256(bytes.fromhex(native_secret)).hexdigest())
                credential = self.send('finish', request)
                self.assertEqual(credential['device_id'], fresh['device_id'])
                self.send('finish', request, 409)
                self.phone_call('approve', dict(id=fresh['id'], code=code, allow_login=True), 429)
                with self.state.connection(write=False) as db:
                    display = db.execute('SELECT profile_id FROM device_profiles WHERE device_id=?',
                                         (fresh['device_id'],)).fetchone()
                self.assertEqual(display['profile_id'] if display else None,
                                 action + '-profile' if action != 'login' else None)
                native = self.maintenance.test_client()
                endpoint = '/api/device-access/native'
                payload = dict(credential=native_secret, login_ticket=profile['login']['ticket'])
                response = native.post(endpoint, json=payload, base_url=fixture.MAINTENANCE_ORIGIN)
                if action != 'login':
                    self.assertEqual(response.status_code, 401, response.get_json())
                    continue
                self.assertEqual(response.status_code, 200, response.get_json())
                voucher = response.get_json()['voucher']
                browser = self.maintenance.test_client()
                csrf = browser.get('/api/state', base_url=fixture.MAINTENANCE_ORIGIN).get_json()['csrf']
                attached = browser.post('/api/device-access/attach', json={'voucher': voucher},
                                        headers={'X-CSRF-Token': csrf},
                                        base_url=fixture.MAINTENANCE_ORIGIN)
                self.assertEqual(attached.status_code, 200, attached.get_json())
                state = browser.get('/api/state', base_url=fixture.MAINTENANCE_ORIGIN).get_json()
                self.assertTrue(state['trusted'])
                self.assertEqual(state['user']['id'], fixture.ADMIN)
                denied = native.post(endpoint, json=payload, base_url=fixture.MAINTENANCE_ORIGIN)
                self.assertEqual(denied.status_code, 403)

    def test_wrong_code_consumes_attempt_across_ips_and_reconnect(self):
        fresh, peer, _, code = self.target()
        wrong = code[:-1] + str((int(code[-1]) + 1) % 10)
        value = dict(id=fresh['id'], code=wrong, allow_login=True)
        self.phone_call('approve', value)
        self.assertEqual(self.exchange(fresh['id'], peer, status=403)['error'],
                         'onboarding_proof_refused')
        value['code'] = code
        self.phone_call('approve', value, 429, user_ip='192.0.2.3')
        self.send('start', fresh, 409)
        self.send('poll', {'id': fresh['id']}, 409)
        with self.state.connection(write=False) as db:
            self.assertIsNone(db.execute('SELECT 1 FROM devices WHERE device_id=?',
                                         (fresh['device_id'],)).fetchone())

    def test_expired_code_and_insecure_endpoint_refused(self):
        fresh, _, _, code = self.target()
        self.counter += 301
        self.send('poll', {'id': fresh['id']}, 410)
        self.send('start', fresh, 410)
        self.phone_call('approve', dict(id=fresh['id'], code=code, allow_login=True), 410)
        self.send('start', fresh, 403, origin=fixture.CONTENT_ORIGIN.replace('https:', 'http:'))

    def test_short_code_selects_exact_request_and_old_qr_does_not_follow_reused_slot(self):
        first, peer, context, code = self.target(short=True, label='First screen')
        second, _, _, other = self.target(short=True, label='Second screen')
        self.assertEqual((code[:2], other[:2]), ('00', '01'))
        entered = code[:2] + ' ' + code[2:].lower()
        reviewed = self.phone_call('review', {'code': entered})
        self.assertEqual((reviewed['id'], reviewed['label'], reviewed['group']),
                         (first['id'], 'First screen', fixture.GROUP))
        self.assertEqual(self.phone_call('review', dict(id=first['id'], code=code)), reviewed)
        self.phone_call('review', dict(id=second['id'], code=code), 404)
        self.phone_call('approve', dict(id=first['id'], code=entered, allow_login=False))
        sealed, raw_key = self.exchange(first['id'], peer)
        key = HKDF(algorithm=hashes.SHA256(), length=32, info=b'kiosk-onboarding-v1',
                   salt=bytes.fromhex(context)).derive(raw_key)
        profile = decode(AESGCM(key).decrypt(base64.b64decode(sealed['nonce']),
                                              base64.b64decode(sealed['bundle']), context.encode('ascii')))
        result = self.send('finish', dict(id=first['id'], ticket=profile['ticket'], action='kiosk',
                                          secret_verifier=secrets.token_hex(32)))
        self.assertEqual(result['device_id'], first['device_id'])
        self.assertEqual(self.send('poll', {'id': second['id']})['state'], 'pending')
        self.phone_call('approve', dict(id=first['id'], code=code, allow_login=False), 429)
        self.counter += 300
        third, _, _, replacement = self.target(short=True)
        self.assertEqual(replacement[:2], '00')
        self.phone_call('review', dict(id=first['id'], code=code), 410)
        self.assertEqual(self.phone_call('review', {'code': replacement})['id'], third['id'])
        self.phone_call('approve', dict(id=first['id'], code=replacement, allow_login=False), 410)

    def test_short_wrong_secret_consumes_qr_and_manual_budget_across_ips(self):
        fresh, peer, _, code = self.target(short=True)
        self.phone_call('review', dict(id=fresh['id'], code=code))
        wrong = code[:-1] + ('B' if code[-1] == 'A' else 'A')
        self.phone_call('approve', dict(id=fresh['id'], code=wrong, allow_login=True))
        self.assertEqual(self.exchange(fresh['id'], peer, status=403)['error'],
                         'onboarding_proof_refused')
        self.phone_call('approve', dict(id=fresh['id'], code=code, allow_login=True), 429,
                        user_ip='192.0.2.3')
        self.phone_call('review', {'code': code}, 429, user_ip='192.0.2.4')
        self.send('start', fresh, 409)
        self.send('poll', {'id': fresh['id']}, 409)

    def test_short_reservation_is_atomic_and_held_until_expiry(self):
        from concurrent.futures import ThreadPoolExecutor
        from kiosk.delivery.protocol import DeliveryError
        coordinator = self.content.extensions['device_onboarding']

        def reserve(number):
            return coordinator.start(dict(version=2, id=f'{number:032x}',
                                          device_id=secrets.token_hex(16), label='Test screen'))

        with ThreadPoolExecutor(max_workers=8) as pool:
            rows = list(pool.map(reserve, range(1, 101)))
        self.assertEqual(sorted(row['locator'] for row in rows), [f'{n:02d}' for n in range(100)])
        self.phone_call('review', {'code': '00K7XM'}, 404)
        self.counter += 299
        with self.assertRaises(DeliveryError) as error:
            reserve(101)
        self.assertEqual((error.exception.code, error.exception.status), ('onboarding_slots_full', 429))
        self.counter += 1
        self.assertEqual(reserve(101)['locator'], '00')

    def test_pages_probe_can_keep_signed_events_when_no_page_is_assigned(self):
        from kiosk.display.cache import renderer_identity
        self.workspace.stage6_pages = False
        self.secret = self.workspace.create_service_session(fixture.ADMIN, self._chain())
        self._save_event('1', fixture.event_payload('Legacy signed Events', 1))
        targets = self.inprocess.targets(self.secret)
        candidate = self.inprocess.prepare(self.secret, {'1': 1}, targets, [])
        plan = candidate['plan']
        with self.store.connection() as db:
            signed = self.authority.sign_publication(db, fixture.ADMIN, plan, targets)
        receipt = self.authority.sign_receipt(plan, signed['approval'], plan['policy_version'],
                                               secrets.token_hex(32))
        self.inprocess.approve(plan['id'], signed['approval'], signed['chain'], receipt['receipt'],
                               receipt['acceptance_key'])
        # A true Pages assignment still goes through its existing v4 verifier.
        with self.state.connection(write=False) as db:
            caps = decode(bytes(db.execute("SELECT body FROM device_capabilities WHERE device_id='screen-android'").fetchone()['body']))
        # _devices uses distinct existing fixture identities and returns their
        # native secrets so both responses exercise ordinary device authentication.
        secret = self.device_secrets['screen-android']
        query = ('/api/v2/client/assignment?renderer=' + renderer_identity() +
                 '&resource_profile=events-phone-lab-v1&display_protocol=')
        own = self._device('GET', query + 'display-profile-v1', secret)
        probe = self._device('GET', query + 'display-profile-v2&pages_renderer=' + caps['pages_renderer'], secret)
        self.assertEqual((own.status_code, probe.status_code), (200, 200))
        self.assertEqual(own.get_json(), probe.get_json())
        self.assertEqual(probe.get_json()['version'], 3)
