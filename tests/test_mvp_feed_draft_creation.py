"""Verify the authenticated feed-create wire over a disposable Content workspace."""

from concurrent.futures import ThreadPoolExecutor
import secrets
from threading import Barrier

from kiosk.delivery.protocol import sha
from kiosk.publication.feed_uploads import FeedUploads
from kiosk.publication.workspace import Workspace
from kiosk.trust.crypto import generate_private_key
from tests import test_stage6_server_release as fixture


class FeedDraftCreationTests(fixture.Stage6ServerReleaseFixture):
    def setUp(self):
        super().setUp()
        self.workspace.mvp_feed = True
        uploads = FeedUploads(self.workspace, self.content.config['PRIVATE_UPLOAD_DIR'],
                              self.content.config['PUBLIC_UPLOAD_DIR'])
        self.content.extensions['feed_uploads'] = uploads
        self.addCleanup(uploads.worker.shutdown)
        self.secret = self.workspace.create_service_session(fixture.ADMIN, self._chain())

    def post(self, *, secret=None, **body):
        secret = secret or self.secret
        return self._service('POST', '/service/v1/feed/draft',
                             dict(body, secret=secret), secret)

    def creation(self, title='New draft', **extra):
        return dict(identity=None, expected_version=0, public_name='Staff member',
                    request_id=secrets.token_hex(16),
                    payload=dict(fixture.event_payload(title, 0), gallery=[], video=None)) | extra

    def new_session(self, user_id):
        key = generate_private_key()
        chain, _, _ = self._root_grant(key, user_id)
        return self.workspace.create_service_session(user_id, chain)

    def test_concurrent_retries_and_independent_creators_are_atomic(self):
        second = self.new_session('another-editor')
        first_request = self.creation('First editor')
        other_request = self.creation('Other editor', request_id=first_request['request_id'])
        barrier = Barrier(4)

        def send(item):
            owner, payload = item
            barrier.wait(timeout=10)
            response = self.post(secret=owner, **payload)
            self.assertEqual(response.status_code, 200, response.get_json())
            return response.get_json()

        with ThreadPoolExecutor(max_workers=4) as workers:
            first, retry, other, other_retry = workers.map(send, (
                (self.secret, first_request), (self.secret, first_request),
                (second, other_request), (second, other_request)))
        self.assertEqual(first, retry)
        self.assertEqual(other, other_retry)
        self.assertEqual({first['identity'], other['identity']}, {'1', '2'})
        self.assertEqual(first['version_number'], 1)
        self.assertEqual(other['version_number'], 1)
        with self.workspace.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM feed_create_requests').fetchone()[0], 2)
            self.assertEqual(db.execute('SELECT count(*) FROM revisions').fetchone()[0], 2)
            for created, account in ((first, fixture.ADMIN), (other, 'another-editor')):
                row = db.execute('SELECT * FROM objects WHERE id=?', (created['identity'],)).fetchone()
                self.assertEqual((row['author'], row['ready'], row['published_version']),
                                 (account, 0, 0))

    def test_exact_retry_survives_session_change_and_media_metadata_removal(self):
        body = self.creation()
        name = '1' * 32 + '.png'
        body['payload']['gallery'] = ['/static/uploads/mvp/' + name]
        refused = self.post(**body)
        self.assertEqual((refused.status_code, refused.get_json()['error']), (409, 'media_not_ready'))
        with self.workspace.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM feed_create_requests').fetchone()[0], 0)
            db.execute("INSERT INTO feed_uploads VALUES (?,?,'image',1,1,'ready',?,?,NULL,?)",
                       ('1' * 32, fixture.ADMIN, self.now + 3600, name, '2' * 64))
        created = self.post(**body).get_json()
        self.assertEqual(created, {'identity': '1', 'version_number': 1})
        with self.workspace.db() as db:
            db.execute('DELETE FROM feed_uploads WHERE name=?', (name,))
        self.workspace = Workspace(self.workspace.path, self.workspace.root_spki,
                                   self.workspace.group_id, self.workspace.origin,
                                   stage6_pages=True, mvp_feed=True)
        self.content.extensions['roaming_workspace'] = self.workspace
        again = self.workspace.create_service_session(fixture.ADMIN, self._chain())
        self.assertEqual(self.post(secret=again, **dict(body, public_name='Renamed staff')).get_json(), created)
        changed = dict(body, payload=dict(body['payload'], title='Different content'))
        refused = self.post(secret=again, **changed)
        self.assertEqual((refused.status_code, refused.get_json()['error']),
                         (409, 'draft_request_conflict'))
        with self.workspace.db() as db:
            db.execute('UPDATE sessions SET revoked=1 WHERE id=?', (sha(again.encode()),))
        revoked = self.post(secret=again, **body)
        self.assertEqual((revoked.status_code, revoked.get_json()['error']), (401, 'session_expired'))

    def test_legacy_save_and_numeric_id_range_still_work(self):
        existing = dict(identity='7', expected_version=0, public_name='Legacy author',
                        payload=self.creation('Legacy post')['payload'])
        self.assertEqual(self.post(**existing).get_json(), {'version_number': 1})
        created = self.post(**self.creation()).get_json()
        self.assertEqual(created, {'identity': '8', 'version_number': 1})
        edited = dict(existing, identity=created['identity'], expected_version=1)
        self.assertEqual(self.post(**edited).get_json(), {'version_number': 2})
        self.assertEqual(self.post(**dict(existing, identity=str(2**31 - 1))).get_json(),
                         {'version_number': 1})
        self.assertEqual(self.post(**self.creation()).get_json(), {'identity': '1', 'version_number': 1})

    def test_invalid_operation_identity_or_token_does_not_allocate(self):
        for invalid in (
                {'request_id': 'A' * 32}, {'request_id': None}, {'expected_version': False},
                {'expected_version': 1}, {'identity': '1'}):
            with self.subTest(invalid=invalid):
                refused = self.post(**self.creation(**invalid))
                self.assertEqual((refused.status_code, refused.get_json()['error']),
                                 (400, 'invalid_draft_request'))
        with self.workspace.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM objects').fetchone()[0], 0)
