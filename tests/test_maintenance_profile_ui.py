import re
import unittest
from pathlib import Path

from flask import Flask, render_template

from kiosk.maintenance.content import ContentClient
from kiosk.publication.service_api import preview_media


ROOT = Path(__file__).resolve().parents[1]
KIOSK = ROOT / 'kiosk' / 'maintenance'
TEMPLATE = KIOSK / 'templates' / 'maintenance.html'
SCRIPT = KIOSK / 'static' / 'maintenance.js'
STYLES = KIOSK / 'static' / 'maintenance.css'
SERVICE = KIOSK / 'service.py'
CONTENT = KIOSK / 'content.py'
CONTENT_API = ROOT / 'kiosk' / 'publication' / 'service_api.py'
PAGE_LIBRARY = ROOT / 'kiosk' / 'templates' / 'page_library.html'
PAGE_PREVIEW = ROOT / 'kiosk' / 'templates' / 'page_target_preview.html'


def render_page(path, *, mvp_feed=False):
    app = Flask(__name__, template_folder=str(TEMPLATE.parent))
    app.config['MVP_FEED'] = mvp_feed
    with app.test_request_context(path):
        return render_template('maintenance.html', csrf='test-csrf')


def function_source(name, following):
    source = SCRIPT.read_text(encoding='utf-8')
    start = source.index(f'function {name}(')
    end = source.index(following, start)
    return source[start:end]


class MaintenanceProfileUiTests(unittest.TestCase):
    def test_mvp_role_navigation_and_code_help_are_presentation_only(self):
        page = render_page('/?kiosk_app=publication-v1', mvp_feed=True)
        for area, panel in (('feed', 'feed-article'), ('screens', 'connections-article'),
                            ('settings', 'maintenance-article')):
            with self.subTest(area=area):
                self.assertIn(f'id="mvp-area-{area}"', page)
                self.assertRegex(page, rf'id="{panel}"[^>]+data-mvp-panel="{area}"')
        self.assertIn('placeholder="XXX-XXX"', page)
        self.assertIn('href="kiosk://device-access/scan"', page)
        self.assertIn('Сеансы и подключения браузера', page)
        compatible = render_page('/?kiosk_app=publication-v1')
        self.assertNotIn('id="mvp-workspace-nav"', compatible)
        self.assertNotIn('placeholder="XXX-XXX"', compatible)
        self.assertIn('id="review-connection-form"', compatible)
        self.assertIn('id="mvp-pages-panel"', page)
        self.assertIn('id="pages-open"', page)

    def test_exact_marker_is_presentation_only(self):
        exact = render_page('/?kiosk_app=publication-v1')
        self.assertIn('data-kiosk-app="publication-v1"', exact)

        for path in ('/', '/?kiosk_app=other', '/?kiosk_app=publication-v1&extra=1',
                     '/other?kiosk_app=publication-v1'):
            with self.subTest(path=path):
                self.assertIn('data-kiosk-app=""', render_page(path))

    def test_shared_page_release_flow_is_exact_and_user_clicked(self):
        page = render_page('/?kiosk_app=publication-v1')
        for node in ('page-article', 'page-review', 'page-review-view', 'page-native-box',
                     'page-native-ticket', 'native-ticket-view'):
            self.assertIn(f'id="{node}"', page)
        self.assertIn('Review exact page release', page)
        self.assertIn('This browser never signs.', page)
        self.assertIn('page-native-box" class="hidden"', page)
        self.assertNotIn('href="kiosk://', page.replace('href="kiosk://device-access/scan"', '', 1))

        review = function_source('renderPageReview', 'function exactPageHandoff(')
        ticket = function_source('renderNativeTicket', '// -- API-driven flows')
        self.assertIn("document.createElement('a')", ticket)
        self.assertIn('link.href = ticket.handoff;', ticket)
        self.assertIn('Open exact native review', ticket)
        for forbidden in ('.click(', 'window.open', 'location.', 'submit('):
            self.assertNotIn(forbidden, ticket)
        self.assertIn('review.targets.length', review)
        self.assertIn('Included objects', review)
        self.assertIn('Excluded objects', review)
        self.assertIn('Package inventory', review)

    def test_native_handoff_does_not_require_optional_hosted_preview(self):
        source = SCRIPT.read_text(encoding='utf-8')
        controls = function_source('updatePageControls', 'function updatePagesControls(')
        self.assertNotIn('!state.pageReview', controls)
        self.assertIn('native.disabled = state.pagePublish !== true || !profile || pageNativePreparing;', controls)
        self.assertIn('setVisible(', controls)
        self.assertIn('page-native-box', controls)
        start = source.index('page-native-ticket')
        end = source.index('record-maintenance', start)
        handler = source[start:end]
        self.assertNotIn('!state.pageReview', handler)
        self.assertIn("api('/api/page/native-ticket', { parents: [] })", handler)

    def test_pages_entry_is_shared_and_server_gated(self):
        page = render_page('/?kiosk_app=publication-v1')
        self.assertIn('id="pages-article"', page)
        self.assertIn('id="pages-open"', page)
        self.assertIn('href="/pages"', page)
        self.assertIn('Open shared Pages editor', page)
        source = SCRIPT.read_text(encoding='utf-8')
        controls = function_source('updatePagesControls', 'function clearPageRelease(')
        self.assertIn('state.pagesEditor === true', controls)
        self.assertIn("open.setAttribute('href', '/pages')", controls)
        self.assertIn("open.removeAttribute('href')", controls)
        self.assertNotIn('state.user.role', controls)
        self.assertIn('data.pages_editor === true', source)
        service = SERVICE.read_text(encoding='utf-8')
        self.assertIn("pages_editor=(row['state'] == 'active'", service)
        self.assertIn('permissions.CONTENT_EDIT in scoped', service)
        self.assertIn('PAGES_EDITOR_ADAPTER', service)

    def test_device_editor_handoff_is_server_issued_and_user_clicked(self):
        page = render_page('/?kiosk_app=publication-v1')
        for node in ('pages-device-box', 'pages-device-ticket', 'pages-device-view'):
            self.assertIn(f'id="{node}"', page)
        self.assertIn('Prepare Pages editor on this device', page)
        self.assertNotIn('href="kiosk://', page.replace('href="kiosk://device-access/scan"', '', 1))

        source = SCRIPT.read_text(encoding='utf-8')
        controls = function_source('updatePagesControls', 'function clearPageRelease(')
        self.assertIn('document.body.dataset.kioskApp ===', controls)
        self.assertIn('open.setAttribute(\'href\', \'/pages\')', controls)
        self.assertIn('pages-device-box', controls)

        start = source.index("el('pages-device-ticket').addEventListener")
        end = source.index("el('record-maintenance').addEventListener", start)
        handler = source[start:end]
        self.assertIn("document.body.dataset.kioskApp !== 'publication-v1'", handler)
        self.assertIn("api('/api/page/editor/ticket', {})", handler)
        self.assertIn("api('/api/page/editor/status')", source)
        for forbidden in ('.click(', 'window.open', 'location.', 'submit('):
            self.assertNotIn(forbidden, handler)

        render = function_source('renderEditorTicket', 'function clearPagesDevice(')
        self.assertIn("document.createElement('a')", render)
        self.assertIn('link.href = ticket.handoff;', render)
        self.assertIn('Open Pages editor on this device', render)
        for forbidden in ('.click(', 'window.open', 'location.', 'submit('):
            self.assertNotIn(forbidden, render)
        self.assertIn("const prefix = 'kiosk://roaming/editor#';", source)
        self.assertNotIn("'kiosk://roaming/editor#' +", source)

    def test_final_handoff_requires_exact_publication_profile(self):
        source = SCRIPT.read_text(encoding='utf-8')
        controls = function_source('updatePageControls', 'function updatePagesControls(')
        self.assertIn("document.body.dataset.kioskApp === 'publication-v1'", controls)
        self.assertIn('!profile', controls)
        start = source.index("el('page-native-ticket').addEventListener")
        end = source.index("el('record-maintenance').addEventListener", start)
        self.assertIn("document.body.dataset.kioskApp !== 'publication-v1'",
                      source[start:end])

    def test_restricted_admin_actions_are_visible_but_disabled(self):
        page = render_page('/?kiosk_app=publication-v1')
        self.assertIn('id="admin-article"', page)
        self.assertIn('id="admin-controls" class="hidden"', page)
        self.assertIn('id="admin-disabled" class="restricted hidden"', page)
        for action in ('Create account', 'Block or unblock account', 'Assign grant',
                       'Show grants', 'Create team', 'Add or remove team member',
                       'Approve this terminal', 'Request signing-device enrollment'):
            with self.subTest(action=action):
                self.assertRegex(page, rf'<button type="button" disabled>{re.escape(action)}</button>')

    def test_page_control_uses_page_publish_and_forbidden_routes_are_absent(self):
        source = SCRIPT.read_text(encoding='utf-8')
        self.assertIn('data.page_publish === true', source)
        self.assertIn("el('page-native-ticket')", source)
        self.assertIn('/api/page/review', source)
        self.assertIn('/api/page/native-ticket', source)
        for forbidden in ('/api/page/publish', '/api/page/native/open',
                          '/api/page/native/package', '/api/page/native/approve',
                          'window.open', 'X-Kiosk-Content-Session'):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, source)
        start = source.index("el('page-review').addEventListener")
        end = source.index("el('record-maintenance').addEventListener", start)
        handlers = source[start:end]
        for forbidden in ('window.open', 'window.location', '.click(', 'location.href'):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, handlers)

    def test_admin_data_fetches_are_guarded_by_server_admin_projection(self):
        source = SCRIPT.read_text(encoding='utf-8')
        guard = source.index('if (data.admin) {')
        for call in ("const users = await api('/api/users')",
                     "const teams = await api('/api/teams')",
                     "const terminals = await api('/api/terminals')"):
            with self.subTest(call=call):
                self.assertGreater(source.index(call), guard)
        self.assertIn('renderAdminAccess(Boolean(data.admin))', source)
        self.assertNotIn("setVisible('admin-article', Boolean(data.admin))", source)

    def test_disabled_styles_and_compact_review_layout_exist(self):
        styles = STYLES.read_text(encoding='utf-8')
        for selector in ('button:disabled', '.release-targets', '.release-target',
                         '.restricted', '.disabled-actions', '.button-link'):
            with self.subTest(selector=selector):
                self.assertIn(selector, styles)

    def test_adapter_client_uses_only_fixed_typed_paths(self):
        client = object.__new__(ContentClient)
        calls = []

        def fake(method, path, payload=None, **kwargs):
            calls.append((method, path, payload, kwargs))
            if path.endswith('/page/whoami'):
                return {'version': 1, 'user_id': 'user', 'role': 'administrator'}
            if path.endswith('/page/objects'):
                return {'version': 1, 'objects': []}
            if path.endswith('/page/plan'):
                return {'version': 1, 'plan': {'included': [], 'excluded': []}}
            if path.endswith('/page/preview'):
                return {'version': 1, 'preview': {'page': {}, 'events': [], 'tags': []}}
            if path.endswith('/page/module/events'):
                return {'version': 1, 'module': {'enabled': True}}
            if path.endswith('/page/object/ready'):
                return {'version': 1, 'state': 'ready'}
            if path.endswith('/page/object'):
                return {'version': 1, 'version_number': 2}
            if path.endswith('/drafts'):
                return {'version': 1, 'objects': [], 'settings': {}}
            raise AssertionError(path)

        client._request = fake
        self.assertEqual(client.page_identity('s')['role'], 'administrator')
        self.assertEqual(client.page_objects('s'), [])
        self.assertEqual(client.save_page('s', 'page-a', 1, {'title': 'x'}, {}), 2)
        client.ready_page('s', 'page-a', 2)
        self.assertEqual(client.page_plan('s')['included'], [])
        client.page_preview('s', 'device', 'kiosk-portrait', 'a' * 64)
        client.page_module_status('s')
        client.set_page_module('s', 1, True)
        paths = [path for _, path, _, _ in calls]
        self.assertEqual(paths, [
            '/service/v1/page/whoami', '/service/v1/page/objects',
            '/service/v1/page/object', '/service/v1/page/object/ready',
            '/service/v1/page/plan', '/service/v1/page/preview',
            '/service/v1/page/module/events', '/service/v1/page/module/events',
        ])
        self.assertEqual(calls[2][2], {
            'secret': 's', 'identity': 'page-a', 'expected_version': 1,
            'payload': {'title': 'x'}, 'dependencies': {}})

    def test_preview_media_accepts_only_public_uploads(self):
        media = preview_media({'events': [
            {'image_tv': '/static/uploads/notice.png',
             'image_kiosk': 'https://private.invalid/secret.png',
             'image_thumb': '/static/uploads/../private.png'},
            {'image_tv': '/private/photo.png', 'image_kiosk': None,
             'image_thumb': '/static/uploads/other.png?token=x'},
        ]})
        self.assertEqual(media, {'/static/uploads/notice.png': 'static/uploads/notice.png'})

    def test_adapter_routes_preserve_content_conflict_codes(self):
        service = SERVICE.read_text(encoding='utf-8')
        for route in ("/editor/pages/objects/<identity>", "/editor/pages/objects/<identity>/ready",
                      "/editor/pages/plan", "/editor/pages/modules/events",
                      "/editor/pages/target-preview", "/editor/objects"):
            with self.subTest(route=route):
                self.assertIn(route, service)
        start = service.index("def pages_save_object(identity):")
        end = service.index("def pages_ready_object(identity):", start)
        block = service[start:end]
        self.assertIn('_content().save_page(', block)
        self.assertNotIn('except ContentRefused', block)
        self.assertIn("source='content'", service)
        self.assertIn("response = jsonify(version=1, error=error.code, source='content')",
                      service)

    def test_static_allowlist_and_media_origin_do_not_proxy_uploads(self):
        service = SERVICE.read_text(encoding='utf-8')
        for asset in ('css/base.css', 'css/page_grid.css', 'css/page_library.css',
                      'css/page_display.css', 'js/page_library.js', 'js/page_grid.js',
                      'js/page_display.js', 'js/page_target_preview.js'):
            with self.subTest(asset=asset):
                self.assertIn(f"'{asset}': '{asset}'", service)
        self.assertNotIn("'uploads/", service)
        self.assertNotIn('static/uploads', service)
        preview = PAGE_PREVIEW.read_text(encoding='utf-8')
        self.assertIn('media_origin', preview)
        self.assertIn('asset_origin', preview)
        self.assertIn('<base href=', preview)
        self.assertIn("img-src \"\n            + content_origin", service)
        self.assertIn("frame-ancestors 'none'", service)
        library = PAGE_LIBRARY.read_text(encoding='utf-8')
        self.assertIn('maintenance_return_url', library)
        self.assertIn('target_preview_url', library)


if __name__ == '__main__':
    unittest.main()
