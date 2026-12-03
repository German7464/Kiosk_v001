"""Stage 6 in-app publication: scoped authority and native commit binding.

Synthetic two-target lab only, reusing the reviewed Content/Maintenance service
contract and the existing native ticket/open/package/approve wire. No retained
installation, physical lab, SSH/ADB, network or private data.
"""
import base64
import hashlib
import json
import secrets
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from kiosk.delivery.profiles import capability
from kiosk.delivery.protocol import PROFILE, encode, sha
from kiosk.display.cache import renderer_identity
from kiosk.maintenance import sessions
from kiosk.maintenance.content import ContentRefused
from kiosk.maintenance.setup import create_lab
from kiosk.publication import authority as publisher_authority, page_materialize
from kiosk.trust.crypto import generate_private_key, key_id, spki_der
from tools import publisher_authority as authority_admin
from tools.kiosk_maintenance_lab import content_application, maintenance_application
from tools.publisher_authority import load as load_authority
from tests.test_stage6_server_release import (
    ADMIN, CONTENT_ORIGIN, GROUP, MAINTENANCE_ORIGIN, PASSWORD, PNG,
    InProcessContent, event_payload, object_id)

STAFF = 'staff-publisher'
VIEWER = 'viewer-reader'
EDITOR = 'editor-drafter'
WRONG = 'wrong-group-publisher'
OTHER_GROUP = 'group-elsewhere'
TICKET_FIELDS = {'version', 'token', 'expires', 'content_origin',
                 'maintenance_origin', 'handoff'}


class _EditorContent(InProcessContent):
    """In-process Pages stand-in: release review plus the library identity shape."""

    def page_identity(self, secret):
        return {'user_id': 'editor-user', 'role': 'user'}

    def page_objects(self, secret):
        return []

    def save_draft(self, secret, identity, expected_version, payload, dependencies):
        return self._call('POST', '/service/v1/draft', dict(
            secret=secret, identity=identity, expected_version=expected_version,
            payload=payload, dependencies=dependencies)).get_json()

    def ready_draft(self, secret, identity, version):
        return self._call('POST', '/service/v1/draft/ready', dict(
            secret=secret, identity=identity, version=version)).get_json()

    def save_page(self, secret, identity, expected_version, payload, dependencies):
        return self._call('POST', '/service/v1/page/object', dict(
            secret=secret, identity=identity, expected_version=expected_version,
            payload=payload, dependencies=dependencies)).get_json()['version_number']


class InAppPublicationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / 'lab'
        self.created = create_lab(
            self.root, mode='combined', content_origin=CONTENT_ORIGIN,
            maintenance_origin=MAINTENANCE_ORIGIN, group_id=GROUP,
            admin_user=ADMIN, admin_password=PASSWORD)
        self.content = content_application(self.created['content_config'])
        self.maintenance = maintenance_application(self.created['maintenance_config'])
        self.workspace = self.content.extensions['roaming_workspace']
        self.workspace.stage6_pages = True
        self.state = self.content.extensions['device_delivery']
        self.store = self.maintenance.extensions['maintenance_store']
        self.authority = self.maintenance.extensions['maintenance_authority']
        self.inprocess = _EditorContent(self)
        self.maintenance.extensions['maintenance_content'] = self.inprocess
        self.now = int(time.time())
        self.upload = Path(self.content.config['PUBLIC_UPLOAD_DIR']) / 'notice.png'
        self.upload.parent.mkdir(parents=True, exist_ok=True)
        self.upload.write_bytes(PNG)

    def tearDown(self):
        self.temp.cleanup()

    # -- lab fixtures --------------------------------------------------------
    def _chain(self):
        with self.store.connection() as db:
            granted = self.authority.grant(db, ADMIN)
        return granted['chain']

    def _devices(self):
        pages_renderer = page_materialize.renderer_identity()['build_id']
        events_renderer = renderer_identity()
        self.state.save_profile('tv-profile', 'TV landscape', 'tv', 0, 'landscape')
        self.state.save_profile('kiosk-profile', 'Kiosk portrait', 'kiosk', 0, 'portrait')
        self.state.save_profile('extra-profile', 'Extra landscape', 'tv', 0, 'landscape')
        rows = {
            'screen-windows': ('tv-profile', secrets.token_hex(32), 'windows', ['tv']),
            'screen-android': ('kiosk-profile', secrets.token_hex(32), 'android', ['kiosk']),
        }
        with self.state.connection() as db:
            for device_id, (profile, secret, platform, modes) in rows.items():
                db.execute('INSERT INTO devices VALUES (?,?,?,?,?,0)',
                           (device_id, PROFILE, 'credential-' + device_id,
                            sha(bytes.fromhex(secret)), self.now + 86400))
                body = capability({
                    'version': 1, 'platform': platform, 'modes': modes,
                    'content': ['events'], 'resource_profile': PROFILE,
                    'renderer': events_renderer, 'pages_renderer': pages_renderer})
                db.execute('INSERT INTO device_capabilities VALUES (?,?)',
                           (device_id, encode(body)))
        self.state.select_profile('screen-windows', 'tv-profile')
        self.state.select_profile('screen-android', 'kiosk-profile')
        return {device_id: secret for device_id, (_, secret, _, _) in rows.items()}

    def _ready(self, identity, version):
        self.workspace.ready_page(self.secret, identity, version)

    def _save_page(self, identity, payload, dependencies):
        version = self.workspace.save_page(self.secret, identity, 0, payload, dependencies)
        self._ready(identity, version)
        return version

    def _save_event(self, identity, payload, ready=True):
        version = self.workspace.save(self.secret, identity, 0, payload, {})
        if ready:
            self.workspace.ready(self.secret, identity, version)
        return version

    def _graph(self):
        self.secret = self.workspace.create_service_session(ADMIN, self._chain())
        dataset, block = object_id('dataset'), object_id('block')
        layout_tv, layout_kiosk = object_id('layout', 1), object_id('layout', 2)
        page, profile = object_id('page'), object_id('profile')
        assign_w, assign_a = object_id('assignment', 1), object_id('assignment', 2)
        self._save_event('1001', event_payload('Notice', 1, ['/static/uploads/notice.png']))
        self._save_event('1002', event_payload('Working draft', 2), ready=False)
        self._save_event('1003', event_payload('Independent ready', 3, status='hidden'))
        self._save_page(dataset, {'schema': 1, 'name': 'Events', 'module': 'events',
                                  'events': ['1001']}, {'1001': 1})
        self._save_page(block, {'schema': 1, 'name': 'Cards', 'dataset': dataset,
                                'tags': [], 'limit': 3, 'appearance': 'cards'},
                        {dataset: 1})
        self._save_page(layout_tv, {'schema': 1, 'target': 'tv-landscape', 'columns': 4,
                                    'rows': 3, 'placements': [
                                        {'block': block, 'x': 0, 'y': 0, 'w': 2, 'h': 3}]},
                        {block: 1})
        self._save_page(layout_kiosk, {'schema': 1, 'target': 'kiosk-portrait', 'columns': 2,
                                       'rows': 4, 'placements': [
                                           {'block': block, 'x': 0, 'y': 0, 'w': 2, 'h': 2}]},
                        {block: 1})
        self._save_page(page, {'schema': 1, 'name': 'Notice board', 'order': 0,
                               'layouts': {'tv-landscape': layout_tv,
                                           'kiosk-portrait': layout_kiosk},
                               'fallback': 'tv-landscape'}, {layout_tv: 1, layout_kiosk: 1})
        self._save_page(profile, {'schema': 1, 'name': 'Shared', 'selection': {
            'pages': [page], 'start_page': page, 'transition_seconds': 15}}, {page: 1})
        self._save_page(assign_w, {'schema': 1, 'device': 'screen-windows',
                                   'profile': profile, 'selection': None}, {profile: 1})
        self._save_page(assign_a, {'schema': 1, 'device': 'screen-android',
                                   'profile': profile, 'selection': None}, {profile: 1})

    # -- content/Maintenance helpers ----------------------------------------
    def _service(self, method, path, payload=None, session=None):
        import hashlib as _hashlib
        import hmac as _hmac
        config = self.content.config['MAINTENANCE_SERVICE']
        body = b'' if payload is None else encode(payload)
        stamp = str(int(time.time()))
        nonce = secrets.token_hex(32)
        digest = sha(body)
        message = '\n'.join((config['service_id'], method, path, stamp, nonce, digest))
        headers = {
            'X-Kiosk-Service-Id': config['service_id'], 'X-Kiosk-Time': stamp,
            'X-Kiosk-Nonce': nonce, 'X-Kiosk-Body-SHA256': digest,
            'X-Kiosk-Signature': _hmac.new(config['secret'].encode(),
                                           message.encode(), _hashlib.sha256).hexdigest(),
        }
        if session:
            headers['X-Kiosk-Content-Session'] = session
        if payload is not None:
            headers['Content-Type'] = 'application/json'
        return self.content.test_client().open(
            path, method=method, data=body or None, headers=headers,
            base_url=CONTENT_ORIGIN)

    def _login(self, user=ADMIN):
        client = self.maintenance.test_client()
        state = client.get('/api/state', base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(state.status_code, 200, state.get_data(as_text=True))
        login = client.post('/api/login', json={'user': user, 'password': PASSWORD},
                            headers={'X-CSRF-Token': state.get_json()['csrf']},
                            base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(login.status_code, 200, login.get_data(as_text=True))
        value = login.get_json()
        return client, value['csrf'], value['trusted']

    def _admin(self):
        client, csrf, trusted = self._login(ADMIN)
        self.assertTrue(trusted)
        return client, csrf

    def _make_user(self, admin, csrf, user, bundle, groups=(GROUP,)):
        created = admin.post('/api/users',
                             json={'user': user, 'password': PASSWORD, 'role': 'user'},
                             headers={'X-CSRF-Token': csrf},
                             base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(created.status_code, 200, created.get_data(as_text=True))
        if bundle is not None:
            granted = admin.post('/api/grants',
                                 json={'subject_type': 'user', 'subject': user,
                                       'bundle': bundle, 'groups': list(groups)},
                                 headers={'X-CSRF-Token': csrf},
                                 base_url=MAINTENANCE_ORIGIN)
            self.assertEqual(granted.status_code, 200, granted.get_data(as_text=True))

    def _trust(self, client, csrf, user):
        state = client.get('/api/state', base_url=MAINTENANCE_ORIGIN).get_json()
        with self.store.connection() as db:
            sessions.approve_terminal(db, None, state['terminal'], 'Desk', [user],
                                      [GROUP], now=self.now)
        login = client.post('/api/login', json={'user': user, 'password': PASSWORD},
                            headers={'X-CSRF-Token': csrf},
                            base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(login.status_code, 200, login.get_data(as_text=True))
        self.assertTrue(login.get_json()['trusted'])
        return login.get_json()['csrf']

    def _state(self, client):
        response = client.get('/api/state', base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        return response.get_json()

    def _ticket(self, client, csrf, expected=200, parents=None):
        response = client.post('/api/page/native-ticket',
                               json={'parents': list(parents or [])},
                               headers={'X-CSRF-Token': csrf},
                               base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(response.status_code, expected, response.get_data(as_text=True))
        return response

    def _editor_ticket(self, client, csrf, expected=200):
        response = client.post('/api/page/editor/ticket', json={},
                               headers={'X-CSRF-Token': csrf},
                               base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(response.status_code, expected, response.get_data(as_text=True))
        return response

    def _editor_open(self, token, native_key, chain, *, kind='page-editor-open',
                     purpose='pages-editor'):
        value = {'purpose': purpose,
                 'token_sha256': hashlib.sha256(token.encode('ascii')).hexdigest(),
                 'maintenance_origin': MAINTENANCE_ORIGIN,
                 'content_origin': CONTENT_ORIGIN}
        approval = publisher_authority.signed(native_key, kind, value)
        return self._native_call('POST', '/api/page/editor/open', token,
                                 {'approval': approval, 'chain': chain})

    def _native_call(self, method, path, token, payload=None):
        headers = {'Authorization': 'Bearer ' + token}
        data = None if payload is None else encode(payload)
        if payload is not None:
            headers['Content-Type'] = 'application/json'
        return self.maintenance.test_client().open(
            path, method=method, data=data, headers=headers,
            base_url=MAINTENANCE_ORIGIN)

    def _root_grant(self, native_key, user_id=ADMIN, role=None):
        root = Path(self.created['root'])
        password = (root / 'authority-password.txt').read_text(encoding='utf-8').strip()
        root_key, public, policy = load_authority(root / 'authority', password,
                                                   self.workspace.now())
        grant = dict(group_id=GROUP, origin=CONTENT_ORIGIN, user_id=user_id,
                     role=role or ('administrator' if user_id == ADMIN else 'user'),
                     device_key=base64.b64encode(spki_der(native_key)).decode('ascii'),
                     issued=self.workspace.now(), expires=policy['expires'],
                     can_delegate=False)
        return [publisher_authority.signed(root_key, 'device', grant)], public, policy

    def _native_open(self, token, native_key, chain):
        value = {'token_sha256': hashlib.sha256(token.encode('ascii')).hexdigest(),
                 'content_origin': CONTENT_ORIGIN,
                 'maintenance_origin': MAINTENANCE_ORIGIN}
        approval = publisher_authority.signed(native_key, 'page-review-open', value)
        response = self._native_call('POST', '/api/page/native/open', token,
                                     {'approval': approval, 'chain': chain})
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        return response.get_json()['document']

    def _revoke_device(self, device_id):
        root = Path(self.created['root'])
        password = (root / 'authority-password.txt').read_text(encoding='utf-8').strip()
        envelope = authority_admin.revoke(root / 'authority', password, device_id,
                                          self.workspace.now())
        value = publisher_authority.verified(envelope, self.authority.root, 'policy')
        with self.store.connection() as db:
            db.execute('UPDATE publisher_policy SET version=?, envelope=?',
                       (value['version'], encode(envelope)))

    def _plan_commits(self):
        with self.state.connection(write=False) as db:
            return db.execute('SELECT COUNT(*) FROM page_plan_commits').fetchone()[0]

    # -- tests ---------------------------------------------------------------
    def test_staff_and_admin_receive_identical_scoped_ticket_contract(self):
        admin, csrf = self._admin()
        self._make_user(admin, csrf, STAFF, 'publisher')
        staff, staff_csrf, trusted = self._login(STAFF)
        self.assertFalse(trusted)
        self.assertFalse(self._state(staff)['page_publish'])
        staff_csrf = self._trust(staff, staff_csrf, STAFF)
        self.assertTrue(self._state(staff)['page_publish'])
        self.assertTrue(self._state(admin)['page_publish'])

        admin_ticket = self._ticket(admin, csrf)
        staff_ticket = self._ticket(staff, staff_csrf)
        for response in (admin_ticket, staff_ticket):
            self.assertEqual(response.headers.get('Cache-Control'), 'no-store')
        admin_value, staff_value = admin_ticket.get_json(), staff_ticket.get_json()
        for value in (admin_value, staff_value):
            self.assertEqual(set(value), TICKET_FIELDS)
            self.assertEqual(value['version'], 1)
            self.assertEqual(len(value['token']), 64)
            self.assertEqual(int(value['expires']) > self.now, True)
            self.assertEqual(value['content_origin'], CONTENT_ORIGIN)
            self.assertEqual(value['maintenance_origin'], MAINTENANCE_ORIGIN)
            parsed = urlsplit(value['handoff'])
            self.assertEqual((parsed.scheme, parsed.netloc, parsed.path),
                             ('kiosk', 'roaming', '/page'))
            fragment = parse_qs(parsed.fragment, strict_parsing=True)
            self.assertEqual(set(fragment), TICKET_FIELDS - {'handoff'})
            self.assertEqual(fragment['version'], ['1'])
            self.assertEqual(fragment['token'], [value['token']])
            self.assertEqual(fragment['expires'], [str(value['expires'])])
            self.assertEqual(fragment['content_origin'], [CONTENT_ORIGIN])
            self.assertEqual(fragment['maintenance_origin'], [MAINTENANCE_ORIGIN])
        self.assertNotEqual(admin_value['token'], staff_value['token'])
        with self.store.connection(write=False) as db:
            stored = db.execute('SELECT user_id FROM page_native_tickets '
                                'WHERE token_sha256=?',
                                (hashlib.sha256(staff_value['token'].encode()).hexdigest(),)
                                ).fetchone()
        self.assertEqual(stored['user_id'], STAFF)

    def test_page_publish_state_requires_active_trusted_current_group_grant(self):
        admin, csrf = self._admin()
        self.assertTrue(self._state(admin)['page_publish'])
        locked = admin.post('/api/lock', json={}, headers={'X-CSRF-Token': csrf},
                            base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(locked.status_code, 200, locked.get_data(as_text=True))
        self.assertFalse(self._state(admin)['page_publish'])
        resumed = admin.post('/api/resume', json={'user': ADMIN, 'password': PASSWORD},
                             headers={'X-CSRF-Token': csrf},
                             base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(resumed.status_code, 200, resumed.get_data(as_text=True))
        csrf = resumed.get_json()['csrf']
        self.assertTrue(self._state(admin)['page_publish'])
        signed_out = admin.post('/api/logout', json={}, headers={'X-CSRF-Token': csrf},
                                base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(signed_out.status_code, 200, signed_out.get_data(as_text=True))
        logged_out = self._state(admin)
        self.assertFalse(logged_out['authenticated'])
        self.assertIn('page_publish', logged_out)
        self.assertFalse(logged_out['page_publish'])

        # Viewer/editor lack content.publish; the wrong-group publisher holds it
        # only outside the configured authority group.
        admin, csrf = self._admin()
        self._make_user(admin, csrf, VIEWER, 'viewer')
        self._make_user(admin, csrf, EDITOR, 'editor')
        self._make_user(admin, csrf, WRONG, None)
        with self.store.connection() as db:
            db.execute("INSERT INTO grants (subject_type,subject_id,bundle,groups,"
                       "created_by,created) VALUES ('user',?,'publisher',?,?,?)",
                       (WRONG, json.dumps([OTHER_GROUP]), ADMIN, self.now))
        refusals = {}
        for user, bundle_refusal in ((VIEWER, 'viewer'), (EDITOR, 'editor'),
                                     (WRONG, 'wrong-group')):
            client, client_csrf, trusted = self._login(user)
            self.assertFalse(trusted)
            client_csrf = self._trust(client, client_csrf, user)
            self.assertFalse(self._state(client)['page_publish'])
            refused = self._ticket(client, client_csrf, expected=403)
            self.assertEqual(refused.get_json()['error'], 'permission_required')
            refusals[bundle_refusal] = refused.get_json()['error']
        self.assertEqual(set(refusals), {'viewer', 'editor', 'wrong-group'})

    def test_diagnostics_native_authentication_validation_and_idempotence(self):
        device_id, token = next(iter(self._devices().items()))
        native = self.content.test_client()
        path = '/api/v2/client/diagnostics'
        headers = {'Authorization': 'Bearer ' + token}
        event = dict(id=secrets.token_hex(16), session_id=secrets.token_hex(16), seq=5,
                     occurred_at=self.now - 600, level='error', component='windows_webview',
                     code='process_failed', reason='crash', version='3.0.17')
        payload = {'events': [event]}
        self.assertEqual(native.post(path, json=payload, base_url=CONTENT_ORIGIN).status_code, 401)
        for origin, supplied in (('http://127.0.0.1:31443', headers),
                                 ('https://127.0.0.2:31443', headers),
                                 (CONTENT_ORIGIN, dict(headers, Origin=CONTENT_ORIGIN))):
            self.assertEqual(native.post(path, json=payload, base_url=origin, headers=supplied).status_code, 403)
        for unexpected in (dict(event, message='do not persist'), dict(event, reason='free text'),
                           dict(event, component='server_content'), dict(event, seq=True),
                           dict(event, frames=['offline_display.unsafe_symbol']), dict(event, version=token)):
            unexpected['id'] = secrets.token_hex(16)
            self.assertEqual(native.post(path, json={'events': [event, unexpected]},
                                         base_url=CONTENT_ORIGIN, headers=headers).status_code, 400)
        malformed = self._service('POST', '/service/v1/diagnostics/snapshot',
                                  {'group': 'other-group', 'filters': {}, 'export': False})
        self.assertEqual(malformed.status_code, 403)
        journal = self.content.extensions['diagnostic_store']
        self.assertEqual(journal.snapshot(GROUP, {'source': 'device:' + device_id})['events'], [])
        for _ in range(2):
            result = native.post(path, json=payload, base_url=CONTENT_ORIGIN, headers=headers)
            self.assertEqual(result.status_code, 200, result.get_data(as_text=True))
            self.assertEqual(result.get_json(), {'accepted': [event['id']]})
        changed = dict(event, level='info')
        self.assertEqual(native.post(path, json={'events': [changed]}, base_url=CONTENT_ORIGIN,
                                     headers=headers).status_code, 409)
        view = self._service('POST', '/service/v1/diagnostics/snapshot',
                             {'group': GROUP, 'filters': {'source': 'device:' + device_id}, 'export': False})
        items = view.get_json()['events']
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['occurred_at'], self.now - 600)
        self.assertGreaterEqual(items[0]['received_at'], self.now)
        self.assertNotIn(token, view.get_data(as_text=True))
        with self.state.connection() as db:
            db.execute('UPDATE devices SET revoked=1 WHERE device_id=?', (device_id,))
        self.assertEqual(native.post(path, json=payload, base_url=CONTENT_ORIGIN, headers=headers).status_code, 401)

    def test_diagnostics_view_and_export_require_trusted_group_administrator(self):
        self.maintenance.config['MVP_FEED'] = True

        def snapshot(group, filters, *, export=False):
            return self.inprocess._call('POST', '/service/v1/diagnostics/snapshot',
                                        {'group': group, 'filters': filters, 'export': export}).get_json()

        self.inprocess.diagnostic_snapshot = snapshot
        admin, csrf = self._admin()
        self._make_user(admin, csrf, VIEWER, 'viewer')
        viewer, viewer_csrf, _ = self._login(VIEWER)
        self._trust(viewer, viewer_csrf, VIEWER)
        path = '/diagnostics'
        self.assertEqual(viewer.get(path + '?format=json', base_url=MAINTENANCE_ORIGIN).status_code, 403)
        self.assertFalse(self._state(viewer)['diagnostics'])
        self.assertTrue(self._state(admin)['diagnostics'])
        page = admin.get(path, base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(page.status_code, 200)
        self.assertIn('Диагностика', page.get_data(as_text=True))
        export = admin.get(path + '?format=json', base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(export.status_code, 200)
        self.assertIn('attachment', export.headers['Content-Disposition'])
        self.assertEqual(export.headers['Cache-Control'], 'no-store')
        self.assertFalse(export.get_json()['local_only'])
        self.assertEqual(admin.get(path + '?session=invalid', base_url=MAINTENANCE_ORIGIN).status_code, 400)
        locked = admin.post('/api/lock', json={}, headers={'X-CSRF-Token': csrf}, base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(locked.status_code, 200)
        self.assertEqual(admin.get(path, base_url=MAINTENANCE_ORIGIN).status_code, 403)

    def test_direct_browser_requests_refused_without_csrf_trust_or_origin(self):
        admin, csrf = self._admin()
        self._make_user(admin, csrf, STAFF, 'publisher')
        client = self.maintenance.test_client()
        state = client.get('/api/state', base_url=MAINTENANCE_ORIGIN).get_json()
        no_csrf = client.post('/api/page/native-ticket', json={'parents': []},
                              base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(no_csrf.status_code, 403)
        self.assertEqual(no_csrf.get_json()['error'], 'csrf_refused')
        wrong_origin = client.post('/api/page/native-ticket', json={'parents': []},
                                   headers={'X-CSRF-Token': state['csrf']},
                                   base_url='https://127.0.0.1:9')
        self.assertEqual(wrong_origin.status_code, 403)
        self.assertEqual(wrong_origin.get_json()['error'], 'trusted_origin_required')
        no_session = client.post('/api/page/native-ticket', json={'parents': []},
                                 headers={'X-CSRF-Token': state['csrf']},
                                 base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(no_session.status_code, 401)
        self.assertEqual(no_session.get_json()['error'], 'session_required')
        login = client.post('/api/login', json={'user': STAFF, 'password': PASSWORD},
                            headers={'X-CSRF-Token': state['csrf']},
                            base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(login.status_code, 200, login.get_data(as_text=True))
        self.assertFalse(login.get_json()['trusted'])
        untrusted = client.post('/api/page/native-ticket', json={'parents': []},
                                headers={'X-CSRF-Token': login.get_json()['csrf']},
                                base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(untrusted.status_code, 403)
        self.assertEqual(untrusted.get_json()['error'], 'trusted_session_required')
        direct_open = client.post('/api/page/native/open', json={'approval': {}, 'chain': []},
                                  base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(direct_open.status_code, 401)
        self.assertEqual(direct_open.get_json()['error'], 'native_credential_required')
        direct_package = client.get('/api/page/native/package/abc/path',
                                    base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(direct_package.status_code, 401)
        self.assertEqual(direct_package.get_json()['error'], 'native_credential_required')

    def test_native_only_publisher_ticket_launch_without_legacy_key(self):
        self._devices()
        self._graph()
        admin, csrf = self._admin()
        self._make_user(admin, csrf, STAFF, 'publisher')
        staff, staff_csrf, trusted = self._login(STAFF)
        self.assertFalse(trusted)
        staff_csrf = self._trust(staff, staff_csrf, STAFF)
        self.assertTrue(self._state(staff)['page_publish'])
        review = staff.post('/api/page/review', json=dict(parents=[]),
                            headers={'X-CSRF-Token': staff_csrf},
                            base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(review.status_code, 403)
        self.assertEqual(review.get_json()['error'], 'publisher_authority_missing')
        pages = staff.get('/pages', base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(pages.status_code, 200)
        self.assertIn('publisher_authority_missing', pages.get_data(as_text=True))
        ticket = self._ticket(staff, staff_csrf).get_json()
        native_key = generate_private_key()
        chain, _, _ = self._root_grant(native_key, user_id=STAFF)
        document = self._native_open(ticket['token'], native_key, chain)
        self.assertEqual(document['plan']['user_id'], STAFF)
        self.assertEqual(document['plan']['group_id'], GROUP)
        self.assertFalse(self.workspace.plan_state(document['plan']['id'])['approved'])

    def test_editor_wire_native_only_role_parity_and_legacy_fallback(self):
        self._devices()
        self._graph()
        admin, csrf = self._admin()
        pages = admin.get('/pages', base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(pages.status_code, 200, pages.get_data(as_text=True))
        self.assertIn('Page library', pages.get_data(as_text=True))
        objects = admin.get('/editor/pages/objects', base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(objects.status_code, 200, objects.get_data(as_text=True))
        status = admin.get('/api/page/editor/status', base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(status.get_json(), {'version': 1, 'state': 'missing', 'reason': None})

        self._make_user(admin, csrf, STAFF, 'publisher')
        self._make_user(admin, csrf, 'native-administrator', 'group-administrator')
        for user, role in ((STAFF, 'user'), ('native-administrator', 'administrator')):
            with self.subTest(user=user):
                client, client_csrf, trusted = self._login(user)
                self.assertFalse(trusted)
                client_csrf = self._trust(client, client_csrf, user)
                cookie_only = client.post(
                    '/api/page/editor/open', json={'approval': {}, 'chain': []},
                    headers={'X-CSRF-Token': client_csrf},
                    base_url=MAINTENANCE_ORIGIN)
                self.assertEqual(cookie_only.status_code, 401)
                self.assertEqual(cookie_only.get_json()['error'],
                                 'native_credential_required')
                before = client.get('/pages', base_url=MAINTENANCE_ORIGIN)
                self.assertEqual(before.status_code, 200)
                self.assertIn('publisher_authority_missing', before.get_data(as_text=True))
                issued = self._editor_ticket(client, client_csrf)
                self.assertEqual(issued.headers.get('Cache-Control'), 'no-store')
                ticket = issued.get_json()
                self.assertEqual(set(ticket), {'version', 'token', 'expires', 'content_origin',
                                               'maintenance_origin', 'handoff'})
                self.assertEqual(ticket['version'], 1)
                self.assertEqual(ticket['content_origin'], CONTENT_ORIGIN)
                self.assertEqual(ticket['maintenance_origin'], MAINTENANCE_ORIGIN)
                self.assertEqual(len(ticket['token']), 64)
                self.assertGreater(int(ticket['expires']), self.now)
                parsed = urlsplit(ticket['handoff'])
                self.assertEqual((parsed.scheme, parsed.netloc, parsed.path),
                                 ('kiosk', 'roaming', '/editor'))
                fragment = parse_qs(parsed.fragment, strict_parsing=True)
                self.assertEqual(set(fragment), {'version', 'token', 'expires',
                                                 'content_origin', 'maintenance_origin'})
                self.assertEqual(fragment['token'], [ticket['token']])
                pending = client.get('/api/page/editor/status', base_url=MAINTENANCE_ORIGIN)
                self.assertEqual(pending.get_json(), {'version': 1, 'state': 'issued', 'reason': None})

                native_key = generate_private_key()
                chain, _, _ = self._root_grant(native_key, user_id=user, role=role)
                opened = self._editor_open(ticket['token'], native_key, chain)
                self.assertEqual(opened.status_code, 200, opened.get_data(as_text=True))
                self.assertEqual(opened.get_json(), {'version': 1, 'state': 'opened'})
                after = client.get('/pages', base_url=MAINTENANCE_ORIGIN)
                self.assertEqual(after.status_code, 200, after.get_data(as_text=True))
                self.assertIn('Page library', after.get_data(as_text=True))
                status = client.get('/api/page/editor/status', base_url=MAINTENANCE_ORIGIN)
                self.assertEqual(status.get_json(), {'version': 1, 'state': 'opened', 'reason': None})
                replay = self._editor_open(ticket['token'], native_key, chain)
                self.assertEqual(replay.status_code, 409)
                self.assertEqual(replay.get_json()['error'], 'editor_ticket_consumed')

    def test_native_editor_grant_is_used_when_retained_grant_only_publishes(self):
        self._devices()
        self._graph()
        admin, csrf = self._admin()
        self._make_user(admin, csrf, STAFF, 'publisher')
        with self.store.connection() as db:
            self.authority.enroll(db, ADMIN, STAFF, role='user', groups=[GROUP],
                                  targets=['screen-windows'])
        client, csrf, _ = self._login(STAFF)
        csrf = self._trust(client, csrf, STAFF)
        headers = {'X-CSRF-Token': csrf}
        path = '/editor/pages/objects/' + object_id('dataset', 80)
        change = dict(expected_version=0, dependencies={},
                      payload=dict(schema=1, name='Draft', module='events', events=[]))
        without_editor = client.post(path, json=change, headers=headers, base_url=MAINTENANCE_ORIGIN)
        self.assertEqual((without_editor.status_code, without_editor.get_json()['error']),
                         (403, 'editor_scope_refused'))
        event_change = dict(identity='1001', expected_version=1, dependencies={},
                            payload=event_payload('Updated notice', 1))
        without_event_editor = client.post(
            '/api/draft', json=event_change, headers=headers, base_url=MAINTENANCE_ORIGIN)
        self.assertEqual((without_event_editor.status_code,
                          without_event_editor.get_json()['error']), (403, 'editor_scope_refused'))

        ticket = self._editor_ticket(client, csrf).get_json()
        native_key = generate_private_key()
        chain, _, _ = self._root_grant(native_key, user_id=STAFF)
        self.assertEqual(self._editor_open(ticket['token'], native_key, chain).status_code, 200)
        save = client.post(path, json=change, headers=headers, base_url=MAINTENANCE_ORIGIN)
        self.assertEqual((save.status_code, save.get_json()), (201, {'version': 1}))
        stale = client.post(path, json=change, headers=headers, base_url=MAINTENANCE_ORIGIN)
        self.assertEqual((stale.status_code, stale.get_json()['error']),
                         (409, 'draft_version_conflict'))
        event_save = client.post(
            '/api/draft', json=event_change, headers=headers, base_url=MAINTENANCE_ORIGIN)
        self.assertEqual((event_save.status_code, event_save.get_json()),
                         (200, {'version': 1, 'version_number': 2}))
        event_ready = client.post(
            '/api/draft/ready', json={'identity': '1001', 'version': 2},
            headers=headers, base_url=MAINTENANCE_ORIGIN)
        self.assertEqual((event_ready.status_code, event_ready.get_json()),
                         (200, {'version': 1, 'state': 'ready'}))
        event = next(item for item in self.workspace.objects(self.secret) if item['id'] == '1001')
        self.assertEqual((event['author'], event['version'], event['ready'], event['published_version']),
                         (STAFF, 2, True, 0))

    def test_editor_open_refuses_wrong_purpose_and_cross_user_chain(self):
        self._devices()
        self._graph()
        admin, csrf = self._admin()
        self._make_user(admin, csrf, STAFF, 'publisher')
        client, client_csrf, trusted = self._login(STAFF)
        self.assertFalse(trusted)
        client_csrf = self._trust(client, client_csrf, STAFF)
        native_key = generate_private_key()
        chain, _, _ = self._root_grant(native_key, user_id=STAFF)

        ticket = self._editor_ticket(client, client_csrf).get_json()
        wrong = self._editor_open(ticket['token'], native_key, chain, purpose='page-release')
        self.assertEqual(wrong.status_code, 403)
        self.assertEqual(wrong.get_json()['error'], 'editor_open_refused')
        status = client.get('/api/page/editor/status', base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(status.get_json()['state'], 'revoked')
        self.assertEqual(status.get_json()['reason'], 'editor_open_refused')

        ticket = self._editor_ticket(client, client_csrf).get_json()
        other_key = generate_private_key()
        other_chain, _, _ = self._root_grant(other_key, user_id=ADMIN)
        cross = self._editor_open(ticket['token'], other_key, other_chain)
        self.assertEqual(cross.status_code, 403)
        self.assertEqual(cross.get_json()['error'], 'editor_chain_refused')
        status = client.get('/api/page/editor/status', base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(status.get_json()['state'], 'revoked')
        self.assertEqual(status.get_json()['reason'], 'editor_chain_refused')

    def test_editor_admission_revalidates_device_chain_on_each_access(self):
        self._devices()
        self._graph()
        admin, csrf = self._admin()
        self._make_user(admin, csrf, STAFF, 'publisher')
        client, client_csrf, trusted = self._login(STAFF)
        self.assertFalse(trusted)
        client_csrf = self._trust(client, client_csrf, STAFF)
        ticket = self._editor_ticket(client, client_csrf).get_json()
        native_key = generate_private_key()
        chain, _, _ = self._root_grant(native_key, user_id=STAFF)
        opened = self._editor_open(ticket['token'], native_key, chain)
        self.assertEqual(opened.status_code, 200, opened.get_data(as_text=True))
        self._revoke_device(key_id(spki_der(native_key)))
        refused = client.get('/editor/pages/objects', base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(refused.status_code, 403)
        self.assertEqual(refused.get_json()['error'], 'editor_chain_refused')
        status = client.get('/api/page/editor/status', base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(status.get_json()['state'], 'revoked')
        self.assertEqual(status.get_json()['reason'], 'editor_chain_refused')
        pages = client.get('/pages', base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(pages.status_code, 200)
        self.assertIn('editor_chain_refused', pages.get_data(as_text=True))

    def test_content_page_retries_only_explicit_session_expiry(self):
        admin, _ = self._admin()
        class FakeContent:
            def __init__(self, errors):
                self.errors = list(errors)
                self.calls = []
            def session(self, user_id, chain):
                self.calls.append(('session', user_id))
                return 'secret-%d' % len([c for c in self.calls if c[0] == 'session'])
            def page_objects(self, secret):
                self.calls.append(('page_objects', secret))
                error = self.errors.pop(0)
                if error:
                    raise error
                return []
        self.maintenance.extensions['maintenance_content_sessions'].clear()
        fake = FakeContent([ContentRefused('publisher_scope_refused', 403)])
        self.maintenance.extensions['maintenance_content'] = fake
        refused = admin.get('/editor/pages/objects', base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(refused.status_code, 403)
        self.assertEqual(refused.get_json()['error'], 'publisher_scope_refused')
        self.assertEqual(fake.calls, [('session', ADMIN),
                                      ('page_objects', 'secret-1')])
        self.maintenance.extensions['maintenance_content_sessions'].clear()
        fake = FakeContent([ContentRefused('session_expired', 401), None])
        self.maintenance.extensions['maintenance_content'] = fake
        refreshed = admin.get('/editor/pages/objects', base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(refreshed.status_code, 200)
        self.assertEqual(fake.calls, [('session', ADMIN),
                                      ('page_objects', 'secret-1'),
                                      ('session', ADMIN),
                                      ('page_objects', 'secret-2')])

    def test_verified_public_chain_supports_non_signing_workspace(self):
        self._devices()
        self._graph()
        admin, csrf = self._admin()
        self._make_user(admin, csrf, STAFF, 'publisher')
        native_key = generate_private_key()
        chain, _, _ = self._root_grant(native_key, user_id=STAFF)
        secret = self.workspace.create_service_session(STAFF, chain)
        self.assertEqual(len(secret), 64)
        objects = self.workspace.page_objects(secret)
        self.assertTrue(objects)
        plan = self.workspace.page_plan(secret)
        self.assertTrue(plan['included'])

    def test_staff_native_journey_publishes_and_exact_retry_is_idempotent(self):
        self._devices()
        self._graph()
        admin, csrf = self._admin()
        self._make_user(admin, csrf, STAFF, 'publisher')
        staff, staff_csrf, trusted = self._login(STAFF)
        self.assertFalse(trusted)
        staff_csrf = self._trust(staff, staff_csrf, STAFF)
        ticket = self._ticket(staff, staff_csrf).get_json()
        native_key = generate_private_key()
        chain, _, _ = self._root_grant(native_key, user_id=STAFF)
        document = self._native_open(ticket['token'], native_key, chain)
        plan = document['plan']
        self.assertEqual(plan['user_id'], STAFF)
        self.assertEqual(plan['group_id'], GROUP)
        self.assertEqual(plan['origin'], CONTENT_ORIGIN)
        self.assertEqual(plan['device_id'], key_id(spki_der(native_key)))
        for target in document['targets']:
            for entry in target['metadata']['publication']['package']['files']:
                fetched = self._native_call(
                    'GET', f"/api/page/native/package/{target['device_id']}/{entry['path']}",
                    ticket['token'])
                self.assertEqual(fetched.status_code, 200,
                                 f"package status {fetched.status_code}")
                self.assertEqual(len(fetched.data), entry['size'])
                self.assertEqual(sha(fetched.data), entry['sha256'])
        approval = publisher_authority.page_signed(native_key, plan)
        value = {'id': plan['id'], 'approval': approval, 'chain': chain}
        first = self._native_call('POST', '/api/page/native/approve', ticket['token'], value)
        self.assertEqual(first.status_code, 200, first.get_data(as_text=True))
        distribution = first.get_json()['distribution']
        self.assertEqual(distribution['generation'], 1)
        retry = self._native_call('POST', '/api/page/native/approve', ticket['token'], value)
        self.assertEqual(retry.status_code, 200, retry.get_data(as_text=True))
        self.assertEqual(retry.get_json()['distribution'], distribution)
        changed = publisher_authority.page_signed(
            native_key, dict(plan, expires=plan['expires'] - 1))
        refused = self._native_call('POST', '/api/page/native/approve', ticket['token'], {
            'id': plan['id'], 'approval': changed, 'chain': chain})
        self.assertEqual(refused.status_code, 409)
        self.assertEqual(refused.get_json()['error'], 'native_approval_changed')
        self.assertTrue(self.workspace.plan_state(plan['id'])['approved'])
        self.assertEqual(self._plan_commits(), 1)

    def test_distribution_visible_only_to_trusted_group_publisher_and_exact_owner(self):
        self._devices()
        self._graph()
        admin, csrf = self._admin()
        self._make_user(admin, csrf, STAFF, 'publisher')
        staff, staff_csrf, _ = self._login(STAFF)
        path = '/api/page/distribution'
        self.assertEqual(staff.get(path, base_url=MAINTENANCE_ORIGIN).status_code, 403)
        staff_csrf = self._trust(staff, staff_csrf, STAFF)
        self.assertEqual(staff.get(path, base_url=MAINTENANCE_ORIGIN).get_json()['activation'], None)
        ticket = self._ticket(staff, staff_csrf).get_json()
        key = generate_private_key()
        chain, _, _ = self._root_grant(key, user_id=STAFF)
        plan = self._native_open(ticket['token'], key, chain)['plan']
        value = {'id': plan['id'], 'approval': publisher_authority.page_signed(key, plan),
                 'chain': chain}
        self.assertEqual(self._native_call('POST', '/api/page/native/approve',
                                           ticket['token'], value).status_code, 200)
        # The read-only view remains available when the original bearer expires,
        # including to a later same-user trusted browser session.
        with self.store.connection() as db:
            db.execute('UPDATE page_native_tickets SET expires=?', (self.now - 1,))
        self._ticket(staff, staff_csrf)
        expired = self._native_call('POST', '/api/page/native/approve', ticket['token'], value)
        self.assertEqual((expired.status_code, expired.get_json()['error']),
                         (410, 'native_ticket_expired'))
        self.assertEqual(staff.post('/api/logout', json={}, headers={'X-CSRF-Token': staff_csrf},
                                    base_url=MAINTENANCE_ORIGIN).status_code, 200)
        self.assertEqual(staff.get(path, base_url=MAINTENANCE_ORIGIN).status_code, 401)
        staff, staff_csrf, _ = self._login(STAFF)
        self._trust(staff, staff_csrf, STAFF)
        response = staff.get(path, base_url=MAINTENANCE_ORIGIN)
        self.assertEqual((response.status_code, response.headers['Cache-Control']), (200, 'no-store'))
        self.assertNotIn(ticket['token'], response.get_data(as_text=True))
        result = response.get_json()['activation']
        self.assertEqual((result['plan_id'], result['generation'], result['targets'],
                          result['activated']), (plan['id'], 1, 2, 0))
        self.assertEqual(admin.get(path, base_url=MAINTENANCE_ORIGIN).get_json()['activation'], None)
        self._revoke_device(plan['device_id'])
        refused = staff.get(path, base_url=MAINTENANCE_ORIGIN)
        self.assertEqual((refused.status_code, refused.get_json()['error']),
                         (403, 'native_chain_refused'))

    def test_delivery_reads_do_not_extend_the_publisher_idle_deadline(self):
        admin, _ = self._admin()

        def session_times():
            with self.store.connection(write=False) as db:
                row = db.execute('SELECT touched,last_contact,idle_deadline FROM sessions '
                                 'WHERE user_id=? AND state=?', (ADMIN, 'active')).fetchone()
                return tuple(row)

        baseline = session_times()
        for timestamp in (baseline[0] + 15, baseline[2] - 1):
            self.store.clock = lambda: timestamp
            result = admin.get('/api/page/distribution', base_url=MAINTENANCE_ORIGIN)
            self.assertEqual(result.status_code, 200, result.get_data(as_text=True))
            self.assertEqual(session_times(), baseline)
        self.store.clock = lambda: baseline[2]
        expired = admin.get('/api/page/distribution', base_url=MAINTENANCE_ORIGIN)
        self.assertEqual((expired.status_code, expired.get_json()['error']),
                         (401, 'session_expired'))

    def test_native_content_session_reuse_and_single_concurrent_refresh(self):
        self._devices()
        self._graph()
        admin, csrf = self._admin()
        native_key = generate_private_key()
        chain, _, _ = self._root_grant(native_key)
        ticket = self._ticket(admin, csrf).get_json()
        document = self._native_open(ticket['token'], native_key, chain)
        target = document['targets'][0]
        entry = target['metadata']['publication']['package']['files'][0]
        route = f"/api/page/native/package/{target['device_id']}/{entry['path']}"

        def fetch(_):
            response = self._native_call('GET', route, ticket['token'])
            self.assertEqual(response.status_code, 200)
            self.assertEqual(sha(response.data), entry['sha256'])

        with patch.object(self.inprocess, 'session', wraps=self.inprocess.session) as issue:
            for index in range(35):
                fetch(index)
            second = self._ticket(admin, csrf).get_json()
            self._native_open(second['token'], native_key, chain)
            issue.assert_not_called()

            # Content rejects its now-invalid session and Maintenance refreshes
            # only once even if several ordinary artifact reads arrive together.
            with self.workspace.db() as db:
                db.execute('UPDATE sessions SET revoked=1 WHERE user_id=?', (ADMIN,))
            with ThreadPoolExecutor(max_workers=6) as pool:
                list(pool.map(fetch, range(6)))
            self.assertEqual(issue.call_count, 1)

            plan = document['plan']
            response = self._native_call('POST', '/api/page/native/approve', ticket['token'], {
                'id': plan['id'], 'approval': publisher_authority.page_signed(native_key, plan),
                'chain': chain})
            self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
            self.assertEqual(response.get_json()['distribution']['generation'], 1)
            self.assertEqual(issue.call_count, 1)
            self.assertEqual(self._plan_commits(), 1)

    def test_native_ticket_expiring_during_review_cannot_commit(self):
        self._devices()
        self._graph()
        admin, csrf = self._admin()
        native_key = generate_private_key()
        chain, _, _ = self._root_grant(native_key)
        ticket = self._ticket(admin, csrf).get_json()
        document = self._native_open(ticket['token'], native_key, chain)
        plan = document['plan']
        clock = [ticket['expires'] - 1]
        self.maintenance.extensions['maintenance_clock'] = lambda: clock[0]
        artifact = self.inprocess.page_artifact

        def download(*args):
            result = artifact(*args)
            clock[0] = ticket['expires']
            return result

        with patch.object(self.inprocess, 'page_artifact', side_effect=download):
            response = self._native_call('POST', '/api/page/native/approve', ticket['token'], {
                'id': plan['id'], 'approval': publisher_authority.page_signed(native_key, plan),
                'chain': chain})
        self.assertEqual(response.status_code, 410, response.get_data(as_text=True))
        self.assertEqual(response.get_json()['error'], 'native_ticket_expired')
        self.assertFalse(self.workspace.plan_state(plan['id'])['approved'])
        self.assertEqual(self._plan_commits(), 0)
        with self.store.connection(write=False) as db:
            row = db.execute('SELECT state,receipt FROM page_native_tickets').fetchone()
        self.assertEqual((row['state'], row['receipt']), ('opened', None))

    def test_revoked_chain_between_open_package_and_approve_refuses_without_commit(self):
        self._devices()
        self._graph()
        admin, csrf = self._admin()
        ticket = self._ticket(admin, csrf).get_json()
        native_key = generate_private_key()
        chain, _, _ = self._root_grant(native_key)
        document = self._native_open(ticket['token'], native_key, chain)
        plan = document['plan']
        self._revoke_device(plan['device_id'])
        target = document['targets'][0]
        entry = target['metadata']['publication']['package']['files'][0]
        package = self._native_call(
            'GET', f"/api/page/native/package/{target['device_id']}/{entry['path']}",
            ticket['token'])
        self.assertEqual(package.status_code, 403)
        self.assertEqual(package.get_json()['error'], 'native_chain_refused')
        approval = publisher_authority.page_signed(native_key, plan)
        refused = self._native_call('POST', '/api/page/native/approve', ticket['token'], {
            'id': plan['id'], 'approval': approval, 'chain': chain})
        self.assertEqual(refused.status_code, 403)
        self.assertEqual(refused.get_json()['error'], 'native_chain_refused')
        self.assertFalse(self.workspace.plan_state(plan['id'])['approved'])
        self.assertEqual(self._plan_commits(), 0)

    def test_logout_and_grant_revocation_between_steps_refuse_without_commit(self):
        self._devices()
        self._graph()
        admin, csrf = self._admin()
        native_key = generate_private_key()
        chain, _, _ = self._root_grant(native_key)
        ticket = self._ticket(admin, csrf).get_json()
        document = self._native_open(ticket['token'], native_key, chain)
        plan = document['plan']
        approval = publisher_authority.page_signed(native_key, plan)
        signed_out = admin.post('/api/logout', json={}, headers={'X-CSRF-Token': csrf},
                                base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(signed_out.status_code, 200, signed_out.get_data(as_text=True))
        refused = self._native_call('POST', '/api/page/native/approve', ticket['token'], {
            'id': plan['id'], 'approval': approval, 'chain': chain})
        self.assertEqual(refused.status_code, 401)
        self.assertEqual(refused.get_json()['error'], 'native_session_required')
        self.assertFalse(self.workspace.plan_state(plan['id'])['approved'])

        admin, csrf = self._admin()
        ticket = self._ticket(admin, csrf).get_json()
        document = self._native_open(ticket['token'], native_key, chain)
        plan = document['plan']
        approval = publisher_authority.page_signed(native_key, plan)
        with self.store.connection() as db:
            db.execute("DELETE FROM grants WHERE subject_type='user' AND subject_id=?",
                       (ADMIN,))
        refused = self._native_call('POST', '/api/page/native/approve', ticket['token'], {
            'id': plan['id'], 'approval': approval, 'chain': chain})
        self.assertEqual(refused.status_code, 403)
        self.assertEqual(refused.get_json()['error'], 'permission_required')
        self.assertFalse(self.workspace.plan_state(plan['id'])['approved'])
        self.assertEqual(self._plan_commits(), 0)

    def test_page_review_projection_and_legacy_routes_unchanged(self):
        self._devices()
        self._graph()
        admin, csrf = self._admin()
        review = admin.post('/api/page/review', json={'parents': []},
                            headers={'X-CSRF-Token': csrf},
                            base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(review.status_code, 200, review.get_data(as_text=True))
        value = review.get_json()
        self.assertEqual(set(value), {'version', 'id', 'review', 'expires', 'csrf'})
        view = value['review']
        for hidden in ('token', 'chain', 'approval', 'acceptance_key', 'private_key'):
            self.assertNotIn(hidden, view)
        body = review.get_data(as_text=True)
        self.assertNotIn('PRIVATE KEY', body)
        self.assertEqual(view['target_count'], 2)
        fetched = admin.get('/api/page/review/' + value['id'],
                            base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(fetched.status_code, 200, fetched.get_data(as_text=True))
        self.assertEqual(fetched.get_json()['state'], 'reviewed')
        self.assertEqual(fetched.get_json()['review']['plan_id'], view['plan_id'])
        self.assertEqual(fetched.get_json()['review']['target_count'], 2)
        browser_publish = admin.post(
            '/api/page/publish', json={'id': value['id'], 'confirm': True},
            headers={'X-CSRF-Token': csrf}, base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(browser_publish.status_code, 409)
        self.assertEqual(browser_publish.get_json()['error'], 'native_approval_required')
        legacy_publish = admin.post(
            '/api/publish', json={'id': '0' * 64, 'confirm': False},
            headers={'X-CSRF-Token': csrf}, base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(legacy_publish.status_code, 400)
        self.assertEqual(legacy_publish.get_json()['error'], 'explicit_publish_required')
        legacy_review = admin.get('/api/review/' + '0' * 64,
                                  base_url=MAINTENANCE_ORIGIN)
        self.assertEqual(legacy_review.status_code, 404)
        self.assertEqual(legacy_review.get_json()['error'], 'review_not_found')


if __name__ == '__main__':
    unittest.main()
