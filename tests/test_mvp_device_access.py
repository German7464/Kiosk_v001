"""Access via a native device credential and an independently trusted approver."""
import secrets

from kiosk.maintenance import accounts, sessions
from tests import test_stage6_server_release as fixture

PATH = '/api/device-access/'


class DeviceAccessTests(fixture.Stage6ServerReleaseFixture):
    def setUp(self):
        super().setUp()
        self.creds = self._devices()
        self.inprocess.device_access = lambda **proof: self.inprocess._call(
            'POST', '/service/v1/device-access', proof).get_json()
        self.counter = self.store.now()
        self.store.clock = lambda: self.counter

    def send(self, browser, name, data=None, expected=200):
        method = 'GET' if data is None else 'POST'
        csrf = browser.get('/api/state', base_url=fixture.MAINTENANCE_ORIGIN).get_json()['csrf']
        response = browser.open(PATH + name, method=method, json=data,
                                headers={'X-CSRF-Token': csrf},
                                base_url=fixture.MAINTENANCE_ORIGIN)
        self.assertEqual(response.status_code, expected, response.get_json())
        return response.get_json()

    def attach(self, browser, identity, status=200):
        native = self.maintenance.test_client()
        result = native.post(PATH + 'native', json={'credential': self.creds[identity]},
                             base_url=fixture.MAINTENANCE_ORIGIN)
        self.assertEqual(result.status_code, 200, result.get_json())
        voucher = result.get_json()
        self.assertEqual(set(voucher), {'version', 'voucher'})
        self.send(browser, 'attach', {'voucher': voucher['voucher']}, status)
        self.send(self.maintenance.test_client(), 'attach', {'voucher': voucher['voucher']}, 410)

    def start(self, browser):
        offer = self.send(browser, 'start', {})
        self.assertRegex(offer['code'], r'^[0-9]{10}$')
        self.assertEqual(offer['expires'], self.counter + 300)
        image = browser.get(PATH + 'qr/' + offer['id'], base_url=fixture.MAINTENANCE_ORIGIN)
        self.assertEqual(image.status_code, 200)
        self.assertEqual(image.mimetype, 'image/png')
        self.assertTrue(image.data.startswith(b'\x89PNG'))
        return offer

    def approve(self, phone, offer):
        exact = self.send(phone, 'review', {'code': offer['code']})
        self.assertEqual(exact['id'], offer['id'])
        self.assertEqual(exact['group'], fixture.GROUP)
        self.send(phone, 'approve', {'id': exact['id'], 'code': offer['code']})

    def test_device_approval_remember_forget_and_revoke(self):
        phone, _ = self._browser()
        windows = self.maintenance.test_client()
        self.attach(windows, 'screen-windows')
        offer = self.start(windows)
        self.assertEqual(self.send(windows, 'poll', {'id': offer['id']})['state'], 'pending')
        self.approve(phone, offer)
        self.send(phone, 'approve', {'id': offer['id'], 'code': offer['code']}, 409)
        self.assertEqual(self.send(windows, 'poll', {'id': offer['id']})['name'], fixture.ADMIN)
        self.send(windows, 'choose', {'id': offer['id'], 'remember': False})
        self.send(windows, 'choose', {'id': offer['id'], 'remember': False}, 410)
        self.assertEqual(self.send(phone, 'saved')['grants'], [])
        self.send(windows, 'remember', {})
        grant = self.send(phone, 'saved')['grants'][0]
        self.assertEqual(grant['device'], 'screen-windows')
        csrf = windows.get('/api/state', base_url=fixture.MAINTENANCE_ORIGIN).get_json()['csrf']
        windows.post('/api/logout', json={}, headers={'X-CSRF-Token': csrf},
                     base_url=fixture.MAINTENANCE_ORIGIN)
        self.assertFalse(windows.get('/api/state', base_url=fixture.MAINTENANCE_ORIGIN).get_json()['authenticated'])

        reopened = self.maintenance.test_client()
        self.attach(reopened, 'screen-windows')
        self.assertEqual(self.send(reopened, 'state')['saved'][0]['id'], grant['id'])
        self.send(reopened, 'resume', {'id': grant['id']})
        self.send(reopened, 'resume', {'id': grant['id']}, 403)
        self.send(reopened, 'forget', {})
        self.assertEqual(self.send(phone, 'saved')['grants'], [])
        self.assertTrue(self.send(reopened, 'state')['connected'])

        offer = self.start(reopened)
        self.approve(phone, offer)
        self.send(reopened, 'choose', {'id': offer['id'], 'remember': True})
        grant = self.send(phone, 'saved')['grants'][0]
        self.send(phone, 'revoke', {'id': grant['id']})
        self.attach(reopened, 'screen-windows')
        self.send(reopened, 'resume', {'id': grant['id']}, 403)
        with self.state.connection() as db:
            db.execute("UPDATE devices SET revoked=1 WHERE device_id='screen-windows'")
        state = reopened.get('/api/state', base_url=fixture.MAINTENANCE_ORIGIN).get_json()
        self.assertFalse(state['authenticated'])
        self.send(reopened, 'start', {}, 401)
        self.assertEqual(self.maintenance.test_client().post(
            PATH + 'native', json={'credential': self.creds['screen-windows']},
            base_url=fixture.MAINTENANCE_ORIGIN).status_code, 401)

    def test_wrong_device_untrusted_account_and_expiry(self):
        phone, _ = self._browser()
        kiosk = self.maintenance.test_client()
        self.attach(kiosk, 'screen-windows')
        tv = self.maintenance.test_client()
        self.attach(tv, 'screen-android')
        offer = self.start(kiosk)
        self.send(tv, 'poll', {'id': offer['id']}, 410)
        self.send(tv, 'choose', {'id': offer['id'], 'remember': True}, 410)
        anonymous = self.maintenance.test_client()
        self.send(anonymous, 'review', {'code': offer['code']}, 401)
        with self.store.connection() as db:
            accounts.create_user(db, 'outsider', fixture.PASSWORD, 'user', now=self.counter)
        browser = self.maintenance.test_client()
        state = browser.get('/api/state', base_url=fixture.MAINTENANCE_ORIGIN).get_json()
        result = browser.post('/api/login', json={'user': 'outsider', 'password': fixture.PASSWORD},
                              headers={'X-CSRF-Token': state['csrf']}, base_url=fixture.MAINTENANCE_ORIGIN)
        self.assertEqual(result.status_code, 200)
        self.assertFalse(result.get_json()['trusted'])
        self.send(browser, 'review', {'code': offer['code']}, 403)
        with self.store.connection() as db:
            sessions.approve_terminal(db, None, state['terminal'], 'Other group',
                                      ['outsider'], ['other-group'], now=self.counter)
        result = browser.post('/api/login', json={'user': 'outsider', 'password': fixture.PASSWORD},
                              headers={'X-CSRF-Token': result.get_json()['csrf']},
                              base_url=fixture.MAINTENANCE_ORIGIN)
        self.assertTrue(result.get_json()['trusted'])
        self.assertEqual(self.send(browser, 'review', {'code': offer['code']}, 403)['error'],
                         'device_access_group_refused')
        self.send(phone, 'approve', {'id': secrets.token_hex(32), 'code': offer['code']}, 403)
        self.counter += 301
        self.send(kiosk, 'poll', {'id': offer['id']}, 410)
        self.send(phone, 'review', {'code': offer['code']}, 403)
        self.send(phone, 'review', {'code': offer['code']}, 403)
        for _ in range(7):
            self.send(phone, 'review', {'code': '9999999999'}, 403)
        self.send(phone, 'review', {'code': '9999999999'}, 429)

    def test_native_sign_in_rejects_unverified_transport_and_browser_proof(self):
        native = self.maintenance.test_client()
        good = {'credential': self.creds['screen-windows']}
        bad = native.post(PATH + 'native', json=good,
                          base_url=fixture.MAINTENANCE_ORIGIN.replace('https:', 'http:'))
        self.assertEqual(bad.status_code, 403)
        wrong = native.post(PATH + 'native', json=good, base_url=fixture.MAINTENANCE_ORIGIN,
                            headers={'Origin': fixture.MAINTENANCE_ORIGIN})
        self.assertEqual(wrong.status_code, 403)
        self.assertEqual(
            self.content.test_client().post('/service/v1/device-access', json=good,
                                            base_url=fixture.CONTENT_ORIGIN).status_code, 403)
        no_csrf = native.post(PATH + 'attach', json={'voucher': secrets.token_hex(32)},
                              base_url=fixture.MAINTENANCE_ORIGIN)
        self.assertEqual(no_csrf.status_code, 403)
        voucher = self.maintenance.test_client().post(
            PATH + 'native', json=good, base_url=fixture.MAINTENANCE_ORIGIN).get_json()['voucher']
        self.counter += 61
        self.send(self.maintenance.test_client(), 'attach', {'voucher': voucher}, 410)
