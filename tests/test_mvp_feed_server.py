"""MVP opt-in over the live Flask/service wire in disposable storage."""
import base64
from io import BytesIO
from pathlib import Path
import time

from PIL import Image

from kiosk.delivery.protocol import decode
from kiosk.maintenance.content import ContentRefused
from kiosk.publication import page_release
from kiosk.publication.feed_uploads import CHUNK_BYTES, FeedUploads
from kiosk.delivery.feed_visitors import FeedVisitors
from tests import test_stage6_server_release as fixture


class MvpFeedJourney(fixture.Stage6ServerReleaseFixture):
    def test_signed_content_service_accepts_the_advertised_upload_chunk(self):
        self.workspace.mvp_feed = True
        uploads = FeedUploads(self.workspace, self.content.config['PRIVATE_UPLOAD_DIR'],
                              self.content.config['PUBLIC_UPLOAD_DIR'])
        self.content.extensions['feed_uploads'] = uploads
        self.addCleanup(uploads.worker.shutdown)
        secret = self.workspace.create_service_session(fixture.ADMIN, self._chain())
        route = '/service/v1/feed/uploads'
        setup = self._service('POST', route, {'secret': secret, 'kind': 'image', 'size': CHUNK_BYTES}, secret)
        self.assertEqual(setup.status_code, 200)
        declared = setup.get_json()
        self.assertEqual(declared['chunk_bytes'], CHUNK_BYTES)
        chunk = base64.b64encode(b'\x00' * declared['chunk_bytes']).decode('ascii')
        response = self._service('POST', route + '/' + declared['id'],
                                 {'secret': secret, 'offset': 0, 'data': chunk}, secret)
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(response.get_json(), {'received': declared['chunk_bytes']})

    def test_browser_languages_are_local_and_russian_is_the_default(self):
        self.workspace.mvp_feed = True
        self.maintenance.config['MVP_FEED'] = True
        first = self.content.test_client()
        second = self.content.test_client()
        path = '/admin/login'
        self.assertIn(b'<html lang="ru">', first.get(path).data)
        first.set_cookie('kiosk_mvp_language', 'en')
        self.assertIn(b'<html lang="en">', first.get(path).data)
        self.assertIn(b'<html lang="ru">', second.get(path).data)
        first.set_cookie('kiosk_mvp_language', 'de')
        self.assertIn(b'<html lang="ru">', first.get(path).data)
        maintenance = self.maintenance.test_client().get('/', base_url=fixture.MAINTENANCE_ORIGIN)
        self.assertIn(b'<html lang="ru">', maintenance.data)
        self.assertIn(b'/static/mvp_language.js', maintenance.data)

    def test_signed_feed_keeps_published_post_while_an_edit_is_pending(self):
        devices = self._devices()
        self.workspace.mvp_feed = True
        self.secret = self.workspace.create_service_session(fixture.ADMIN, self._chain())
        workspace, secret = self.workspace, self.secret

        def save(identity, version, title, order):
            payload = dict(fixture.event_payload(title, order), gallery=[], video=None)
            return workspace.save_feed(secret, identity, version, payload, 'Test')

        def approve(candidate):
            document = candidate['document']
            signed, receipt = self._sign(document, candidate['targets'])
            return self._approve(document, signed, receipt)

        workspace.configure_feed(secret, list(devices))
        workspace.feed_ready(secret, '1', save('1', 0, 'Published A', 1))
        self.assertEqual(approve(self._prepare()).status_code, 200)
        save('1', 1, 'Working A', 1)
        workspace.feed_ready(secret, '2', save('2', 0, 'Ready B', 2))
        plan = workspace.page_plan(secret)
        self.assertIn(page_release.FEED_DATASET, {item['id'] for item in plan['included']})

        # Reconfiguring targets must use the same event pins as marking ready.
        workspace.configure_feed(secret, list(devices))
        before_edit = self._prepare()
        save('1', 2, 'Updated working A', 1)
        refused = approve(before_edit)
        self.assertEqual(refused.status_code, 409)
        self.assertEqual(refused.get_json()['error'], 'prepared_revision_changed')

        next_release = self._prepare()
        document = next_release['document']
        for value in self._files(document).values():
            payload = decode(value['package'][page_release.PAGE_ENTRYPOINT])
            self.assertEqual([item['title'] for item in payload['events']], ['Published A', 'Ready B'])
        result = approve(next_release)
        self.assertEqual(result.status_code, 200, result.get_data(as_text=True))
        self.assertEqual(result.get_json()['distribution']['generation'], 2)
        drafts = {item['id']: item for item in workspace.objects(secret)}
        self.assertEqual(drafts['1']['payload']['title'], 'Updated working A')
        self.assertEqual(drafts['1']['published_version'], 1)
        self.assertFalse(drafts['1']['ready'])

    def test_feed_from_draft_through_signed_delivery(self):
        secrets_map = self._devices()
        self.workspace.mvp_feed = True
        self.maintenance.config['MVP_FEED'] = True
        uploads = FeedUploads(self.workspace, self.content.config['PRIVATE_UPLOAD_DIR'],
                              self.content.config['PUBLIC_UPLOAD_DIR'])
        self.content.extensions['feed_uploads'] = uploads
        self.content.extensions['feed_visitors'] = FeedVisitors(self.root / 'visitors.sqlite')
        self.addCleanup(uploads.worker.shutdown)
        self.secret = self.workspace.create_service_session(fixture.ADMIN, self._chain())

        def signed_content_feed(operation, secret, *, payload=None, identity=None):
            route = '/service/v1/feed/'
            method, value = 'POST', dict(payload or {}, secret=secret)
            if operation in ('configure', 'draft', 'ready', 'uploads'):
                route += operation
            elif operation in ('write', 'finish', 'status'):
                route += 'uploads/' + identity
                if operation == 'finish':
                    route += '/finish'
                if operation == 'status':
                    method, value = 'GET', None
            elif operation == 'inbox':
                route += 'inbox'
                method, value = 'GET', None
            else:
                raise AssertionError(operation)
            response = self._service(method, route, value, secret)
            if response.status_code != 200:
                raise ContentRefused(response.get_json()['error'], response.status_code)
            return response.get_json()

        self.inprocess.feed = signed_content_feed
        browser, csrf = self._browser()
        origin = fixture.MAINTENANCE_ORIGIN
        headers = {'X-CSRF-Token': csrf}

        def post(path, value):
            response = browser.post(path, json=value, headers=headers, base_url=origin)
            self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
            return response.get_json()

        self.assertIn('Лента', browser.get('/?kiosk_app=publication-v1', base_url=origin).get_data(as_text=True))
        post('/api/feed/configure', {})
        gallery = []
        for color in ((1, 2, 3, 0), (12, 34, 56, 255)):
            image = BytesIO()
            Image.new('RGBA', (8, 8), color).save(image, 'PNG')
            raw = image.getvalue()
            setup = post('/api/feed/uploads', {'kind': 'image', 'size': len(raw)})
            url = '/api/feed/uploads/' + setup['id']
            response = browser.post(url, data=raw, headers=dict(headers, **{'X-Kiosk-Offset': '0'}),
                                    base_url=origin, content_type='application/octet-stream')
            self.assertEqual(response.status_code, 200)
            value = post(url + '/finish', {})
            for _ in range(100):
                if value['state'] != 'processing':
                    break
                time.sleep(.025)
                value = browser.get(url, base_url=origin).get_json()
            self.assertEqual(value['state'], 'ready', value)
            gallery.append(value['path'])
        self._save_event('1', fixture.event_payload('Legacy post', 2))
        edit = fixture.event_payload('Fresh marker', 1)
        edit.update(gallery=list(reversed(gallery)), video=None)
        post('/api/feed/draft', {'identity': '2', 'expected_version': 0, 'payload': edit})
        with self.state.connection(write=False) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM page_assignments').fetchone()[0], 0)
        post('/api/feed/ready', {'identity': '2', 'version': 1})
        candidate = self._prepare()
        document = candidate['document']
        inventory = self._files(document)
        previews = []
        for target in document['targets']:
            files = inventory[target['device_id']]['package']
            self.assertEqual(decode(files['manifest.json'])['resource_contract'], 2)
            content = decode(files[page_release.PAGE_ENTRYPOINT])
            self.assertEqual(content['feed_version'], 1)
            self.assertEqual(content['events'][0]['title'], 'Fresh marker')
            self.assertNotEqual(content['events'][0]['author_name'], None)
            self.assertEqual(content['events'][0]['gallery'], list(reversed(gallery)))
            self.assertIsNone(content['events'][1]['author_name'])
            previews.append(content['events'])
        self.assertEqual(previews[0], previews[1])
        for target in document['targets']:
            device = target['device_id']
            pack = inventory[device]
            bad = dict(pack['package'])
            bad[gallery[0][1:]] += b'-tampered'
            with self.assertRaises(page_release.PageReleaseError):
                page_release.verify_inventory(target['metadata']['publication'], dict(pack, package=bad))

        signed, receipt = self._sign(document, candidate['targets'])
        response = self._approve(document, signed, receipt)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        kiosk = next(item for item in document['targets'] if item['configuration']['mode'] == 'kiosk')
        package = kiosk['metadata']['publication']['package_id']
        bearer = secrets_map[kiosk['device_id']]

        def visit(action, data, secret=bearer):
            return self._device('POST', '/api/v2/feed/' + action, secret,
                                {'package': package, 'payload': dict(data, session='f' * 32)})

        like = dict(request_id='a' * 32, post_id='2', liked=True)
        self.assertEqual(visit('react', like).get_json(), {'liked': True})
        self.assertEqual(visit('react', dict(like, request_id='b' * 32, liked=False)).get_json(), {'liked': False})
        self.assertEqual(visit('react', dict(like, post_id='9')).status_code, 403)
        self.assertEqual(visit('react', like, secrets_map['screen-windows']).status_code, 403)
        message = dict(request_id='c' * 32, text='<test message>')
        self.assertEqual(visit('feedback', message).get_json(), {'accepted': True})
        self.assertEqual(visit('feedback', message).status_code, 200)
        self.assertEqual(visit('feedback', dict(message, text='different')).status_code, 409)
        inbox = browser.get('/api/feed/inbox', base_url=origin).get_json()['messages']
        self.assertEqual([item['text'] for item in inbox], ['<test message>'])
        self.assertNotIn('session', inbox[0])

        destination = Path(self.content.config['PUBLIC_UPLOAD_DIR']) / gallery[0].removeprefix('/static/uploads/')
        destination.write_bytes(b'changed after preparation')
        response = self._service('POST', '/service/v1/page/prepare',
                                 {'secret': self.secret, 'parents': []}, self.secret)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.get_json()['error'], 'prepared_media_changed')
