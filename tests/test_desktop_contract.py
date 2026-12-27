import unittest

from kiosk.updates.desktop_contract import desktop_contract
from kiosk.updates.storage import UpdateError
from kiosk.windows_client.desktop_skin import appearance_css


class DesktopContractTests(unittest.TestCase):
    def test_only_version_two_can_select_an_existing_workflow(self):
        body = (
            '--axis-desktop-guide:resume;--axis-desktop-repeat:outage;--axis-desktop-button:#00675a;'
            '--axis-text-de-guide:"Kurs";--axis-hint-de-play:"Ton einschalten.";'
        )
        legacy = (":root{--axis-desktop-contract:1;" + body + "}").encode()
        self.assertEqual(desktop_contract(legacy), {
            "style": {"theme-button": "#00675a"}, "hints": {"de": {"play": "Ton einschalten."}},
        })
        contract = desktop_contract(legacy.replace(b"contract:1", b"contract:2"))
        self.assertEqual(contract["guide"], "resume")
        self.assertEqual(contract["repeat"], "outage")
        self.assertEqual(contract["labels"]["de"], {"guide": "Kurs"})
        self.assertEqual(desktop_contract(body.encode()), {})

    def test_invalid_contract_is_rejected_as_a_whole(self):
        for field in (
            "desktop-contract:2", "desktop-action:exit", "desktop-guide:manage", "desktop-repeat:window",
            "desktop-repeat:status;--axis-desktop-repeat:outage", "desktop-width:81rem", "desktop-radius:1px",
            "desktop-quick:open manage pending", "desktop-quick:open manage pending open",
            "desktop-tabs:diagnostics settings start", "desktop-support:outage repair status window",
            "desktop-link:url(http://invalid)", 'text-ru-quit:"Закрыть"', 'text-ru-guide:"<script>"',
            'text-ru-guide:"' + "Я" * 61 + '"', 'hint-en-fake:"OK"', 'hint-en-style:"   "',
            'hint-de-status:"' + "a" * 181 + '"', 'hint-de-status:"a\nb"', "desktop-button:#000000!important",
            "desktop-button:#000000;display:none", "desktop-button:#000000;}body{--axis-desktop-guide:resume",
        ):
            with self.subTest(field=field):
                source = (":root{--axis-desktop-contract:2;--axis-desktop-accent:#007755;--axis-" + field + ";}").encode()
                with self.assertRaisesRegex(UpdateError, "incompatible_display_pages"):
                    desktop_contract(source)
                self.assertEqual(appearance_css(source), "")

    def test_version_scope_encoding_and_size_are_bounded(self):
        for source in (b":root{--axis-desktop-contract:3;}", b":root{--axis-desktop-contract:2;\xff}",
                       b"body{--axis-desktop-contract:2;}", b":root{--axis-desktop-contract:2;" + b" " * 16384 + b"}",
                       b"x" * (256 * 1024 + 1)):
            with self.assertRaisesRegex(UpdateError, "incompatible_display_pages"):
                desktop_contract(source)

    def test_presentation_css_exports_only_explicitly_checked_values(self):
        source = b":root{--axis-desktop-contract:2;--axis-desktop-radius:24px;--axis-desktop-width:48rem;}"
        self.assertEqual(appearance_css(source + b"body{display:none}"),
                         ":root{--axis-desktop-radius:24px;--axis-desktop-width:48rem;}")
