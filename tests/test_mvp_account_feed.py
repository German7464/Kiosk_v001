"""Account publishing over the real Content wire with disposable site state."""

from kiosk.delivery.protocol import decode, encode
from kiosk.maintenance import accounts, permissions, sessions
from kiosk.maintenance.content import ContentClient
from kiosk.publication import authority as publisher_authority
from kiosk.publication.feed_uploads import FeedUploads
from tests import test_stage6_server_release as fixture


STAFF = 'account-feed-employee'
OTHER = 'account-feed-other'


class FeedWire(fixture.InProcessContent):
    feed = ContentClient.feed
    drafts = ContentClient.drafts

    def _request(self, method, path, payload=None, *, headers=None, binary=False, limit=None):
        secret = (headers or {}).get('X-Kiosk-Content-Session')
        response = self._call(method, path, payload, secret)
        return response.data if binary else response.get_json()


class AccountFeedTests(fixture.Stage6ServerReleaseFixture):
    def setUp(self):
        super().setUp()
        self.maintenance.config.update(MVP_FEED=True, MVP_ACCOUNT_PUBLISHING=True)
        self.workspace.mvp_feed = True
        self.devices = self._devices()
        uploads = FeedUploads(self.workspace, self.content.config['PRIVATE_UPLOAD_DIR'],
                              self.content.config['PUBLIC_UPLOAD_DIR'])
        self.content.extensions['feed_uploads'] = uploads
        self.addCleanup(uploads.worker.shutdown)
        self.inprocess = FeedWire(self)
        self.maintenance.extensions['maintenance_content'] = self.inprocess
        with self.store.connection() as db:
            for user in (STAFF, OTHER):
                accounts.create_user(db, user, fixture.PASSWORD, now=self.now)
        self.admin, self.admin_csrf = self._browser()
        self._ok(self._post(self.admin, self.admin_csrf, '/api/feed/configure', {}))

    def _post(self, browser, csrf, path, value, *, origin=fixture.MAINTENANCE_ORIGIN):
        return browser.post(path, json=value, base_url=fixture.MAINTENANCE_ORIGIN,
                            headers={'X-CSRF-Token': csrf, 'Origin': origin})

    def _ok(self, response):
        self.assertEqual(response.status_code, 200, response.get_json())
        return response.get_json()

    def _employee(self, user=STAFF):
        browser = self.maintenance.test_client()
        state = self._ok(browser.get('/api/state', base_url=fixture.MAINTENANCE_ORIGIN))
        login = self._ok(self._post(browser, state['csrf'], '/api/login',
                                    {'user': user, 'password': fixture.PASSWORD}))
        self.assertFalse(login['trusted'])
        return browser, login['csrf']

    def _grant(self, user=STAFF):
        return self._ok(self._post(self.admin, self.admin_csrf, '/api/feed/publishers',
                                   {'user': user, 'confirm': True}))

    def _draft(self, browser, csrf, title, *, expected_version=0):
        payload = dict(fixture.event_payload(title, 1), gallery=[], video=None)
        return self._post(browser, csrf, '/api/feed/draft', {
            'identity': '1', 'expected_version': expected_version, 'payload': payload,
        })

    def _save_ready(self, browser, csrf, title, *, expected_version=0):
        version = self._ok(self._draft(browser, csrf, title, expected_version=expected_version))['version_number']
        self._ok(self._post(browser, csrf, '/api/feed/ready', {'identity': '1', 'version': version}))
        return version

    def _review(self, browser, csrf):
        return self._ok(self._post(browser, csrf, '/api/page/review', {'parents': []}))['id']

    def _publish(self, browser, csrf, identity, *, confirm=True, **options):
        return self._post(browser, csrf, '/api/page/publish', {'id': identity, 'confirm': confirm}, **options)

    def _commits(self):
        with self.state.connection(write=False) as db:
            return db.execute('SELECT count(*) FROM page_plan_commits').fetchone()[0]

    def test_explicit_grant_same_account_session_and_exact_retry(self):
        browser, csrf = self._employee()
        other, other_csrf = self._employee(OTHER)
        self.assertEqual(self._draft(browser, csrf, 'Refused').status_code, 403)
        grant = {'user': STAFF, 'confirm': True}
        path = '/api/feed/publishers'
        self.assertEqual(self._post(other, other_csrf, path, grant).status_code, 403)
        self.assertEqual(self._post(self.admin, '0' * 64, path, grant).status_code, 403)
        self.assertEqual(self._post(self.admin, self.admin_csrf, path, grant,
                                    origin='https://other.invalid:32443').status_code, 403)
        unconfirmed = self._post(self.admin, self.admin_csrf, path, dict(grant, confirm=False))
        self.assertEqual((unconfirmed.status_code, unconfirmed.get_json()['error']),
                         (400, 'explicit_enrollment_required'))
        self._grant()
        self.assertEqual(self._draft(other, other_csrf, 'Refused').status_code, 403)
        self._save_ready(browser, csrf, 'Account publication')
        posts = self._ok(browser.get('/api/feed/posts', base_url=fixture.MAINTENANCE_ORIGIN))['objects']
        self.assertEqual([(post['id'], post['payload']['title']) for post in posts], [('1', 'Account publication')])
        self.assertEqual(self._post(browser, csrf, '/api/page/review', {'parents': []},
                                    origin='https://other.invalid:32443').status_code, 403)
        identity = self._review(browser, csrf)
        second, second_csrf = self._employee()
        third, third_csrf = self._employee()
        for independent, independent_csrf in ((second, second_csrf), (third, third_csrf)):
            self.assertEqual(self._publish(independent, independent_csrf, identity).status_code, 403)
        self.assertEqual(self._publish(browser, csrf, identity,
                                       origin='https://other.invalid:32443').status_code, 403)
        unconfirmed = self._publish(browser, csrf, identity, confirm=False)
        self.assertEqual((unconfirmed.status_code, unconfirmed.get_json()['error']),
                         (400, 'explicit_publish_required'))
        self.assertEqual(self._commits(), 0)
        released = self._ok(self._publish(browser, csrf, identity))
        self.assertEqual(released['state'], 'committed')
        distribution = released['distribution']
        self.assertEqual((distribution['generation'], distribution['targets']), (1, 2))
        self.assertEqual(self._ok(self._publish(browser, csrf, identity))['distribution'], distribution)
        third_state = self._ok(third.get('/api/state', base_url=fixture.MAINTENANCE_ORIGIN))
        self.assertTrue(third_state['account_feed_publish'])
        idle = self.store.now() + 60
        with self.store.connection() as db:
            db.execute('UPDATE sessions SET idle_deadline=? WHERE user_id=?', (idle, STAFF))
        response = browser.get('/api/page/distribution', base_url=fixture.MAINTENANCE_ORIGIN)
        status = self._ok(response)['activation']
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        with self.store.connection(write=False) as db:
            self.assertEqual({row[0] for row in db.execute('SELECT idle_deadline FROM sessions WHERE user_id=?',
                                                          (STAFF,))}, {idle})
        self.assertEqual(status['plan_id'], distribution['plan_id'])
        self.assertEqual({target['device_id'] for target in status['target_status']}, set(self.devices))
        self.assertEqual(status['activated'], 0)
        self.assertEqual(self._commits(), 1)
        with self.state.connection(write=False) as db:
            proof = decode(bytes(db.execute('SELECT body FROM page_publisher_proofs LIMIT 1').fetchone()[0]))
            self.assertEqual(set(row[0] for row in db.execute('SELECT device_id FROM page_assignments')),
                             set(self.devices))
        plan, _ = publisher_authority.page_approval(
            proof['approval'], proof['chain'], proof['policy'], self.authority.root,
            fixture.GROUP, fixture.CONTENT_ORIGIN, self.workspace.now(),
            ancestry=proof['ancestry'])
        self.assertEqual((plan['user_id'], plan['group_id'], plan['id']),
                         (STAFF, fixture.GROUP, distribution['plan_id']))
        version = 1
        for generation, independent, independent_csrf in ((2, second, second_csrf), (3, third, third_csrf)):
            version = self._save_ready(independent, independent_csrf, f'Post revision {generation}',
                                       expected_version=version)
            review = self._review(independent, independent_csrf)
            result = self._ok(self._publish(independent, independent_csrf, review))
            self.assertEqual(result['distribution']['generation'], generation)
        self.assertEqual(self._commits(), 3)

    def test_changed_draft_requests_new_review_and_blocking_ends_confirmation(self):
        self._grant()
        first, first_csrf = self._employee()
        second, second_csrf = self._employee()
        version = self._save_ready(first, first_csrf, 'First review')
        stale = self._review(first, first_csrf)
        self._save_ready(second, second_csrf, 'New review', expected_version=version)
        fresh = self._review(second, second_csrf)
        self.assertEqual(self._publish(first, first_csrf, stale).status_code, 409)
        self.assertEqual(self._commits(), 0)
        self._ok(self._post(self.admin, self.admin_csrf, '/api/users/block', {'user': STAFF}))
        self.assertIn(self._publish(second, second_csrf, fresh).status_code, (401, 403))
        self.assertEqual(self._commits(), 0)

    def test_same_plan_in_two_reviews_reuses_exact_approval_after_lost_reply(self):
        self._grant()
        first, first_csrf = self._employee()
        second, second_csrf = self._employee()
        self._save_ready(first, first_csrf, 'Shared exact plan')
        # Freeze only Content time so both preparations have the exact same
        # issuance even when the real two browser requests cross a second.
        issued = self.authority.now()
        self.workspace.clock = lambda: issued
        one = self._review(first, first_csrf)
        two = self._review(second, second_csrf)
        self.assertNotEqual(one, two)
        with self.store.connection(write=False) as db:
            plans = list(db.execute('SELECT DISTINCT plan_id FROM reviews WHERE id IN (?, ?)', (one, two)))
        self.assertEqual(len(plans), 1)
        plan_id = plans[0]['plan_id']

        self.inprocess.fail_after_commit = True
        lost = self._publish(first, first_csrf, one)
        self.assertEqual((lost.status_code, lost.get_json()['error']), (502, 'content_unavailable'))
        self.assertEqual(self._commits(), 1)
        self.assertEqual(self._publish(second, second_csrf, one).status_code, 403)
        distribution = self._ok(self._publish(second, second_csrf, two))['distribution']
        self.assertEqual((distribution['plan_id'], distribution['generation']), (plan_id, 1))
        self.assertEqual(self._ok(self._publish(first, first_csrf, one))['distribution'], distribution)
        self.assertEqual(self._commits(), 1)
        with self.store.connection(write=False) as db:
            rows = db.execute('SELECT state, approval, receipt FROM reviews WHERE id IN (?, ?)', (one, two)).fetchall()
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(row['state'] == 'committed' for row in rows))
        self.assertEqual(rows[0]['approval'], rows[1]['approval'])
        self.assertEqual(rows[0]['receipt'], rows[1]['receipt'])
        with self.state.connection(write=False) as db:
            receipt = decode(bytes(db.execute('SELECT body FROM page_acceptance_receipts WHERE plan_id=?',
                                              (plan_id,)).fetchone()[0]))
        self.assertEqual(decode(bytes(rows[0]['receipt']))['receipt'], receipt)

    def test_terminated_administrator_cannot_grant_after_content_lookup(self):
        original_targets = self.inprocess.page_targets

        def terminate_during_lookup(secret):
            targets = original_targets(secret)
            with self.store.connection() as db:
                admin_id = db.execute('SELECT id FROM sessions WHERE user_id=? AND state=?',
                                      (fixture.ADMIN, 'active')).fetchone()['id']
                sessions.terminate(self.store, db, fixture.ADMIN, admin_id)
            return targets

        self.inprocess.page_targets = terminate_during_lookup
        response = self._post(self.admin, self.admin_csrf, '/api/feed/publishers',
                              {'user': STAFF, 'confirm': True})
        self.assertEqual(response.status_code, 401, response.get_json())
        with self.store.connection(write=False) as db:
            self.assertNotIn(permissions.CONTENT_PUBLISH, permissions.permissions_for(db, STAFF, fixture.GROUP))
            self.assertIsNone(self.authority.scope(db, STAFF))

    def test_account_feed_grant_does_not_replace_shared_pages_authority(self):
        self._grant()
        browser, csrf = self._employee()
        state = self._ok(browser.get('/api/state', base_url=fixture.MAINTENANCE_ORIGIN))
        self._ok(self._post(self.admin, self.admin_csrf, '/api/terminal/approve', {
            'terminal': state['terminal'], 'name': 'Fixture approved terminal',
            'users': [STAFF], 'groups': [fixture.GROUP],
        }))
        self._ok(self._post(browser, csrf, '/api/logout', {}))
        fresh = self._ok(browser.get('/api/state', base_url=fixture.MAINTENANCE_ORIGIN))
        login = self._ok(self._post(browser, fresh['csrf'], '/api/login',
                                    {'user': STAFF, 'password': fixture.PASSWORD}))
        self.assertTrue(login['trusted'])
        refused = browser.get('/editor/pages/objects', base_url=fixture.MAINTENANCE_ORIGIN)
        self.assertEqual((refused.status_code, refused.get_json()['error']),
                         (403, 'feed_editor_scope_required'))
        self.assertEqual(self._save_ready(browser, login['csrf'], 'Feed only'), 1)

    def test_feed_enrollment_does_not_make_team_permissions_permanent(self):
        team, other_group = 'fixture-other-publishers', 'fixture-other-group'
        with self.store.connection() as db:
            db.execute("UPDATE grants SET groups=? WHERE subject_type='user' "
                       "AND subject_id=? AND bundle='system-administrator'",
                       (encode(sorted([fixture.GROUP, other_group])), fixture.ADMIN))
            accounts.add_team(db, team, 'Publisher team', self.now)
            permissions.assign(db, fixture.ADMIN, 'team', team, 'publisher', [other_group], self.now)
            accounts.add_membership(db, fixture.ADMIN, team, STAFF, self.now)
            self.assertIn(permissions.CONTENT_PUBLISH, permissions.permissions_for(db, STAFF, other_group))
        self._grant()
        with self.store.connection() as db:
            accounts.remove_membership(db, fixture.ADMIN, team, STAFF, self.now)
            self.assertNotIn(permissions.CONTENT_PUBLISH, permissions.permissions_for(db, STAFF, other_group))
            self.assertIn(permissions.CONTENT_PUBLISH, permissions.permissions_for(db, STAFF, fixture.GROUP))

    def test_account_review_refuses_unrelated_ready_pages(self):
        self._grant()
        employee, csrf = self._employee()
        self._save_ready(employee, csrf, 'Feed draft')
        self.secret = self.workspace.create_service_session(fixture.ADMIN, self._chain())
        unrelated = fixture.object_id('dataset', 99)
        self._save_page(unrelated, {'schema': 1, 'name': 'Independent Pages dataset',
                                    'module': 'events', 'events': []}, {})

        response = self._post(employee, csrf, '/api/page/review', {'parents': []})
        self.assertEqual((response.status_code, response.get_json()['error']),
                         (409, 'feed_release_includes_unrelated_pages'))
        self.assertEqual(self._commits(), 0)
        preserved = {item['id']: item for item in self.workspace.page_objects(self.secret)}[unrelated]
        self.assertEqual((preserved['published_version'], preserved['ready']), (0, True))

    def test_feature_disabled_keeps_native_only_publication(self):
        self.maintenance.config['MVP_ACCOUNT_PUBLISHING'] = False
        response = self._publish(self.admin, self.admin_csrf, '0' * 64)
        self.assertEqual((response.status_code, response.get_json()['error']),
                         (409, 'native_approval_required'))
        self.assertEqual(self._commits(), 0)
