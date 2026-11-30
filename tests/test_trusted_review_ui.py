"""Focused checks for the packaged local final-review UI assets."""
import hashlib
import json
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
REVIEW = ROOT / 'kiosk' / 'maintenance' / 'review_ui'
RUNTIME = ('index.html', 'review.css', 'review.js', 'messages.json')
SCHEMA = 'projection-v1.schema.json'


def read(name):
    return (REVIEW / name).read_text(encoding='utf-8')


class TrustedReviewUiTests(unittest.TestCase):
    def test_exact_asset_set_and_runtime_hashes(self):
        self.assertEqual(
            {item.name for item in REVIEW.iterdir() if item.is_file()},
            set(RUNTIME) | {SCHEMA, 'review-assets.json'})
        manifest = json.loads(read('review-assets.json'))
        self.assertEqual(manifest['version'], 1)
        self.assertEqual(manifest['origin'], 'https://review.kiosk.invalid')
        self.assertEqual(tuple(manifest['runtime']), RUNTIME)
        self.assertEqual(manifest['schema'], SCHEMA)
        for name in RUNTIME + (SCHEMA,):
            with self.subTest(name=name):
                payload = (REVIEW / name).read_bytes()
                entry = manifest['files'][name]
                self.assertEqual(entry['size'], len(payload))
                self.assertEqual(entry['sha256'], hashlib.sha256(payload).hexdigest())

    def test_local_page_has_only_exact_links_and_no_forms(self):
        page = read('index.html')
        for path in ('/cancel', '/return', '/retry'):
            self.assertIn(f'="{path}"', page)
        self.assertNotIn('="/confirm"', page)
        self.assertNotIn('<form', page)
        self.assertNotIn('method="get"', page)
        self.assertNotIn('action=', page)
        self.assertNotIn('http://', page)
        self.assertNotIn('https://', page)
        self.assertIn('id="consent"', page)
        self.assertNotIn('checked', page)
        self.assertIn('role="status"', page)
        self.assertIn('aria-live="polite"', page)
        self.assertIn('aria-labelledby="result-title"', page)
        self.assertIn('<main', page)
        self.assertIn('<html lang="en">', page)
        self.assertIn("default-src 'none'", page)
        self.assertIn("frame-ancestors 'none'", page)
        self.assertIn("form-action 'self'", page)

    def test_script_is_local_text_only_and_has_no_signing_surface(self):
        script = read('review.js')
        for forbidden in ('innerHTML', 'outerHTML', 'eval(', 'new Function', 'document.write',
                          'window.open', 'localStorage', 'sessionStorage', 'postMessage',
                          'XMLHttpRequest', 'WebSocket', 'addJavascriptInterface',
                          'window.chrome.webview', 'hostObject', 'importScripts',
                          'WebCrypto', 'crypto.subtle'):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, script)
        self.assertNotIn('http://', script)
        self.assertNotIn('https://', script)
        self.assertEqual(script.count('await fetch('), 1)
        self.assertIn("fetchJson('/messages.json'", script)
        self.assertIn("fetchJson('/projection.json'", script)
        self.assertIn("credentials: 'omit'", script)
        self.assertIn("redirect: 'error'", script)
        self.assertIn("cache: 'no-store'", script)
        self.assertIn("pending_retry", script)
        self.assertIn("generation", script)
        self.assertIn("target_count", script)
        self.assertNotIn("result.package_id", script)
        self.assertIn('values.plan === null', script)
        self.assertIn('checkbox.checked', script)
        self.assertIn("link.setAttribute('href', '/confirm')", script)

    def test_retry_control_is_revealed_only_for_a_pending_retry(self):
        page = read('index.html')
        script = read('review.js')
        styles = read('review.css')
        retry_control = re.search(r'<a\b[^>]*\bhref="/retry"[^>]*>', page)
        self.assertIsNotNone(retry_control)
        element_id = re.search(r'\bid="([^"]+)"', retry_control.group(0))
        self.assertIsNotNone(element_id)
        self.assertRegex(retry_control.group(0), r'\bhidden\b')
        self.assertIn(f"show('{element_id.group(1)}', state === 'pending_retry');", script)
        self.assertRegex(styles, r'\.button-link\[hidden\]\s*\{\s*display:\s*none;')

    def test_messages_cover_both_locales_and_stable_codes(self):
        messages = json.loads(read('messages.json'))
        self.assertEqual(messages['version'], 1)
        self.assertEqual(messages['default'], 'en')

        def paths(value, prefix=''):
            result = []
            for key in sorted(value):
                path = prefix + '.' + key if prefix else key
                if isinstance(value[key], dict):
                    result.extend(paths(value[key], path))
                else:
                    result.append(path)
            return result

        self.assertEqual(paths(messages['locales']['en']), paths(messages['locales']['ru']))
        for code in ('cancelled', 'expired', 'changed_plan', 'changed_session',
                     'changed_authority', 'changed_package', 'approval_refused',
                     'unavailable'):
            self.assertIn(code, messages['locales']['en']['reasons'])
            self.assertIn(code, messages['locales']['ru']['reasons'])
        for code in ('projection_load_failed', 'projection_invalid',
                     'messages_load_failed', 'messages_invalid'):
            self.assertIn(code, messages['locales']['en']['errors'])
            self.assertIn(code, messages['locales']['ru']['errors'])

    def test_schema_is_strict_and_allows_terminal_pre_review_refusal(self):
        schema = json.loads(read(SCHEMA))
        self.assertFalse(schema['additionalProperties'])
        self.assertEqual(schema['properties']['version']['const'], 1)
        states = schema['properties']['state']['enum']
        self.assertIn('pending_retry', states)
        self.assertEqual(set(states), {'review', 'submitting', 'pending_retry', 'approved',
                                       'refused', 'expired', 'cancelled'})
        self.assertIn({'type': 'null'}, schema['properties']['plan']['oneOf'])
        for definition in ('plan', 'target', 'includedObject', 'excludedObject',
                           'packageFile', 'approvedResult', 'refusedResult'):
            with self.subTest(definition=definition):
                self.assertFalse(schema['$defs'][definition]['additionalProperties'])
        approved = schema['$defs']['approvedResult']['properties']
        self.assertEqual(set(approved), {'state', 'generation', 'target_count'})
        self.assertNotIn('package_id', approved)
        self.assertEqual(schema['properties']['targets']['maxItems'], 100)
        self.assertEqual(schema['properties']['package_files']['maxItems'], 512)

    def test_styles_support_keyboard_reflow_and_contrast(self):
        styles = read('review.css')
        for selector in (':focus-visible', 'prefers-reduced-motion', 'prefers-contrast',
                         '@media (max-width: 34rem)', '.button-link[aria-disabled="true"]'):
            with self.subTest(selector=selector):
                self.assertIn(selector, styles)
        self.assertIn('min-height: 2.75rem', styles)


if __name__ == '__main__':
    unittest.main()
