"""Windows in-app Maintenance publication: local pins, projection, build, tests only.

No live WebView, network, ticket, lab or real signature is used here. The
native policy checks are source-level; the projection and asset checks exercise
the exact worker output and the bundled review asset contract.
"""
from copy import deepcopy
import io
import json
from pathlib import Path
import re
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from kiosk.delivery.protocol import encode, sha
from kiosk.display import inapp_publisher
from kiosk.display.delivery_transport import TransportError
from kiosk.publication.publish_ui import PublisherBridge
from tools import build_windows_delivery


PUBLIC = json.loads((Path(__file__).parent / 'fixtures/device-delivery-v1-public.json').read_text())['bootstrap']
ORIGIN = PUBLIC['origin']
LINK = ('kiosk://roaming/page#version=1&token=' + 'a' * 64 + '&expires=9999999999'
        '&content_origin=https%3A%2F%2F192.168.1.165%3A8443'
        '&maintenance_origin=https%3A%2F%2F192.168.1.165%3A8443')
EDITOR_LINK = LINK.replace('kiosk://roaming/page', 'kiosk://roaming/editor')
DEVICE = 'd' * 64
PAGE = 'page-' + '0' * 32
LAYOUT = 'layout-' + '1' * 32
BLOCK = 'block-' + '2' * 32
DATASET = 'dataset-' + '3' * 32
ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / 'windows-evidence'
if not EVIDENCE.is_dir():
    EVIDENCE = ROOT.parent / 'windows-evidence'
FINAL_REVIEW_FIXTURE = EVIDENCE / 'review-ui-final-81bd4044'
FINAL_REVIEW_MANIFEST_SHA256 = '81bd4044883aec8c996dcfce2608ae66a778fd9ec91e032bcd7c18c88e5e99f6'


def candidate(identity='1' * 64):
    plan = {'id': '2' * 64, 'revision_sha256': '3' * 64, 'user_id': 'staff-1',
            'device_id': DEVICE, 'group_id': 'group-1', 'origin': ORIGIN,
            'policy_version': 2, 'issued': 100, 'expires': 9999999999,
            'dependencies_sha256': '9' * 64, 'parents': ['e' * 64],
            'targets': [{'device_id': DEVICE, 'configuration_sha256': '4' * 64,
                         'metadata_sha256': '5' * 64, 'profile_id': 'main',
                         'profile_version': 7, 'mode': 'kiosk', 'projection': 'kiosk-portrait',
                         'destination': 'display', 'renderer': 'build-1'}]}
    target = {'device_id': DEVICE, 'configuration': {'version': 1, 'profile_id': 'main',
                                                    'revision': 7, 'mode': 'kiosk'},
              'projection': 'kiosk-portrait', 'destination': 'display',
              'metadata': {'publication': {'renderer': {'build_id': 'build-1',
                                                        'js_sha256': 'c' * 64,
                                                        'css_sha256': 'd' * 64}},
                           'content_sha256': '7' * 64, 'revision_sha256': '3' * 64},
              'key': 'secret-key'}
    document = {'plan': plan, 'targets': [target],
                'revision': {'plan': {'included': [{'id': PAGE, 'version': 1, 'author': 'author-1'}],
                                      'excluded': [{'id': LAYOUT, 'version': 3, 'author': 'author-2',
                                                    'reason': 'dependency'}]},
                             'objects': {}}}
    return SimpleNamespace(identity=identity, document=document, token='secret-token',
                           folder=Path(tempfile.gettempdir()), packages={DEVICE: Path('capture')})


def reviewed_candidate():
    value = candidate()
    configuration = value.document['targets'][0]['configuration']
    files = [{'path': 'manifest.json', 'size': 11, 'sha256': '6' * 64},
             {'path': 'data/pages.json', 'size': 22, 'sha256': '7' * 64}]
    metadata = {'version': 1, 'destination': 'display', 'revision_sha256': '3' * 64,
                'content_sha256': '8' * 64,
                'publication': {'version': 1, 'package_id': 'a' * 64, 'revision': '3' * 64,
                                'raw_manifest_sha256': 'b' * 64,
                                'renderer': {'build_id': 'build-1', 'js_sha256': 'c' * 64,
                                             'css_sha256': 'd' * 64},
                                'package': {'files': files}}}
    target = {'device_id': DEVICE, 'configuration': configuration, 'projection': 'kiosk-portrait',
              'destination': 'display', 'metadata': metadata}
    value.document['targets'] = [target]
    plan_target = value.document['plan']['targets'][0]
    plan_target['configuration_sha256'] = sha(encode(configuration))
    plan_target['metadata_sha256'] = sha(encode(metadata))
    content = {'page': {'schema': 1, 'target': 'kiosk-portrait', 'start_page': PAGE,
                        'pages': [{'identity': PAGE}], 'blocks': {BLOCK: {}},
                        'datasets': {DATASET: {}}, 'transition_seconds': 4},
               'events': [{'id': '1'}], 'tags': []}
    reviewed = {'document': value.document, 'target': target, 'content': content}
    return value, reviewed


def projection_of(reviewed, value):
    with patch.object(inapp_publisher.page_view, 'read_package_tree', return_value={}), \
            patch.object(inapp_publisher.page_release, 'review_target', return_value=reviewed):
        return inapp_publisher.projection_v1(value, now=100)


class Bridge:
    def __init__(self):
        self.opened, self.published, self.retried, self.discarded = [], [], [], []
        self.held = candidate()
        self.failure = None

    def open_page(self, link, *, confirm=False):
        self.opened.append((link, confirm))
        return self.held

    def publish_page(self, value):
        self.published.append(value)
        if self.failure is not None:
            raise self.failure
        return {'distribution': {'generation': 4, 'package_id': '8' * 64, 'token': 'secret-token'}}

    def retry(self):
        self.retried.append(True)
        return {'distribution': {'generation': 5, 'package_id': '9' * 64}}

    def discard(self, value):
        self.discarded.append(value)


class EditorTransport:
    def __init__(self, response=None):
        self.response = response or {'version': 1, 'state': 'opened'}
        self.path = self.body = self.authenticated = self.token = None

    def json(self, path, *, body=None, authenticated=True):
        self.path, self.body, self.authenticated = path, body, authenticated
        return self.response


class EditorPublisher:
    def __init__(self, scope_origin=ORIGIN):
        self.scope_origin = scope_origin
        self.permission_checked = False

    def scope(self, now):
        return {'origin': self.scope_origin, 'user_id': 'staff-1', 'group_id': 'group-1'}

    def _read(self):
        return ({'origin': ORIGIN, 'chain': ['device-envelope']}, 'private-leaf')

    def _permission(self, state, now):
        self.permission_checked = True


class FakeEditor:
    def __init__(self):
        self.links = []

    def open(self, link):
        self.links.append(link)
        return {'ok': True, 'result': 'editor_opened'}


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'ca.pem').write_text(PUBLIC['tls_ca_pem'], encoding='ascii')
        self.valid = {'schema_version': 1, 'maintenance_origin': ORIGIN,
                      'maintenance_ca': 'ca.pem', 'publisher_root': 'publisher'}
        self.write(self.valid)

    def write(self, value):
        (self.root / 'maintenance.json').write_text(json.dumps(value), encoding='utf-8')

    def test_absent_invalid_and_unsafe_local_config_is_refused(self):
        (self.root / 'maintenance.json').unlink()
        with self.assertRaisesRegex(inapp_publisher.MaintenanceError, 'maintenance_config_required'):
            inapp_publisher.load_config(self.root)
        cases = [
            {'schema_version': 2, 'maintenance_origin': ORIGIN, 'maintenance_ca': 'ca.pem', 'publisher_root': 'p'},
            {'schema_version': 1, 'maintenance_origin': 'http://192.168.1.165:8443',
             'maintenance_ca': 'ca.pem', 'publisher_root': 'p'},
            {'schema_version': 1, 'maintenance_origin': ORIGIN + '/admin',
             'maintenance_ca': 'ca.pem', 'publisher_root': 'p'},
            {'schema_version': 1, 'maintenance_origin': ORIGIN,
             'maintenance_ca': '..\\ca.pem', 'publisher_root': 'p'},
            {'schema_version': 1, 'maintenance_origin': ORIGIN,
             'maintenance_ca': 'C:\\ca.pem', 'publisher_root': 'p'},
            {'schema_version': 1, 'maintenance_origin': ORIGIN,
             'maintenance_ca': 'ca.pem', 'publisher_root': 'p', 'trust': 'web'},
        ]
        for value in cases:
            with self.subTest(value=value):
                self.write(value)
                with self.assertRaisesRegex(inapp_publisher.MaintenanceError,
                                            'maintenance_config_refused|maintenance_ca_required'):
                    inapp_publisher.load_config(self.root)

    def test_valid_pins_load_without_creating_a_grant(self):
        config = inapp_publisher.load_config(self.root)
        self.assertEqual(config.maintenance_origin, ORIGIN)
        self.assertEqual(config.publisher_root, self.root / 'publisher')
        self.assertEqual(config.ca_pem, PUBLIC['tls_ca_pem'])
        self.assertFalse(config.publisher_root.exists())

    def test_fixed_maintenance_argv_and_separate_profile(self):
        shell = self.root / 'shell' / 'KioskOfflineDisplay.exe'
        config = SimpleNamespace(maintenance_origin=ORIGIN)
        with patch.object(inapp_publisher, 'load_config', return_value=config), \
                patch.object(inapp_publisher, 'probe_publisher'):
            command = inapp_publisher.maintenance_command(shell, self.root)
        self.assertEqual(command[0], str(shell.absolute()))
        self.assertEqual(command[1:4], ['--admin', '--origin', ORIGIN])
        self.assertEqual(Path(command[5]), self.root / 'maintenance-webview')
        self.assertEqual(Path(command[7]), self.root / 'profile')
        self.assertNotIn('--diagnostic-port', command)
        self.assertFalse(any('token' in item.lower() or '@' in item for item in command))
        with patch.object(inapp_publisher, 'load_config', return_value=config), \
                patch.object(inapp_publisher, 'probe_publisher'):
            self.assertEqual(inapp_publisher.maintenance_command(
                shell, self.root, diagnostic=19222)[-2:], ['--diagnostic-port', '19222'])
            for value in (80, 70000, '19222', True):
                with self.assertRaises(inapp_publisher.MaintenanceError):
                    inapp_publisher.maintenance_command(shell, self.root, diagnostic=value)


class ProjectionTests(unittest.TestCase):
    def test_frozen_projection_shape_and_exact_semantics(self):
        value, reviewed = reviewed_candidate()
        projection = projection_of(reviewed, value)
        self.assertEqual(projection['version'], 1)
        self.assertEqual(projection['state'], 'review')
        self.assertEqual(projection['locale'], 'en')
        self.assertIsNone(projection['result'])
        self.assertEqual(projection['plan']['id'], '2' * 64)
        self.assertEqual(projection['plan']['confirmation'], '22222222')
        self.assertEqual(projection['plan']['parents'], ['e' * 64])
        self.assertEqual(projection['plan']['renderer'],
                         {'build_id': 'build-1', 'js_sha256': 'c' * 64, 'css_sha256': 'd' * 64})
        target = projection['targets'][0]
        self.assertEqual(target['device_id'], DEVICE)
        self.assertEqual(target['profile_id'], 'main')
        self.assertEqual(target['profile_version'], 7)
        self.assertEqual(target['mode'], 'kiosk')
        self.assertEqual(target['page_target'], 'kiosk-portrait')
        self.assertEqual(target['start_page'], PAGE)
        self.assertEqual((target['page_count'], target['block_count'],
                          target['dataset_count'], target['event_count']), (1, 1, 1, 1))
        self.assertEqual(target['package_id'], 'a' * 64)
        self.assertEqual(target['raw_manifest_sha256'], 'b' * 64)
        self.assertEqual(target['file_count'], 2)
        self.assertEqual(target['content_sha256'], '8' * 64)
        self.assertEqual(projection['included'][0]['kind'], 'page')
        self.assertEqual(projection['included'][0]['id'], PAGE)
        self.assertEqual(projection['excluded'][0]['kind'], 'layout')
        self.assertEqual(projection['excluded'][0]['reason'], 'dependency')
        self.assertEqual([row['path'] for row in projection['package_files']],
                         ['manifest.json', 'data/pages.json'])
        self.assertEqual(projection['counts'],
                         {'targets': 1, 'included': 1, 'excluded': 1,
                          'package_files': 2, 'settings_version': 0})
        encoded = json.dumps(projection, sort_keys=True)
        for secret in ('secret-token', 'secret-key', 'group-1'):
            self.assertNotIn(secret, encoded)

    def test_projection_matches_the_frozen_json_schema_when_available(self):
        value, reviewed = reviewed_candidate()
        projection = projection_of(reviewed, value)
        try:
            import jsonschema
        except ImportError:
            self.skipTest('jsonschema is not installed')
        schema = json.loads((ROOT / 'kiosk/maintenance/review_ui/projection-v1.schema.json')
                            .read_text(encoding='utf-8'))
        jsonschema.validate(projection, schema)

    def test_bounds_unknown_kinds_and_control_text_are_refused(self):
        value, reviewed = reviewed_candidate()
        oversized = deepcopy(value)
        oversized.document['targets'] = [deepcopy(value.document['targets'][0]) for _ in range(101)]
        with self.assertRaisesRegex(inapp_publisher.MaintenanceError, 'publisher_review_summary_refused'):
            projection_of(reviewed, oversized)
        parents = deepcopy(value)
        parents.document['plan']['parents'] = ['%064x' % index for index in range(33)]
        with self.assertRaisesRegex(inapp_publisher.MaintenanceError, 'publisher_review_summary_refused'):
            projection_of(reviewed, parents)
        unknown = deepcopy(value)
        unknown.document['revision']['plan']['included'][0]['id'] = 'unknown-' + '0' * 32
        with self.assertRaisesRegex(inapp_publisher.MaintenanceError, 'publisher_review_summary_refused'):
            projection_of(reviewed, unknown)
        control = deepcopy(value)
        control.document['plan']['user_id'] = 'staff\x01'
        with self.assertRaisesRegex(inapp_publisher.MaintenanceError, 'publisher_review_summary_refused'):
            projection_of(reviewed, control)
        duplicate = deepcopy(value)
        duplicate.document['plan']['targets'].append(deepcopy(value.document['plan']['targets'][0]))
        with self.assertRaisesRegex(inapp_publisher.MaintenanceError, 'publisher_review_summary_refused'):
            projection_of(reviewed, duplicate)
        reason = deepcopy(value)
        reason.document['revision']['plan']['excluded'][0]['reason'] = 'server text'
        with self.assertRaisesRegex(inapp_publisher.MaintenanceError, 'publisher_review_summary_refused'):
            projection_of(reviewed, reason)

    def test_numeric_events_id_is_supported_in_the_exact_review(self):
        value, reviewed = reviewed_candidate()
        value.document['revision']['plan']['included'][0]['id'] = '1'
        included = projection_of(reviewed, value)['included']
        self.assertEqual([(row['id'], row['kind']) for row in included], [('1', 'event')])


    def test_terminal_refusal_projection_is_empty_and_stable(self):
        path = EVIDENCE / 'outcome-b/native-check/projection-refused.json'
        if not path.is_file():
            self.skipTest('terminal projection fixture not present')
        projection = json.loads(path.read_text(encoding='utf-8'))
        self.assertIn(projection['state'], ('refused', 'expired', 'cancelled'))
        self.assertIsNone(projection['plan'])
        for name in ('targets', 'included', 'excluded', 'package_files'):
            self.assertEqual(projection[name], [])
        self.assertEqual(projection['counts'], {'targets': 0, 'included': 0, 'excluded': 0,
                                                'package_files': 0, 'settings_version': 0})
        self.assertEqual(projection['result']['state'], 'refused')
        self.assertIn(projection['result']['reason'],
                      ('cancelled', 'expired', 'changed_plan', 'changed_session',
                       'changed_authority', 'changed_package', 'approval_refused', 'unavailable'))
        self.assertNotIn('candidate', json.dumps(projection))


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.config = SimpleNamespace(maintenance_origin=ORIGIN)
        self.status = {'device_id': 'device-1', 'user_id': 'staff-1', 'role': 'staff',
                       'group_id': 'group-1', 'origin': ORIGIN, 'policy_version': 2,
                       'expires': 9999999999}

    def worker(self, bridge=None):
        return inapp_publisher._Worker(self.config, bridge or Bridge())

    def exchange(self, raw, **stages):
        operations = {'load_config': Mock(return_value=self.config),
                      'probe_publisher': Mock(return_value=(Mock(), self.status, {})),
                      '_bridge': Mock(return_value=Bridge())}
        operations.update(stages)
        output = io.StringIO()
        with patch.multiple(inapp_publisher, **operations):
            code = inapp_publisher.serve(Path(tempfile.gettempdir()), output_stream=output,
                                         input_stream=io.StringIO(raw))
        return code, [json.loads(line) for line in output.getvalue().splitlines()]

    def test_status_is_read_only_and_never_calls_the_publisher_bridge(self):
        bridge = Bridge()
        with patch.object(inapp_publisher, 'probe_publisher',
                          return_value=(Mock(), self.status, {})) as probe:
            result = self.worker(bridge).handle({'op': 'status'})
        self.assertEqual(result['result'], 'status')
        self.assertEqual(set(result['status']), set(self.status))
        probe.assert_called_once_with(self.config)
        self.assertEqual(bridge.opened, [])
        self.assertEqual(bridge.published, [])

    def test_review_is_explicit_and_returns_only_the_bounded_projection(self):
        bridge = Bridge()
        worker = self.worker(bridge)
        with patch.object(inapp_publisher, 'projection_v1', return_value={'version': 1}) as projection:
            result = worker.handle({'op': 'review', 'link': LINK})
        self.assertEqual(bridge.opened, [(LINK, True)])
        self.assertEqual(result['result'], 'reviewed')
        self.assertEqual(result['projection'], {'version': 1})
        self.assertEqual(result['target_count'], 1)
        projection.assert_called_once_with(bridge.held)

    def test_publish_returns_generation_and_target_count_only(self):
        bridge = Bridge()
        worker = self.worker(bridge)
        with patch.object(inapp_publisher, 'projection_v1', return_value={'version': 1}):
            worker.handle({'op': 'review', 'link': LINK})
        with self.assertRaisesRegex(inapp_publisher.MaintenanceError, 'publisher_review_required'):
            worker.handle({'op': 'publish', 'candidate': '0' * 64})
        result = worker.handle({'op': 'publish', 'candidate': '1' * 64})
        self.assertEqual(result, {'ok': True, 'result': 'approved', 'generation': 4, 'target_count': 1})
        self.assertEqual(bridge.published, [bridge.held])
        self.assertEqual(bridge.discarded, [bridge.held])

    def test_retryable_failure_keeps_one_signed_plan_for_exact_retry(self):
        bridge = Bridge()
        bridge.failure = TransportError('server_temporarily_unavailable', status=503)
        worker = self.worker(bridge)
        with patch.object(inapp_publisher, 'projection_v1', return_value={'version': 1}):
            worker.handle({'op': 'review', 'link': LINK})
        failed = worker.handle({'op': 'publish', 'candidate': '1' * 64})
        self.assertEqual(failed, {'ok': False, 'error': 'server_temporarily_unavailable',
                                  'retryable': True})
        self.assertEqual(bridge.discarded, [])
        bridge.failure = None
        result = worker.handle({'op': 'retry', 'candidate': '1' * 64})
        self.assertEqual(result, {'ok': True, 'result': 'approved', 'generation': 5, 'target_count': 1})
        self.assertEqual(bridge.retried, [True])
        self.assertEqual(bridge.discarded, [bridge.held])

    def test_arbitrary_operations_extra_fields_and_links_are_refused(self):
        worker = self.worker()
        for request in ({'op': 'sign'}, {'op': 'review'}, {'op': 'status', 'key': 'x'},
                        {'op': 'quit', 'candidate': 'x'}, {'op': 'publish', 'candidate': 'x', 'extra': 1}):
            with self.subTest(request=request), \
                    self.assertRaisesRegex(inapp_publisher.MaintenanceError,
                                           'publisher_worker_request_refused'):
                worker.handle(request)
        bridge = PublisherBridge(Mock(), None, Path(tempfile.gettempdir()),
                                 lambda: 100, maintenance_origin=ORIGIN, maintenance_ca='x')
        for link in ('https://192.168.1.165:8443/?kiosk_app=publication-v1', 'kiosk://roaming/page',
                     LINK.replace('&expires=', '&expires=1&expires=')):
            with self.subTest(link=link), self.assertRaises(ValueError):
                bridge._page_link(link)

    def test_worker_stream_refuses_duplicate_and_unknown_requests(self):
        with patch.object(inapp_publisher, 'MAX_WORKER_LINE', 40):
            code, lines = self.exchange('{"op":"status"}\n{"op":"status","op":"status"}\n'
                                        '{"op":"unknown"}\n' + '?' * 41 + '\n{"op":"quit"}\n')
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], {'type': 'ready', 'ok': True, 'status': self.status})
        self.assertEqual(lines[1], {'type': 'result', 'ok': True, 'result': 'status',
                                    'status': self.status})
        self.assertEqual(lines[2:-1], [{'type': 'result', 'ok': False, 'phase': 'request',
                                        'error': 'publisher_worker_request_refused'}] * 3)
        self.assertEqual(lines[-1], {'type': 'result', 'ok': True, 'result': 'quit'})

    def test_worker_startup_phases_and_bounded_labels(self):
        for operation, phase, message, label in (
                ('load_config', 'config', 'maintenance_config_required', 'maintenance_config_required'),
                ('probe_publisher', 'grant', LINK, 'publisher_worker_refused'),
                ('_bridge', 'worker_init', 'x' * 65, 'publisher_worker_refused')):
            with self.subTest(operation=operation):
                fail = Mock(side_effect=inapp_publisher.MaintenanceError(message))
                code, lines = self.exchange('', **{operation: fail})
                self.assertEqual(code, 1)
                self.assertEqual(lines, [{'type': 'ready', 'ok': False, 'phase': phase,
                                          'error': label}])

    def test_worker_result_phases_keep_retry_and_happy_response_contract(self):
        bridge = Bridge()
        bridge.open_page = Mock(side_effect=[TransportError(LINK), bridge.held, bridge.held])
        bridge.failure = TransportError(LINK, status=503)
        bridge.retry = Mock(side_effect=[TransportError(LINK, status=429), {'distribution': {}}])
        review = {'op': 'review', 'link': LINK}
        retry = {'op': 'retry', 'candidate': bridge.held.identity}
        requests = [{'op': 'status'}, review, review, {'op': 'review'}, review,
                    {'op': 'open-editor', 'link': EDITOR_LINK},
                    {'op': 'publish', 'candidate': bridge.held.identity}, retry, retry]
        probe = Mock(side_effect=[(Mock(), self.status, {}),
                                  inapp_publisher.MaintenanceError('maintenance_grant_required')])
        with patch.object(inapp_publisher, 'projection_v1', side_effect=[
                inapp_publisher.MaintenanceError('publisher_review_summary_refused'), {'version': 1}]), \
                patch.object(inapp_publisher._Editor, 'open',
                             side_effect=inapp_publisher.MaintenanceError('publisher_editor_open_refused')):
            code, lines = self.exchange(''.join(json.dumps(value) + '\n' for value in requests),
                                        probe_publisher=probe, _bridge=Mock(return_value=bridge))
        self.assertEqual(code, 0)
        self.assertEqual(lines[5], {'type': 'result', 'ok': True, 'result': 'reviewed',
                                    'projection': {'version': 1}, 'target_count': 1})
        failures = [line for line in lines if line['ok'] is False]
        self.assertEqual([(line['phase'], line['error'], line.get('retryable')) for line in failures], [
            ('status', 'maintenance_grant_required', None),
            ('review_plan', 'network_unavailable', None),
            ('review_projection', 'publisher_review_summary_refused', None),
            ('request', 'publisher_worker_request_refused', None),
            ('editor_open', 'publisher_editor_open_refused', None),
            ('publish', 'server_temporarily_unavailable', True),
            ('retry', 'server_temporarily_unavailable', True),
            ('approval_response', 'publisher_approval_not_acknowledged', None),
        ])
        self.assertNotIn(LINK, json.dumps(lines))


class EditorTests(unittest.TestCase):
    def setUp(self):
        self.config = SimpleNamespace(maintenance_origin=ORIGIN, ca_pem='ca',
                                      publisher_root=Path(tempfile.gettempdir()))

    def test_editor_open_signs_only_the_fixed_page_editor_open_purpose(self):
        transport = EditorTransport()
        publisher = EditorPublisher()

        def transport_factory(token):
            transport.token = token
            return transport

        with patch.object(inapp_publisher.authority, 'signed',
                          return_value={'payload': 'proof', 'signature': 'signature'}) as signed:
            editor = inapp_publisher._Editor(
                self.config, transport_factory=transport_factory,
                publisher_factory=lambda root: publisher, clock=lambda: 100)
            result = editor.open(EDITOR_LINK)
        self.assertEqual(result, {'ok': True, 'result': 'editor_opened'})
        self.assertEqual(transport.token, 'a' * 64)
        self.assertEqual(transport.path, '/api/page/editor/open')
        self.assertTrue(transport.authenticated)
        self.assertEqual(transport.body, {'approval': {'payload': 'proof', 'signature': 'signature'},
                                          'chain': ['device-envelope']})
        self.assertEqual(signed.call_args.args[1], 'page-editor-open')
        self.assertEqual(signed.call_args.args[2], {
            'purpose': 'pages-editor',
            'token_sha256': sha(('a' * 64).encode('ascii')),
            'maintenance_origin': ORIGIN, 'content_origin': ORIGIN})
        self.assertTrue(publisher.permission_checked)

    def test_editor_link_rejects_page_query_duplicates_and_wrong_origin(self):
        values = (
            LINK,
            EDITOR_LINK.replace('/editor#', '/page#'),
            EDITOR_LINK.replace('/editor#', '/editor?x#'),
            EDITOR_LINK.replace('&token=', '&token=extra&token='),
            EDITOR_LINK + '&extra=1',
            EDITOR_LINK.replace('&expires=9999999999', '&expires=1'),
        )
        for value in values:
            with self.subTest(value=value), \
                    self.assertRaisesRegex(inapp_publisher.MaintenanceError,
                                           'publisher_editor_link_refused|publisher_editor_link_expired'):
                inapp_publisher._editor_link(value, 100)

    def test_editor_open_refuses_wrong_scope_and_non_opened_response(self):
        with self.assertRaisesRegex(inapp_publisher.MaintenanceError,
                                    'publisher_content_origin_refused'):
            inapp_publisher._Editor(
                self.config, transport_factory=lambda token: EditorTransport(),
                publisher_factory=lambda root: EditorPublisher('https://evil.example'),
                clock=lambda: 100).open(EDITOR_LINK)
        wrong_maintenance = EDITOR_LINK.replace('maintenance_origin=https%3A%2F%2F192.168.1.165%3A8443',
                                                'maintenance_origin=https%3A%2F%2Fevil.example')
        with self.assertRaisesRegex(inapp_publisher.MaintenanceError,
                                    'publisher_maintenance_origin_refused'):
            inapp_publisher._Editor(
                self.config, transport_factory=lambda token: EditorTransport(),
                publisher_factory=lambda root: EditorPublisher(),
                clock=lambda: 100).open(wrong_maintenance)
        transport = EditorTransport({'version': 1, 'state': 'missing'})
        with patch.object(inapp_publisher.authority, 'signed',
                          return_value={'payload': 'proof', 'signature': 'signature'}), \
                self.assertRaisesRegex(inapp_publisher.MaintenanceError,
                                       'publisher_editor_open_refused'):
            inapp_publisher._Editor(
                self.config, transport_factory=lambda token: transport,
                publisher_factory=lambda root: EditorPublisher(),
                clock=lambda: 100).open(EDITOR_LINK)

    def test_worker_open_editor_is_explicit_and_bounded(self):
        editor = FakeEditor()
        worker = inapp_publisher._Worker(self.config, Bridge(), editor=editor)
        self.assertEqual(worker.handle({'op': 'open-editor', 'link': EDITOR_LINK}),
                         {'ok': True, 'result': 'editor_opened'})
        self.assertEqual(editor.links, [EDITOR_LINK])
        for request in ({'op': 'open-editor'}, {'op': 'open-editor', 'link': EDITOR_LINK, 'extra': 1},
                        {'op': 'open-editor', 'link': 1}):
            with self.subTest(request=request), \
                    self.assertRaisesRegex(inapp_publisher.MaintenanceError,
                                           'publisher_worker_request_refused'):
                worker.handle(request)


class ReviewAssetTests(unittest.TestCase):
    def assets(self, root):
        names = build_windows_delivery.REVIEW_RUNTIME + (
            build_windows_delivery.REVIEW_SCHEMA, build_windows_delivery.REVIEW_MANIFEST)
        payloads = {name: ('payload:' + name).encode() for name in names}
        files = {name: {'size': len(payload), 'sha256': sha(payload)}
                 for name, payload in payloads.items() if name != build_windows_delivery.REVIEW_MANIFEST}
        manifest = {'version': 1, 'origin': build_windows_delivery.REVIEW_ORIGIN,
                    'runtime': list(build_windows_delivery.REVIEW_RUNTIME),
                    'schema': build_windows_delivery.REVIEW_SCHEMA, 'files': files}
        for name in names:
            if name == build_windows_delivery.REVIEW_MANIFEST:
                payload = json.dumps(manifest).encode()
            else:
                payload = payloads[name]
            (root / name).write_bytes(payload)
        return root

    def test_exact_set_is_required_and_hashes_are_verified(self):
        with tempfile.TemporaryDirectory() as temp:
            root = self.assets(Path(temp))
            runtime, identity = build_windows_delivery.collect_review_ui(root)
            self.assertEqual(set(runtime), set(build_windows_delivery.REVIEW_RUNTIME))
            self.assertEqual(identity['origin'], 'https://review.kiosk.invalid')
            self.assertEqual(identity['runtime']['index.html'],
                             sha((root / 'index.html').read_bytes()))
            with (root / 'index.html').open('ab') as stream:
                stream.write(b'x')
            with self.assertRaisesRegex(RuntimeError, 'hash mismatch'):
                build_windows_delivery.collect_review_ui(root)

    def test_missing_extra_and_link_members_are_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            root = self.assets(Path(temp))
            (root / 'review.css').unlink()
            with self.assertRaisesRegex(RuntimeError, 'asset set is not exact'):
                build_windows_delivery.collect_review_ui(root)
        with tempfile.TemporaryDirectory() as temp:
            root = self.assets(Path(temp))
            (root / 'extra.js').write_text('x')
            with self.assertRaisesRegex(RuntimeError, 'asset set is not exact'):
                build_windows_delivery.collect_review_ui(root)

    def test_final_evidence_fixture_is_consistent_when_present(self):
        fixture = FINAL_REVIEW_FIXTURE
        if not fixture.is_dir():
            self.skipTest('final evidence fixture not present')
        runtime, identity = build_windows_delivery.collect_review_ui(fixture)
        self.assertEqual(set(runtime), set(build_windows_delivery.REVIEW_RUNTIME))
        self.assertEqual(identity['origin'], 'https://review.kiosk.invalid')
        self.assertEqual(identity['manifest_sha256'], FINAL_REVIEW_MANIFEST_SHA256)
        self.assertEqual(identity['runtime']['index.html'],
                         'ac7d3e35d67eebcafbd457b61e295c34b9d8f087225dbf2a9e73e7e23af0a343')
        self.assertEqual(identity['runtime']['review.js'],
                         '6f0878c0da78c82c72c58ab9b8d3bd98c788fea87fa6e76a0bebe010e75416a9')


class NativeSourceTests(unittest.TestCase):
    def test_native_status_exposes_the_existing_review_trace_and_handoff_count(self):
        source = (ROOT / 'kiosk/display/windows/AdminWindow.cs').read_text(encoding='utf-8')
        report = source[source.index('void Report('):source.index('void Status()')]
        self.assertIn('blocked_handoffs = blockedHandoffs', report)
        self.assertIn('review_operation_id = reviewDiagnosticOperation.HasValue ? reviewDiagnosticOperation.Value.ToString("N") : null',
                      report)
        failure = source[source.index('void PublisherStatus('):source.index('void ShowBanner(')]
        self.assertIn('operation_id = diagnosticOperation.HasValue ? diagnosticOperation.Value.ToString("N") : null',
                      failure)
        self.assertIn('diagnosticOperation);', failure)

    def test_native_retry_restores_the_exact_publication_profile(self):
        source = (ROOT / 'kiosk/display/windows/AdminWindow.cs').read_text(encoding='utf-8')
        retry = source[source.index('static string RetryTarget('):source.index('static string FailureMessage(')]
        self.assertIn('path == "/" || path == "/device-access/open"', retry)
        self.assertIn('return origin.AbsoluteUri + "?kiosk_app=publication-v1";', retry)
        self.assertIn('RetryTarget(origin, maintenance, lastUriPath, lastWebError.Length != 0)', retry)

    def test_installed_worker_and_cancelled_handoff_keep_native_review(self):
        source = (ROOT / 'kiosk/display/windows/AdminWindow.cs').read_text(encoding='utf-8')
        worker = source[source.index('static class MaintenanceWorker'):
                        source.index('sealed class MaintenanceHandoff')]
        self.assertIn('Path.Combine(directory, "..", "KioskConnect.exe")', worker)
        self.assertIn('FileAttributes.ReparsePoint', worker)
        navigation = source[source.index('core.NavigationStarting +='):
                            source.index('core.LaunchingExternalUriScheme +=')]
        self.assertIn('cancelledHandoffNavigationId = e.NavigationId;', navigation)
        self.assertIn('e.NavigationId == cancelledHandoffNavigationId', navigation)
        self.assertIn('e.WebErrorStatus == CoreWebView2WebErrorStatus.OperationCanceled) return;', navigation)

    def test_main_area_webview_and_strict_local_contract(self):
        source = (ROOT / 'kiosk/display/windows/AdminWindow.cs').read_text(encoding='utf-8')
        self.assertIn('const string ReviewOrigin = "https://review.kiosk.invalid";', source)
        self.assertIn('const string ReviewEntry = ReviewOrigin + "/index.html";', source)
        for path in ('/confirm', '/cancel', '/return', '/retry'):
            self.assertIn('"' + path + '"', source)
        self.assertIn('e.IsUserInitiated && !e.IsRedirected', source)
        self.assertIn("default-src 'none'; script-src 'self'", source)
        self.assertIn('body["plan"] = null;', source)
        self.assertIn('bool terminal = reviewState == "refused"', source)
        self.assertIn('value as System.Collections.IEnumerable', source)
        self.assertIn('ReviewProjection.TryParse', source)
        self.assertIn('ReviewAssets.TryLoad', source)
        self.assertNotIn('new LegacyUnusedReviewForm(', source)
        self.assertNotIn('AddHostObjectToScript', source)
        self.assertNotIn('IsWebMessageEnabled = true', source)
        self.assertNotIn('InAppPublicationForm', source)

    def test_signing_ingress_remains_root_marker_only(self):
        source = (ROOT / 'kiosk/display/windows/AdminWindow.cs').read_text(encoding='utf-8')
        block = source[source.index('void TryBeginMaintenanceReview'):source.index('void BeginLocalReview')]
        self.assertIn('ExactMaintenancePage(committedTopUri)', block)
        self.assertIn('ExactMaintenancePage(core.Source)', block)
        marker = source[source.index('bool ExactMaintenancePage'):source.index('void TryBeginMaintenanceReview')]
        self.assertIn('ExactMaintenanceEntry(origin, value)', marker)
        self.assertIn('uri.AbsolutePath != "/"', marker)
        self.assertIn('return uri.Query == "?kiosk_app=publication-v1";', marker)
        self.assertNotIn('uri.Query.Length == 0', marker)

    def test_local_review_rejects_any_query_delimiter(self):
        source = (ROOT / 'kiosk/display/windows/AdminWindow.cs').read_text(encoding='utf-8')
        block = source[source.index('static bool CleanReviewQuery'):
                       source.index('static bool SameReviewEntry')]
        self.assertIn("uri.Query.Length == 0 && uri.OriginalString.IndexOf('?') < 0", block)
        self.assertNotIn('uri.Query == "?"', block)

    def test_editor_admission_is_native_only_and_returns_to_pages(self):
        source = (ROOT / 'kiosk/display/windows/AdminWindow.cs').read_text(encoding='utf-8')
        block = source[source.index('void TryBeginMaintenanceEditor'):
                       source.index('// Local final-review page')]
        self.assertIn('MaintenanceHandoff.TryParseEditor', block)
        self.assertIn('ExactMaintenancePage(committedTopUri)', block)
        self.assertIn('ExactMaintenancePage(core.Source)', block)
        self.assertIn('client.Request("open-editor"', block)
        self.assertIn('origin.AbsoluteUri + "pages"', block)
        self.assertIn('core.Navigate', block)
        self.assertNotIn('LegacyUnusedReviewForm', block)
        self.assertNotIn('InAppPublicationForm', block)

        python = (ROOT / 'kiosk/display/inapp_publisher.py').read_text(encoding='utf-8')
        block = python[python.index('def _editor_open_approval'):
                       python.index('class _Editor')]
        self.assertIn("'page-editor-open'", block)
        self.assertIn("'purpose': 'pages-editor'", block)
        self.assertIn("'token_sha256'", block)
        self.assertNotIn('page_signed', block)
        self.assertNotIn('publish_page', block)


class LauncherTests(unittest.TestCase):
    def test_connect_ui_uses_a_separate_maintenance_session(self):
        from kiosk.display.connect_ui import Window

        connection = Mock()
        connection.shell = Path(r'C:\candidate\shell\KioskOfflineDisplay.exe')
        connection.root = Path(tempfile.gettempdir()) / 'kiosk-maintenance-ui-test'
        window = object.__new__(Window)
        window.connection, window.admin_session = connection, Mock()
        window.maintenance_session, window.status = None, Mock()
        fake = Mock()
        with patch('kiosk.display.inapp_publisher.MaintenanceSession', return_value=fake) as factory:
            window.maintenance()
        factory.assert_called_once_with(connection.shell, connection.root)
        fake.open.assert_called_once_with()
        self.assertNotEqual(window.maintenance_session, window.admin_session)
        fake.open.side_effect = inapp_publisher.MaintenanceError('maintenance_grant_required')
        window.maintenance()
        self.assertIn('publisher-grant', window.status.set.call_args.args[0])

    def test_maintenance_clock_refusal_uses_the_existing_time_event(self):
        import queue
        from kiosk.display import connect_ui

        window = object.__new__(connect_ui.Window)
        window.connection = Mock(root=Path('site'))
        window.status, window._open_maintenance = Mock(), Mock()
        window.closing, window.maintenance_lookup = False, True
        window.maintenance_events = queue.Queue()
        with patch.object(connect_ui, 'native_voucher', side_effect=inapp_publisher.MaintenanceError('time_required')):
            window._lookup_maintenance_access()
        window._finish_maintenance_access()

        self.assertFalse(window.maintenance_lookup)
        window.connection.emit.assert_called_once_with('time_required', operation='maintenance')
        self.assertIn('Подтвердить время', connect_ui.MESSAGES['time_required'])
        window.status.set.assert_not_called()
        window._open_maintenance.assert_not_called()

    def test_worker_flag_is_dispatched_before_the_tk_parser(self):
        from kiosk.display import connect_ui
        with patch('sys.argv', ['KioskConnect.exe', '--inapp-publisher', '--root', 'C:\\root']), \
                patch('kiosk.display.inapp_publisher.main', return_value=7) as worker:
            self.assertEqual(connect_ui.main(), 7)
        worker.assert_called_once_with(['--inapp-publisher', '--root', 'C:\\root'])


if __name__ == '__main__':
    unittest.main()
